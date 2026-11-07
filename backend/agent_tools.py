"""Tool dispatch for a trusted host handling one user turn."""

from copy import deepcopy
from backend.privacy import redact_value

from contract.mock import ContractError, validate


class AgentTurn:
    def __init__(self, service, *, diagnosis_requested=False, task_ids=()):
        self.service = service
        with service.condition:
            self.revision = service.revision
            self.task_ids = {service.get_task(task_id)["taskId"] for task_id in task_ids}
        self.diagnosis_requested = diagnosis_requested
        self.proposals = []
        self.created_task_ids = set()

    def call(self, name, args):
        service = self.service
        with service.condition:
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
            elif name == 'prepare_action':
                validate('PreviewRequest', args)
                if args['action'] not in {'campus_auth', 'campus_guard', 'engine_start', 'engine_stop', 'tun_start', 'node_switch', 'sharing_start', 'sharing_stop', 'speed_test', 'dns_auto', 'dns_public', 'disable_system_proxy', 'reconnect_network', 'restore_network', 'sharing_check'}:
                    raise ContractError(403, 'PERMISSION_REQUIRED')
                if len(self.proposals) >= 4:
                    raise ContractError(409, 'ACTION_CONFLICT')
                _, _, preview = service.route('POST', '/v1/actions/preview', args)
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
                              'guardEnabled': service.guard_enabled()}
                return redact_value(result)
            else:
                raise ContractError(404, "NOT_FOUND")
            validate(schema, result)
            return redact_value(deepcopy(result))
