"""Evidence-linked local repair journeys; an action's success is not a fix verdict."""
import hmac
from backend import repairs
from contract.mock import ContractError, TERMINAL

LABELS={'awaiting_action':'等待操作','awaiting_retest':'操作已完成，等待复测','action_failed':'操作失败，未确认修复',
        'action_cancelled':'操作已取消','resolved':'原异常已在同一网络复测恢复','not_resolved':'复测仍有异常',
        'inconclusive':'复测证据不足','normal_without_baseline':'复测正常，缺少原故障证据','retest_cancelled':'复测已取消','normal_action_unconfirmed':'复测正常，但操作未确认完成，不能归因于本次处理'}


def network_ref(service,state):
    return hmac.new(bytes.fromhex(service.comparison_key),repr(repairs.binding(state)).encode(),'sha256').hexdigest()


def rows(service):
    return [dict(row,assessmentLabel=LABELS.get(row['assessment'],'尚未确认'))
            for row in reversed(list(service.repair_journeys.values())) if row['scene']==service.scene]


def persist(service,row):
    if row.get('_historyEligible',True) is not True:return
    service.store.event(row['scene'],'repair_journey',dict(row))


def load(service):
    import re
    result={}
    try:events=service.store.timeline()
    except (ValueError,TypeError,KeyError):
        service.store.recovery_notice='部分历史记录格式无效，原数据已保留；可使用备份恢复。'
        return result
    for event in reversed(events):
        if event['category']!='repair_journey':continue
        row=event['details']
        if not isinstance(row,dict):continue
        required={'id','action','scene','revision','networkRef','gatewayRef','interface','beforeTaskId','beforeEvidence','afterTaskId','assessment','actionState'}
        if not required<=row.keys() or not isinstance(row['id'],str) or not re.fullmatch('[a-f0-9]{16}',row['id']):continue
        if any(not isinstance(row[key],str) for key in ('action','scene','assessment','actionState','networkRef','gatewayRef')):continue
        if any(value is not None and not isinstance(value,str) for value in (row['beforeTaskId'],row['afterTaskId'])):continue
        if row['actionState'] not in {'running','succeeded','failed','cancelled'}:continue
        if row['action'] not in repairs.ACTIONS or row['scene'] not in {'home','campus','unselected'} or row['assessment'] not in LABELS:continue
        if not isinstance(row['beforeEvidence'],list) or any(not isinstance(item,dict) or not {'targetLabel','result'}<=item.keys() for item in row['beforeEvidence']):continue
        if row['actionState']=='running':row=dict(row,actionState='failed',assessment='action_failed')
        result[row['id']]=row
    return result


def begin(service,operation,bound):
    candidates=[task for task in service.tasks.values() if task['scene']==service.scene and task['kind']=='diagnose' and task['state'] in {'succeeded','partial'}]
    before=candidates[-1] if candidates else None
    row={'_historyEligible':bool(service.store.get('history_enabled',False)),'id':operation['id'],'action':operation['action'],'scene':service.scene,'revision':service.revision,
         'interface':bound.get('interface'),'networkRef':network_ref(service,bound),'gatewayRef':hmac.new(bytes.fromhex(service.comparison_key),str(bound.get('gateway','')).encode(),'sha256').hexdigest(),'beforeTaskId':before['taskId'] if before else None,
         'beforeEvidence':[{key:e[key] for key in ('evidenceId','targetLabel','result')} for e in before['evidence']] if before else [],
         'actionState':'running','afterTaskId':None,'assessment':'awaiting_action'}
    if len(service.repair_journeys)>=30:del service.repair_journeys[next(iter(service.repair_journeys))]
    service.repair_journeys[row['id']]=row;persist(service,row)
    operation['repairId']=row['id']


def finish_action(service,operation):
    row=service.repair_journeys.get(operation['id'])
    if row is None:return
    row['actionState']=operation['state']
    row['assessment']={'succeeded':'awaiting_retest','cancelled':'action_cancelled'}.get(operation['state'],'action_failed')
    operation['assessmentLabel']=LABELS[row['assessment']];persist(service,row)


def retest(service,body):
    service.check_revision(body['sceneRevision'])
    row=service.repair_journeys.get(body['operationId'])
    if not row or row['scene']!=service.scene:raise ContractError(404,'NOT_FOUND')
    if row['actionState']=='running':raise ContractError(409,'ACTION_CONFLICT')
    if row['afterTaskId']:
        previous=service.tasks.get(row['afterTaskId'])
        if previous and previous['state'] not in TERMINAL:return previous
    # Assign the relation before the worker starts; even an immediate probe can finish safely.
    task=service.start_diagnosis('diagnose',{'symptom':'no_internet','repair_operation_id':row['id']})
    row['afterTaskId']=task['taskId']
    task['conditions']={**task.get('conditions',{}),'repairOperationId':row['id'],'beforeTaskId':row['beforeTaskId']}
    if task['state'] in TERMINAL:finish_retest(service,task)
    persist(service,row)
    return task


def finish_retest(service,task):
    identifier=service.task_params.get(task['taskId'],{}).get('repair_operation_id')
    row=service.repair_journeys.get(identifier)
    if not row:return
    row['afterTaskId']=task['taskId']
    task['conditions']={**task.get('conditions',{}),'repairOperationId':identifier,'beforeTaskId':row['beforeTaskId'],'relatedAction':row['action']}
    if task['state']=='cancelled':row['assessment']='retest_cancelled'
    elif task['state']!='succeeded':row['assessment']='inconclusive'
    else:
        connection=task.get('conditions',{}).get('connection',{})
        gateway=connection.get('gateway')
        current_gateway=hmac.new(bytes.fromhex(service.comparison_key),str(gateway or '').encode(),'sha256').hexdigest()
        if not gateway or current_gateway!=row.get('gatewayRef') or connection.get('interface')!=row.get('interface'):
            row['assessment']='inconclusive'
            task['nextSteps'].append('网络绑定发生变化或无法复核；不把本次结果认定为原故障已修复。')
            persist(service,row)
            return
        previous={e['targetLabel'] for e in row['beforeEvidence'] if e['result']=='abnormal'}
        current={e['targetLabel']:e['result'] for e in task['evidence']}
        if any(value=='abnormal' for value in current.values()):row['assessment']='not_resolved'
        elif row['actionState']!='succeeded':row['assessment']='normal_action_unconfirmed' if current.get('外网连通探针')=='normal' else 'inconclusive'
        elif not previous:row['assessment']='normal_without_baseline' if current.get('外网连通探针')=='normal' else 'inconclusive'
        elif all(current.get(label)=='normal' for label in previous):row['assessment']='resolved'
        else:row['assessment']='inconclusive'
    task['conditions']={**task.get('conditions',{}),'repairOperationId':identifier,'beforeTaskId':row['beforeTaskId']}
    task['conditions']['relatedAction']=row['action']
    task['nextSteps'].append(LABELS[row['assessment']])
    persist(service,row)
