"""Scene-local redacted report assembly and comparable measurement groups."""
from collections import defaultdict
from backend.privacy import redact_value
from backend.storage import timestamp


def report(service):
    tasks = service.store.history(service.scene)
    events = service.store.timeline(service.scene)
    # Apply the same upload/export boundary to all free-form labels, including room names.
    safe = redact_value({'tasks': tasks, 'events': events})
    groups = defaultdict(list)
    condition_keys=('network','node_ref','node','path','location','budget_bytes','protocol')
    for task in safe['tasks']:
        if task['kind'] != 'speed' or task['state'] not in {'succeeded', 'partial'}:
            continue
        conditions = task.get('conditions', {})
        identity = tuple(str(conditions.get(key, '未知')) for key in condition_keys)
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
        comparisons.append({'conditions': dict(zip(condition_keys, identity)),
                            'taskIds': [previous['taskId'], latest['taskId']], 'changes': changes})
    journeys={}
    for event in safe['events']:
        if event['category']=='repair_journey':journeys.setdefault(event['details']['id'],dict(event['details'],assessmentLabel=__import__('backend.repair_journeys',fromlist=['LABELS']).LABELS.get(event['details']['assessment'],'尚未确认')))
    return dict(safe, repairJourneys=list(journeys.values()),comparisons=comparisons, weekly=weekly_summary(tasks,events), generatedAt=timestamp(), scene=service.scene,
                notice='对照仅限记录的条件一致；未记录的环境变化仍可能影响结果。')


def weekly_summary(tasks,events):
    from datetime import datetime,timedelta,timezone
    since=datetime.now(timezone.utc)-timedelta(days=7)
    rows=[row for row in events if datetime.fromisoformat(row['createdAt'])>=since]
    counts=defaultdict(int)
    for row in rows:counts[row['category']]+=1
    started=None;gap=False;duration=0;intervals=0;unmeasured=0
    for row in reversed(rows):
        if row['category']=='network_lost':started=datetime.fromisoformat(row['createdAt']);gap=False
        elif row['category']=='monitoring_gap' and started:gap=True
        elif row['category']=='network_recovered' and started:
            if gap:unmeasured+=1
            else:
                duration+=max(0,(datetime.fromisoformat(row['createdAt'])-started).total_seconds());intervals+=1
            started=None
    return {'days':7,'taskCount':sum(datetime.fromisoformat(row['createdAt'])>=since for row in tasks),
            'lossEvents':counts['network_lost'],'recoveryEvents':counts['network_recovered'],
            'monitoringGaps':counts['monitoring_gap'],'measuredOutageSeconds':round(duration),
            'completeIntervals':intervals,'unmeasuredIntervals':unmeasured+bool(started),
            'notice':'休眠/监测空档不计为断网时长；缺少起止观测的事件不补算时长。'}
