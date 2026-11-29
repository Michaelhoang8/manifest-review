"""Versioned workload contract and explicit rollout gates."""

import copy
import hashlib
import json
import re

NAMESPACE = "manifest-review-study"
NAME = "delivery-probe"
OWNER = "manifest-review-lab"
LABEL = "manifest-review.local/owner"
OPERATION = "manifest-review.local/operation"
SCHEMA = "manifest-review-study/v1"
RELEASES = ("v1", "v2-unready", "v2")


class Conflict(ValueError):
    pass


class Missing(ValueError):
    pass


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
        raise ValueError(
            "Request key must contain 8–64 ASCII letters, digits, underscores or hyphens"
        )
    return value


def deployment(image, operation):
    if image.get("release") not in RELEASES or not re.fullmatch(
        r"docker.io/library/manifest-review-workload@sha256:[a-f0-9]{64}",
        image.get("image", ""),
    ):
        raise ValueError("A locally verified workload image is required")
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {
            "name": NAME,
            "namespace": NAMESPACE,
            "labels": {LABEL: OWNER},
            "annotations": {OPERATION: operation},
        },
        "spec": {
            "replicas": 2,
            "revisionHistoryLimit": 4,
            "minReadySeconds": 2,
            "progressDeadlineSeconds": 20,
            "selector": {"matchLabels": {"app": NAME}},
            "strategy": {
                "type": "RollingUpdate",
                "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1},
            },
            "template": {
                "metadata": {
                    "labels": {
                        "app": NAME,
                        LABEL: OWNER,
                        "manifest-review.local/release": image["release"],
                    }
                },
                "spec": {
                    "automountServiceAccountToken": False,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 10001,
                        "runAsGroup": 10001,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "terminationGracePeriodSeconds": 2,
                    "containers": [
                        {
                            "name": "probe",
                            "image": image["image"],
                            "imagePullPolicy": "Never",
                            "ports": [
                                {
                                    "name": "http",
                                    "containerPort": 8080,
                                    "protocol": "TCP",
                                }
                            ],
                            "resources": {
                                "requests": {"cpu": "10m", "memory": "8Mi"},
                                "limits": {"cpu": "100m", "memory": "32Mi"},
                            },
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "readinessProbe": {
                                "httpGet": {
                                    "path": "/health/ready",
                                    "port": "http",
                                    "scheme": "HTTP",
                                },
                                "periodSeconds": 1,
                                "timeoutSeconds": 1,
                                "successThreshold": 1,
                                "failureThreshold": 1,
                            },
                            "livenessProbe": {
                                "httpGet": {
                                    "path": "/health/live",
                                    "port": "http",
                                    "scheme": "HTTP",
                                },
                                "periodSeconds": 2,
                                "timeoutSeconds": 1,
                                "successThreshold": 1,
                                "failureThreshold": 3,
                            },
                        }
                    ],
                },
            },
        },
    }


def normalized_spec(spec):
    """Remove only documented/defaulted fields with exact known default values.

    Unexpected keys, additional containers, or changed defaults remain in the hash.
    This is not a general Kubernetes canonicalization algorithm.
    """
    result = copy.deepcopy(spec)
    template = result.get("template", {})
    metadata = template.get("metadata", {})
    if metadata.get("creationTimestamp", "missing") is None:
        metadata.pop("creationTimestamp")
    pod = template.get("spec", {})
    for name, default in {
        "restartPolicy": "Always",
        "dnsPolicy": "ClusterFirst",
        "schedulerName": "default-scheduler",
    }.items():
        if pod.get(name) == default:
            pod.pop(name)
    for container in pod.get("containers", []):
        for name, default in {
            "terminationMessagePath": "/dev/termination-log",
            "terminationMessagePolicy": "File",
        }.items():
            if container.get(name) == default:
                container.pop(name)
    return result


def spec_digest(obj):
    return digest(normalized_spec(obj["spec"]))


def owned(obj):
    return obj.get("metadata", {}).get("labels", {}).get(LABEL) == OWNER


def rollout_gate(snapshot, target_image, target_generation):
    current = snapshot.get("deployment")
    if not current:
        return "observing", "Deployment not observed"
    status = current.get("status", {})
    if status.get("observedGeneration", 0) < max(
        target_generation, current["metadata"]["generation"]
    ):
        return "observing", "Controller has not observed the requested generation"
    for condition in status.get("conditions", []):
        if (
            condition.get("type") == "Progressing"
            and condition.get("status") == "False"
            and condition.get("reason") == "ProgressDeadlineExceeded"
        ):
            return "failed", "Controller reported ProgressDeadlineExceeded"
    if current["spec"]["template"]["spec"]["containers"][0]["image"] != target_image:
        return "rejected", "Observed template differs from this operation"
    values = [
        status.get(field, 0)
        for field in (
            "updatedReplicas",
            "readyReplicas",
            "availableReplicas",
            "replicas",
        )
    ]
    if values == [2, 2, 2, 2] and status.get("unavailableReplicas", 0) == 0:
        uid = current["metadata"]["uid"]
        replica_uids = {
            rs["metadata"]["uid"]
            for rs in snapshot.get("replica_sets", [])
            if any(
                ref.get("uid") == uid and ref.get("controller")
                for ref in rs["metadata"].get("ownerReferences", [])
            )
        }
        pods = [
            pod
            for pod in snapshot.get("pods", [])
            if not pod["metadata"].get("deletionTimestamp")
            and any(
                ref.get("uid") in replica_uids and ref.get("controller")
                for ref in pod["metadata"].get("ownerReferences", [])
            )
        ]
        ready_uids = set()
        for pod in pods:
            statuses = pod.get("status", {}).get("containerStatuses", [])
            if (
                len(statuses) == 1
                and statuses[0].get("ready")
                and statuses[0].get("imageID") == target_image
            ):
                ready_uids.add(pod["metadata"]["uid"])
        endpoint_uids = {
            endpoint.get("targetRef", {}).get("uid")
            for group in snapshot.get("endpoint_slices", [])
            if group["metadata"].get("labels", {}).get("kubernetes.io/service-name")
            == NAME
            for endpoint in group.get("endpoints", [])
            if endpoint.get("conditions", {}).get("ready") is True
        }
        if len(pods) == 2 and len(ready_uids) == 2 and endpoint_uids == ready_uids:
            return (
                "succeeded",
                "Controller, two owned ready image identities and ready Service endpoints agree",
            )
        return (
            "observing",
            "Controller is ready; waiting for matching Pod image identities and EndpointSlices",
        )
    return "observing", "Waiting for the controller and readiness gate"
