"""Tool dispatch for a trusted host handling one user turn."""

from copy import deepcopy

from contract.mock import ContractError, validate


class AgentTurn:
    def __init__(self, service, *, diagnosis_requested=False, task_ids=()):
        self.service = service
        with service.condition:
            self.revision = service.revision
            self.task_ids = {service.get_task(task_id)["taskId"] for task_id in task_ids}
        self.diagnosis_requested = diagnosis_requested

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
            else:
                raise ContractError(404, "NOT_FOUND")
            validate(schema, result)
            return deepcopy(result)
