from .json_input import decode
import re
from .validation import ValidationError

def document(data):
    text = data.get('text')
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 200000:
        raise ValidationError('Provide a JSON object of 1–200,000 bytes')
    try:
        value = decode(text)
    except (ValueError, RecursionError):
        raise ValidationError('Input must be valid JSON') from None
    if not isinstance(value, dict):
        raise ValidationError('Input must be a JSON object')
    return value

def obj(value, name):
    if not isinstance(value, dict):
        raise ValidationError(f'{name} must be an object')
    return value

def manifest(data):
    doc = document(data)
    if doc.get('kind') != 'Deployment' or doc.get('apiVersion') != 'apps/v1':
        raise ValidationError('Supported input: one apps/v1 Kubernetes Deployment in JSON')
    spec = obj(doc.get('spec'), 'spec')
    template = obj(spec.get('template'), 'spec.template')
    pod = obj(template.get('spec'), 'spec.template.spec')
    operating_system = obj(pod.get('os', {}), 'spec.template.spec.os').get('name', 'linux')
    if operating_system != 'linux':
        raise ValidationError('Deployment policy review currently supports Linux pods only')
    containers = pod.get('containers')
    if not isinstance(containers, list) or not 1 <= len(containers) <= 30:
        raise ValidationError('Provide 1–30 containers')
    findings = []

    def check(path, rule, ok, action):
        findings.append({'path': path, 'rule': rule, 'status': 'observed' if ok else 'review', 'action': action})
    replicas = spec.get('replicas', 1)
    check('spec.replicas', 'Redundant replicas', type(replicas) is int and replicas >= 2, 'Consider at least two replicas where availability requirements justify them.')
    strategy = obj(spec.get('strategy', {}), 'strategy')
    check('spec.strategy', 'Rolling update', strategy.get('type', 'RollingUpdate') == 'RollingUpdate', 'Review service impact before using Recreate; rollout availability also depends on readiness and capacity.')
    selector = obj(spec.get('selector', {}), 'selector')
    labels = obj(obj(template.get('metadata', {}), 'template.metadata').get('labels', {}), 'template labels')
    match = obj(selector.get('matchLabels', {}), 'selector.matchLabels')
    check('spec.selector.matchLabels', 'Selector matches template', bool(match) and all((labels.get(k) == v for k, v in match.items())), 'Use nonempty matchLabels consistent with pod labels; matchExpressions are outside this checker.')
    for field in ('hostNetwork', 'hostPID', 'hostIPC'):
        check('spec.template.spec.' + field, field + ' disabled', pod.get(field, False) is False, 'Keep host namespace sharing disabled unless explicitly required and isolated.')
    pod_security = obj(pod.get('securityContext', {}), 'pod.securityContext')
    for index, container in enumerate(containers):
        container = obj(container, f'container {index}')
        path = f'spec.template.spec.containers[{index}]'
        image = container.get('image', '')
        check(path + '.image', 'Immutable image reference', isinstance(image, str) and bool(re.search('@sha256:[0-9a-fA-F]{64}$', image)), 'Pin a verified image digest for reproducible deployments. Digest presence does not verify provenance.')
        resources = obj(container.get('resources', {}), 'resources')
        for field in ('requests', 'limits'):
            values = obj(resources.get(field, {}), f'resources.{field}')
            present = all((isinstance(values.get(k), (str, int, float)) and (not isinstance(values.get(k), bool)) and (str(values[k]).strip() not in ('', '0', '0m', '0Mi')) for k in ('cpu', 'memory')))
            check(path + '.resources.' + field, f'CPU / memory {field}', present, 'Set appropriate CPU and memory quantities based on measurements. This check only verifies presence, not quantity syntax or sizing.')
        for probe in ('readinessProbe', 'livenessProbe'):
            value = container.get(probe)
            present = isinstance(value, dict) and any((isinstance(value.get(k), dict) for k in ('httpGet', 'tcpSocket', 'exec', 'grpc')))
            check(path + '.' + probe, probe, present, 'Choose a suitable probe and timings. A declared probe does not prove application health.')
        security = obj(container.get('securityContext', {}), 'container.securityContext')
        check(path + '.securityContext.runAsNonRoot', 'Non-root execution', security.get('runAsNonRoot', pod_security.get('runAsNonRoot')) is True, 'Set runAsNonRoot and use an image compatible with a non-root user.')
        check(path + '.securityContext.allowPrivilegeEscalation', 'Privilege escalation disabled', security.get('allowPrivilegeEscalation') is False, 'Set allowPrivilegeEscalation: false where compatible.')
        check(path + '.securityContext.privileged', 'Privileged mode disabled', security.get('privileged', False) is False, 'Avoid privileged containers unless explicitly required and isolated.')
        check(path + '.securityContext.readOnlyRootFilesystem', 'Read-only root filesystem', security.get('readOnlyRootFilesystem') is True, 'Set readOnlyRootFilesystem: true where compatible and provide explicit writable volumes for required paths.')
        capabilities = obj(security.get('capabilities', {}), 'container.securityContext.capabilities')
        dropped = capabilities.get('drop', [])
        added = capabilities.get('add', [])
        restricted = isinstance(dropped, list) and 'ALL' in dropped and all((isinstance(item, str) for item in dropped))
        restricted = restricted and isinstance(added, list) and all((item == 'NET_BIND_SERVICE' for item in added))
        check(path + '.securityContext.capabilities', 'Restricted Linux capabilities', restricted, 'Drop ALL Linux capabilities. This policy permits only NET_BIND_SERVICE to be added back; review whether it is needed.')
        profile = obj(security.get('seccompProfile', pod_security.get('seccompProfile', {})), 'seccompProfile')
        local = profile.get('localhostProfile')
        configured = profile.get('type') == 'RuntimeDefault' or (profile.get('type') == 'Localhost' and isinstance(local, str) and bool(local.strip()))
        check(path + '.securityContext.seccompProfile', 'Seccomp profile declared', configured, 'Declare RuntimeDefault or a Localhost profile with localhostProfile, at pod or container level. Container settings override pod settings; profile availability and runtime enforcement are not verified.')
    return {'containers': len(containers), 'findings': findings, 'review_count': sum((f['status'] == 'review' for f in findings)), 'note': 'Static review of selected Linux pod and regular-container controls only; init and ephemeral containers are excluded. Not Kubernetes schema validation or a security certification. No cluster is contacted.'}
