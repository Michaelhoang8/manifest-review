from decimal import Decimal
from . import devops_apps
from .validation import ValidationError

def table(title, headers, rows):
    return {'title': title, 'headers': headers, 'rows': rows}

def enrich(path, data, result):
    """Attach diagnostics without changing existing response fields."""
    tables, notes = ([], [])
    doc = devops_apps.document(data)
    spec = doc['spec']
    replicas = spec.get('replicas', 1)
    if type(replicas) is not int or not 0 <= replicas <= 100000:
        raise ValidationError('replicas must be an integer between 0 and 100000 for capacity analysis')
    rows = []
    total = [Decimal(0)] * 4
    valid = [True] * 4
    for c in spec['template']['spec']['containers']:
        vals = []
        for i, (field, resource) in enumerate([('requests', 'cpu'), ('limits', 'cpu'), ('requests', 'memory'), ('limits', 'memory')]):
            amount = quantity(c.get('resources', {}).get(field, {}).get(resource), resource)
            if amount is None:
                valid[i] = False
            else:
                total[i] += amount
            vals.append(float(amount) if amount is not None else 'Unknown')
        rows.append([c.get('name', 'unnamed'), *vals])
    rows.append(['Deployment total × ' + str(replicas), *[float(total[i] * replicas) if valid[i] else 'Unknown' for i in range(4)]])
    tables = [table('Steady-state resource envelope', ['Container', 'CPU request cores', 'CPU limit cores', 'Memory request MiB', 'Memory limit MiB'], rows)]
    notes = ['Totals exclude init containers, pod overhead, sidecars outside the containers array, and rolling-update surge. Missing or unsupported quantities make that total unknown. CPU supports cores/m; memory supports bytes, Ki/Mi/Gi/Ti and K/M/G/T. This is an estimate, not Kubernetes validation.']
    if tables or notes:
        result['capabilities'] = {'tables': tables, 'notes': notes}
    return result

def quantity(value, resource):
    import re
    if isinstance(value, bool) or value is None:
        return None
    match = re.fullmatch('([0-9]+(?:\\.[0-9]+)?)([A-Za-z]*)', str(value))
    if not match:
        return None
    amount = Decimal(match[1])
    unit = match[2]
    units = {'': Decimal(1), 'm': Decimal('.001')} if resource == 'cpu' else {'': Decimal(1), 'Ki': Decimal(1024), 'Mi': Decimal(1024 ** 2), 'Gi': Decimal(1024 ** 3), 'Ti': Decimal(1024 ** 4), 'K': Decimal(1000), 'M': Decimal(1000 ** 2), 'G': Decimal(1000 ** 3), 'T': Decimal(1000 ** 4)}
    if unit not in units or amount > Decimal('1e15'):
        return None
    return amount * units[unit] / (1 if resource == 'cpu' else 1024 ** 2)
