"""Scene-local redacted report assembly and comparable measurement groups."""
import json
from collections import defaultdict
from backend.privacy import redact_value
from backend.storage import timestamp


def report(service):
    tasks = service.store.history(service.scene)
    events = service.store.timeline(service.scene)
    # Apply the same upload/export boundary to all free-form labels, including room names.
    safe = redact_value({'tasks': tasks, 'events': events})
    groups = defaultdict(list)
    for task in safe['tasks']:
        if task['kind'] != 'speed' or task['state'] not in {'succeeded', 'partial'}:
            continue
        conditions = task.get('conditions', {})
        identity = tuple(str(conditions.get(key, '未知')) for key in ('node', 'path', 'location', 'budget_bytes', 'protocol'))
        groups[identity].append(task)
    comparisons = []
    for identity, rows in groups.items():
        if len(rows) < 2:
            continue
        latest, previous = rows[0], rows[1]
        older = {item['targetLabel']: item for item in previous['evidence']}
        changes = []
        for item in latest['evidence']:
            before = older.get(item['targetLabel'], {})
            if isinstance(item.get('measurement'), (int, float)) and isinstance(before.get('measurement'), (int, float)) and item['unit'] == before['unit']:
                changes.append({'label': item['targetLabel'], 'before': before['measurement'], 'after': item['measurement'],
                                'delta': round(item['measurement'] - before['measurement'], 3), 'unit': item['unit']})
        comparisons.append({'conditions': dict(zip(('node', 'path', 'location', 'budget_bytes', 'protocol'), identity)),
                            'taskIds': [previous['taskId'], latest['taskId']], 'changes': changes})
    return dict(safe, comparisons=comparisons, generatedAt=timestamp(), scene=service.scene,
                notice='对照仅限记录的条件一致；未记录的环境变化仍可能影响结果。')
