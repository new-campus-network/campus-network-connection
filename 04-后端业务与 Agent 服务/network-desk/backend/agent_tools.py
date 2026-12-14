"""Tool dispatch for a trusted host handling one user turn."""

from copy import deepcopy
from backend.privacy import redact_value

from contract.mock import ContractError, validate


AGENT_ACTIONS={'campus_auth','campus_guard','engine_start','engine_stop','tun_start','node_switch','sharing_start','sharing_stop','speed_test','dns_auto','dns_public','disable_system_proxy','reconnect_network','restore_network','sharing_check'}
SETUP_PAGES={'profiles':'campus','subscription':'proxy','device_access':'proxy','model':'settings','lan_pairing':'speed'}


class AgentTurn:
    def __init__(self, service, *, diagnosis_requested=False, task_ids=(), cancelled=lambda:False):
        self.service = service
        self.cancelled=cancelled
        with service.condition:
            self.revision = service.revision
            self.task_ids = {service.get_task(task_id)["taskId"] for task_id in task_ids}
        self.diagnosis_requested = diagnosis_requested
        self.proposals = []
        self.tool_trace=[]
        self.phase="准备读取状态"
        self.navigation_requests=[]
        self.retest_requests=[]
        self.created_task_ids = set()

    def call(self, name, args):
        service = self.service
        with service.condition:
            if self.cancelled():raise InterruptedError("Agent turn cancelled")
            service.check_revision(self.revision)
            if name == "read_status":
                validate("Empty", args)
                result = service.status()
                schema = "Status"
            elif name == "start_light_diagnosis":
                validate("AgentDiagnose", args)
                service.check_revision(args["sceneRevision"])
                if not self.diagnosis_requested:
                    raise ContractError(403, "PERMISSION_REQUIRED")
                result = service.start_diagnosis()
                self.diagnosis_requested = False
                self.task_ids.add(result["taskId"])
                self.created_task_ids.add(result["taskId"])
                schema = "Task"
            elif name in {"read_task_evidence", "prepare_report"}:
                validate("TaskLookup" if name == "read_task_evidence" else "ReportPrepare", args)
                task_id = args["taskId"]
                if task_id not in self.task_ids:
                    raise ContractError(404, "NOT_FOUND")
                if name == "prepare_report":
                    service.check_revision(args["sceneRevision"])
                    result = service.report(task_id)
                    schema = "Report"
                else:
                    result = service.get_task(task_id)
                    schema = "Task"
            elif name == 'read_capabilities':
                validate('Empty',args)
                return service.route('GET','/v1/capabilities',None)[2]
            elif name == 'request_user_setup':
                validate('AgentUserSetup',args)
                if len(self.navigation_requests)>=4:raise ContractError(409,'ACTION_CONFLICT')
                if args['destination']=='profiles' and service.scene!='campus':raise ContractError(409,'UNSUPPORTED_CAPABILITY')
                self.navigation_requests.append({'page':SETUP_PAGES[args['destination']],'label':{'profiles':'打开校园档案','subscription':'打开订阅设置','device_access':'打开设备授权','model':'打开模型设置','lan_pairing':'打开内网配对'}[args['destination']]})
                return {'requiresUserAction':True,'credentialsSharedWithModel':False}
            elif name == 'read_repair_journeys':
                validate('Empty',args)
                from backend.repair_journeys import rows
                return {'journeys':[{key:value for key,value in row.items() if key in {'id','action','assessmentLabel','beforeTaskId','afterTaskId','actionState'}} for row in rows(service)][:5]}
            elif name == 'propose_repair_retest':
                validate('RepairRetest',args);service.check_revision(args['sceneRevision'])
                row=service.repair_journeys.get(args['operationId'])
                if not row or row['scene']!=service.scene:raise ContractError(404,'NOT_FOUND')
                if row['actionState']=='running':raise ContractError(409,'ACTION_CONFLICT')
                if len(self.retest_requests)>=4:raise ContractError(409,'ACTION_CONFLICT')
                self.retest_requests.append({'operationId':row['id'],'label':'复测本次处理并记录结果'})
                return {'requiresUserAction':True,'started':False}
            elif name == 'prepare_action':
                validate('PreviewRequest', args)
                if args['action'] not in AGENT_ACTIONS:
                    raise ContractError(403, 'PERMISSION_REQUIRED')
                if len(self.proposals) >= 4:
                    raise ContractError(409, 'ACTION_CONFLICT')
                from backend.repairs import ACTIONS as repair_actions
                if args['action'] in repair_actions:preview=service.proxy.preview(args,cancelled=self.cancelled)
                else:_, _, preview = service.route('POST', '/v1/actions/preview', args)
                proposal = dict(args, impact=preview['impact'])
                self.proposals.append(proposal)
                return {'requiresUserConfirmation': True, 'impact': preview['impact']}
            elif name in {'read_proxy', 'read_history', 'read_campus'}:
                validate('Empty', args)
                if name == 'read_proxy':
                    snapshot = service.proxy.snapshot()
                    result = {'engine': snapshot['engine'], 'nodeCount': len(snapshot['subscription']['nodes']),
                              'lanSpeedServerRunning': snapshot['lan_speed']['running'], 'sharingRunning': snapshot['sharing']['running'], 'clientCount': len(snapshot['sharing']['allowed'])}
                elif name == 'read_history':
                    from backend.reports import report
                    data = report(service)
                    result = {'tasks': data['tasks'][:5], 'comparisons': data['comparisons'][:3]}
                else:
                    if service.scene != 'campus':
                        raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
                    result = {'profileCount': len(service.store.profiles()), 'guardAvailable': service.guard_available(),
                              'guardEnabled': service.guard_enabled(),
                              'profiles':[{'id':p['id'],'active':p['id']==service.store.get('active_profile'),'validated':bool(p.get('validated')),'hasCredentials':bool(p.get('has_password'))} for p in service.store.profiles()][:10]}
                return redact_value(result)
            else:
                raise ContractError(404, "NOT_FOUND")
            validate(schema, result)
            return redact_value(deepcopy(result))
