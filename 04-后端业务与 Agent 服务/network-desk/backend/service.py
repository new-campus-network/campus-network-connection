"""Local G0 sidecar for network status and read-only diagnostics."""

import hmac
import json
import os
import secrets
import signal
import sys
import threading
from datetime import timedelta

from backend.campus import sign_confirmation
from backend.deepseek import chat
from backend.storage import Store, Secrets, user_directory
from backend.notifications import Notices
from backend import proxy_control
from backend import settings, campus_tasks
from backend.process import run_worker
from contract.mock import ContractError, Handler, LoopbackHTTPServer, TERMINAL, now, validate
from core import common, netinfo


def internet_probe(cancelled):
    return run_worker('internet', {}, cancelled, 15)


def detail_probe(params, cancelled):
    return run_worker('details', params, cancelled, 30)


class NetworkService:
    def __init__(self, guard=None, confirmation_key=None, store=None):
        self.store = store or Store()
        self.secrets = Secrets(self.store)
        self.comparison_key = self.store.get('comparison_key')
        if not isinstance(self.comparison_key,str) or len(self.comparison_key)!=64 or any(c not in '0123456789abcdef' for c in self.comparison_key):
            self.comparison_key=secrets.token_hex(32)
        self.store.set_many({'comparison_key':self.comparison_key})
        self.scene = self.store.get('scene', 'unselected' if store is not None else 'home')
        self.revision = self.store.get('scene_revision', 0) + 1
        self.store.set_many({'scene_revision': self.revision})
        self.condition = threading.Condition()
        self.tasks = {}
        self.events = {}
        from backend.repair_journeys import load
        self.repair_journeys=load(self)
        self.active = None
        self.observation = None
        self.connection_info = {}
        self.guard = guard
        self.confirmation_key = confirmation_key
        self.previews = {}
        self.executions = {}
        self.task_params = {}
        self.notices = Notices()
        self.portal_candidates = []
        self.proxy = proxy_control.ProxyControl(self)

    def check_revision(self, revision):
        if revision != self.revision:
            raise ContractError(409, "STALE_SCENE", currentRevision=self.revision)

    def status(self):
        gateway, connection, observed_at = self.observation or (
            False, "unknown", now().isoformat()
        )
        return {
            "scene": self.scene, "sceneRevision": self.revision,
            "observedAt": observed_at, "connection": connection,
            "gateway": {
                "value": "已检测到默认网关" if gateway else None,
                "reason": None if gateway else "NOT_OBSERVED",
            },
            "ssid": {"value": self.connection_info.get("ssid"), "reason": None if self.connection_info.get("ssid") else "NOT_OBSERVED"},
            "guard": (
                "paused" if self.guard.result == "unknown" else "running"
            ) if self.guard_enabled() else "inactive",
        }

    def get_task(self, task_id):
        task = self.tasks.get(task_id)
        if task is None:
            raise ContractError(404, "NOT_FOUND")
        self.check_revision(task["sceneRevision"])
        return task

    def emit(self, task, kind, payload):
        events = self.events[task["taskId"]]
        events.append({
            "taskId": task["taskId"], "seq": len(events) + 1,
            "sceneRevision": task["sceneRevision"], "type": kind,
            "timestamp": now().isoformat(), "payload": payload,
        })
        self.condition.notify_all()

    def transition(self, task, state):
        if task['state'] in TERMINAL:
            return
        task["state"] = state
        if state in TERMINAL:
            from backend.repair_journeys import finish_retest
            finish_retest(self,task)
        self.emit(task, "state", {"state": state})
        self.store.task(task, task.get('scene', self.scene))

    def record(self, task, target, source, result, measurement=None, unit=None):
        evidence = {
            "evidenceId": secrets.token_hex(8), "targetLabel": target,
            "source": source, "result": result, "observedAt": now().isoformat(),
            "measurement": measurement, "unit": unit,
            "reason": "NOT_OBSERVED" if result == "unknown" else None,
        }
        task["evidence"].append(evidence)
        self.emit(task, "evidence", evidence)

    def resume_guard(self):
        if not self.guard_available() or not self.store.get('guard_wanted', False):
            return
        if self.guard.thread is not None and self.guard.thread.is_alive():
            return
        if self.guard.failure_reason in {'credential_error', 'interactive_required', 'session_conflict'}:
            return
        fingerprint = self.guard.fingerprint()
        if fingerprint is not None:
            self.guard.start(fingerprint, self.background_guard)

    def background_guard(self, result):
        with self.condition:
            if self.scene != 'campus' or not self.store.get('guard_wanted', False):
                return
            self.store.event(self.scene, 'guard_check', {'result': result})

    def diagnose(self, task):
        try:
            repair_id=self.task_params.get(task['taskId'],{}).get('repair_operation_id')
            if repair_id:
                from backend.repair_journeys import network_ref
                bound=run_worker('repair_inspect',{},lambda:task['state'] in TERMINAL,12)
                with self.condition:
                    if task['state'] in TERMINAL:return
                    row=self.repair_journeys.get(repair_id)
                    if not row or network_ref(self,bound)!=row['networkRef']:
                        task['nextSteps']=['网络绑定已变化，未将本次检查作为原处理的复测；可重新检查当前网络。']
                        self.transition(task,'partial');return
            gateway = bool(netinfo.get_gateway())
            with self.condition:
                if task["state"] in TERMINAL:
                    return
                self.record(task, "默认网关已配置（不代表可达）", "system", "normal" if gateway else "unknown")
            online = internet_probe(lambda: task['state'] in TERMINAL)
            details = detail_probe(self.task_params.get(task['taskId'], {}),
                                   lambda: task['state'] in TERMINAL)
            with self.condition:
                if task["state"] in TERMINAL:
                    return
                if isinstance(details, dict):
                    self.connection_info = details['connection']
                    task['conditions'] = {**task.get('conditions',{}),'connection': self.connection_info}
                    details = details['rows']
                for target, source, observed, measurement, unit in details:
                    self.record(task, target, source, observed, measurement, unit)
                result = "normal" if online else "abnormal"
                self.record(task, "外网连通探针", "probe", result)
                self.observation = (gateway, result, now().isoformat())
                if not online:
                    task["nextSteps"] = ["检查是否出现网络登录页，确认当前连接后重新检测。"]
                self.transition(task, "succeeded")
        except Exception:
            with self.condition:
                if task["state"] not in TERMINAL:
                    task["nextSteps"] = ["探针执行异常，请重新检测。"]
                    self.transition(task, "partial" if task["evidence"] else "failed")
        finally:
            with self.condition:
                self.active = None
                self.condition.notify_all()

    def measure_speed(self, task):
        def progress(_):
            with self.condition:
                if task["state"] in TERMINAL:
                    raise InterruptedError

        try:
            measurements = run_worker('speed', self.task_params.get(task['taskId'], {}),
                                      lambda: task['state'] in TERMINAL, 60)
            with self.condition:
                if task["state"] in TERMINAL:
                    return
                for key, label, unit in (
                    ("latency_ms", "延迟", "ms"), ("jitter_ms", "抖动", "ms"),
                    ("download_mbps", "下载", "Mbps"), ("upload_mbps", "上传", "Mbps"),
                    ('loaded_latency_ms', '传输负载期间延迟（TCP/TLS）', 'ms'),
                    ('packet_loss_pct', 'ICMP 丢包率（10样本，目标1.1.1.1）', '%'),
                ):
                    value = measurements.get(key)
                    self.record(task, ("延迟（内网HTTP往返）" if key == "latency_ms" else "传输负载期间延迟（内网HTTP）" if key == "loaded_latency_ms" else "内网丢包（未执行ICMP）" if key == "packet_loss_pct" else label) if measurements.get("conditions",{}).get("network") == "lan" else label, "probe", "normal" if value is not None else 'unknown', value, unit)
                task['conditions'] = measurements.get('conditions', {})
                identity = str(self.task_params.get(task['taskId'],{}).get('server','https://speed.cloudflare.com'))
                task['conditions']['node_ref'] = hmac.new(bytes.fromhex(self.comparison_key),identity.encode(),'sha256').hexdigest()[:20]
                self.transition(task, "succeeded")
        except Exception:
            with self.condition:
                if task["state"] not in TERMINAL:
                    task["nextSteps"] = ["内网测速未完成：检查对端服务、配对码、局域网权限、防火墙或客户端隔离。" if self.task_params.get(task["taskId"],{}).get("network")=="lan" else "测速服务未返回有效结果，请稍后重试。"]
                    self.transition(task, "failed")
        finally:
            with self.condition:
                self.task_params.get(task["taskId"],{}).pop("pairing_code",None)
                self.active = None
                self.condition.notify_all()

    def create_task(self, kind):
        if len(self.tasks) >= 64:
            oldest = next(key for key, task in self.tasks.items() if task["state"] in TERMINAL)
            del self.tasks[oldest]
            del self.events[oldest]
            self.task_params.pop(oldest, None)
        task_id = secrets.token_hex(8)
        task = {
            "taskId": task_id, "kind": kind, "sceneRevision": self.revision,
            "scene": self.scene, "createdAt": now().isoformat(),
            "state": "queued", "evidence": [], "nextSteps": [], "executedActions": [],
        }
        self.tasks[task_id] = task
        self.events[task_id] = []
        self.transition(task, "queued")
        return task

    def check_sharing(self, task):
        try:
            result=run_worker('sharing_check',self.task_params[task['taskId']],lambda:task['state'] in TERMINAL,20)
            with self.condition:
                if task['state'] in TERMINAL:return
                self.record(task,'同一共享实现的鉴权/TLS/出口自检（回环客户端）','probe','normal' if result else 'unknown')
                task['nextSteps']=['此检查不代表第二台设备的防火墙、IP授权和代理密码已配置；请在设备上验证。']
                self.transition(task,'succeeded' if result else 'partial')
        except Exception:
            with self.condition:
                if task['state'] not in TERMINAL:
                    task['nextSteps']=['共享出口未确认，请检查上游、校园认证和网络。']
                    self.transition(task,'partial')
        finally:
            with self.condition:self.active=None;self.condition.notify_all()

    def start_diagnosis(self, kind="diagnose", params=None):
        if self.proxy.operation and self.proxy.operation["state"]=="running":raise ContractError(409,"ACTION_CONFLICT")
        if self.active is not None:
            raise ContractError(409, "ACTION_CONFLICT")
        if kind == 'sharing_check':
            if not self.proxy.sharing or not self.proxy.sharing.running:
                raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
            params={'upstream':self.proxy.sharing.upstream_proxy}
        if kind == 'speed' and (params or {}).get('network') == 'lan':
            from backend.lan_speed import endpoint
            try:endpoint(params.get('server',''))
            except ValueError:raise ContractError(400,'INVALID_INPUT') from None
            if params.get('path','current') != 'current' or not params.get('pairing_code'):
                raise ContractError(400,'INVALID_INPUT')
        if kind == 'speed' and (params or {}).get('network') != 'lan' and (params or {}).get('path') == 'proxy':
            if not self.proxy.engine.running or not self.proxy.engine.port:
                raise ContractError(409,'UNSUPPORTED_CAPABILITY')
            params=dict(params,proxy_url='http://127.0.0.1:'+str(self.proxy.engine.port))
        task = self.create_task(kind)
        self.task_params[task['taskId']] = params or {}
        self.active = task
        self.transition(task, "running")
        worker = self.check_sharing if kind == "sharing_check" else (self.diagnose if kind == "diagnose" else self.measure_speed)
        if kind in {'portal_discovery', 'profile_validation'}:
            worker = lambda task: campus_tasks.run(self, task)
        threading.Thread(target=worker, args=(task,), daemon=True).start()
        return task

    def cancel(self, task):
        if task is not None and task["state"] not in TERMINAL:
            self.transition(task, "cancelling")
            self.transition(task, "cancelled")

    def report(self, task_id):
        task = self.get_task(task_id)
        if task["state"] not in {"succeeded", "partial"}:
            raise ContractError(404, "NOT_FOUND")
        return {
            "reportId": task_id, "sceneRevision": self.revision,
            "evidence": task["evidence"], "nextSteps": task["nextSteps"],
        }

    def guard_enabled(self):
        return self.guard is not None and self.guard.persistent and self.guard.thread is not None and (
            self.guard.thread.is_alive() and not self.guard.stop_event.is_set()
        )

    def guard_available(self):
        return self.scene == "campus" and self.guard is not None and self.confirmation_key is not None

    def preview_guard(self, body):
        self.check_revision(body["sceneRevision"])
        if not self.guard_available():
            raise ContractError(409, "UNSUPPORTED_CAPABILITY")
        fingerprint = self.guard.fingerprint()
        action = body["action"]
        enabled = body["params"]["enabled"]
        if action == "campus_auth" and not enabled:
            raise ContractError(400, "INVALID_INPUT")
        if enabled and fingerprint is None:
            raise ContractError(409, "PERMISSION_REQUIRED")
        expiry = now() + timedelta(seconds=60)
        preview_id = secrets.token_hex(16)
        original = self.guard_enabled()
        preview = {
            "previewId": preview_id, "sceneRevision": self.revision,
            "impact": "启用校园守护，必要时自动认证并复测。" if enabled else "停止校园自动认证。",
            "originalState": {"enabled": original}, "expiresAt": expiry.isoformat(),
        }
        if action == "campus_auth":
            preview["impact"] = "执行一次校园认证并复测连通性。"
        if enabled and self.guard.profile["auth_url"].startswith("http://"):
            preview["impact"] += " 此旧版门户通过 HTTP 传输校园凭据。"
        if len(self.previews) >= 64:
            del self.previews[next(iter(self.previews))]
        self.previews[preview_id] = (self.revision, enabled, original, fingerprint, expiry, action)
        return preview

    def execute_guard(self, body):
        key, preview_id = body["idempotencyKey"], body["previewId"]
        if key in self.executions:
            executed, task = self.executions[key]
            self.check_revision(task["sceneRevision"])
            if body != executed:
                raise ContractError(409, "ACTION_CONFLICT")
            return task
        stored = self.previews.get(preview_id)
        if stored is None or self.confirmation_key is None or not hmac.compare_digest(
            body["confirmation"].encode(), sign_confirmation(self.confirmation_key, preview_id).encode()
        ):
            raise ContractError(403, "CONFIRMATION_REQUIRED")
        revision, enabled, original, fingerprint, expiry, action = stored
        self.check_revision(revision)
        if now() >= expiry:
            raise ContractError(403, "CONFIRMATION_REQUIRED")
        if original != self.guard_enabled() or fingerprint != self.guard.fingerprint():
            raise ContractError(409, "ACTION_CONFLICT")
        if (action == "campus_auth" or (enabled and not original)) and (
            self.guard.thread is not None and self.guard.thread.is_alive()
        ):
            raise ContractError(409, "ACTION_CONFLICT")
        task = self.create_task(action)
        if action == 'campus_guard':
            self.store.set_many({'guard_wanted': enabled})
        self.transition(task, "running")
        task["executedActions"] = [action]
        if enabled and not original:
            self.guard.start(fingerprint, lambda result: self.publish_guard(task, result),
                             persistent=action == "campus_guard")
        else:
            if not enabled:
                self.guard.stop()
                for previous in self.tasks.values():
                    if previous is not task and previous["kind"] in {"campus_guard", "campus_auth"}:
                        self.cancel(previous)
            self.transition(task, "succeeded")
        del self.previews[preview_id]
        if len(self.executions) >= 64:
            del self.executions[next(iter(self.executions))]
        self.executions[key] = (body, task)
        return task

    def publish_guard(self, task, result):
        with self.condition:
            if task["state"] not in TERMINAL and not self.guard.stop_event.is_set():
                self.record(task, "校园认证后连通性复测", "probe", result)
                if self.guard.failure_reason:
                    task['nextSteps'] = ['校园认证需要人工处理：' + self.guard.failure_reason]
                self.transition(task, "succeeded" if result == "normal" else "partial")

    def route(self, method, path, body):
        if path in {'/v1/update/check','/v1/update/download','/v1/update/status'}:
            if not hasattr(self,'update_feed'):
                from backend.update_feed import UpdateFeed
                self.update_feed=UpdateFeed(self)
            if method=='GET' and path.endswith('/status'):return 200,'ExtensionResponse',self.update_feed.snapshot()
            if method=='POST' and path.endswith('/check'):return 200,'ExtensionResponse',self.update_feed.check()
            if method=='POST' and path.endswith('/download'):return 200,'ExtensionResponse',self.update_feed.download()
        if (method,path)==('GET','/v1/activity'):
            task=next((row for row in reversed(list(self.tasks.values())) if row['sceneRevision']==self.revision),None)
            return 200,'ExtensionResponse',{'status':self.status(),'task':task}

        if path == '/v1/repairs/retest' and method == 'POST':
            from backend.repair_journeys import retest
            return 202,'TaskResponse',retest(self,body)
        if path == '/v1/data/restore'  and method == 'POST':
            from backend.data_recovery import prepare_restore
            return 200, 'ExtensionResponse', prepare_restore(self, body['path'])
        if path == '/v1/data/backup' and method == 'GET':
            self.store.backup_now()
            if self.store.backup_error or self.store.path is None:
                raise ContractError(409, 'PERMISSION_REQUIRED')
            return 200, 'ExtensionResponse', {'path': str(self.store.path)+'.backup'}
        if path == '/v1/update/stage' and method == 'POST':
            from backend.updates import stage
            return 200, 'ExtensionResponse', stage(self, body)
        if path == '/v1/sharing/guides' and method == 'GET':
            return 200, 'ExtensionResponse', self.proxy.guides()
        if path == '/v1/campus/sessions' and method == 'GET':
            from backend.campus_sessions import snapshot
            return 200, 'ExtensionResponse', snapshot(self)
        if path == '/v1/notifications' and method == 'GET':
            return 200, 'ExtensionResponse', {'notifications': self.notices.drain() if self.store.get('notifications', True) else []}
        if path == '/v1/proxy' and method == 'GET':
            return 200, 'ExtensionResponse', self.proxy.snapshot()
        if path == '/v1/actions/preview' and body['action'] in proxy_control.ACTIONS:
            return 200, 'PreviewResponse', self.proxy.preview(body)
        if path == '/v1/actions/execute' and (body['previewId'] in self.proxy.previews or body['idempotencyKey'] in self.proxy.executed):
            return 200, 'ExtensionResponse', self.proxy.execute(body)
        extra = settings.routes(self, method, path, body)
        if extra is not None:
            return 200, 'ExtensionResponse', extra
        if (method, path) == ("GET", "/v1/status"):
            return 200, "StatusResponse", self.status()
        if (method, path) == ("GET", "/v1/capabilities"):
            return 200, "CapabilitiesResponse", {
                "platform": "macos" if common.IS_MACOS else "windows",
                "sceneRevision": self.revision,
                "capabilities": [
                    {"kind": kind, "available": available,
                     "reason": None if available else "UNSUPPORTED_CAPABILITY"}
                    for kind, available in (
                        ("diagnose", True), ("report", True),
                        ("speed", True), ("sharing_check", True), ("campus_auth", self.guard_available()),
                        ("campus_guard", self.guard_available()),
                        ("portal_discovery", self.scene == 'campus'),
                        ("profile_validation", self.scene == 'campus'),
                    )
                ],
            }
        if (method, path) == ("PUT", "/v1/scene"):
            self.check_revision(body["expectedRevision"])
            if self.scene != body["scene"]:
                self.cancel(self.active)
                if self.guard is not None:
                    self.guard.stop()
                for task in self.tasks.values():
                    self.cancel(task)
                self.scene = body["scene"]
                self.revision += 1
                self.store.set_many({'scene': self.scene, 'scene_revision': self.revision})
                self.observation = None
                self.connection_info = {}
                self.resume_guard()
            return 200, "StatusResponse", self.status()
        if (method, path) == ("POST", "/v1/tasks"):
            self.check_revision(body["sceneRevision"])
            if body["kind"] == "campus_auth":
                raise ContractError(403, "CONFIRMATION_REQUIRED")
            if body['kind'] in {'portal_discovery', 'profile_validation'} and self.scene != 'campus':
                raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
            return 202, "TaskResponse", self.start_diagnosis(body["kind"], body['params'])
        if method == "POST" and path == "/v1/actions/preview":
            return 200, "PreviewResponse", self.preview_guard(body)
        if method == "POST" and path == "/v1/actions/execute":
            return 202, "TaskResponse", self.execute_guard(body)
        if method == "GET" and path.startswith("/v1/reports/"):
            return 200, "ReportResponse", self.report(path.removeprefix("/v1/reports/"))
        if path.startswith("/v1/tasks/"):
            task_id, _, suffix = path.removeprefix("/v1/tasks/").partition("/")
            task = self.get_task(task_id)
            if method == "GET" and not suffix:
                return 200, "TaskResponse", task
            if method == "POST" and suffix == "cancel":
                if task["kind"] in {"campus_guard", "campus_auth"} and task["state"] not in TERMINAL:
                    self.guard.stop()
                self.cancel(task)
                return 200, "TaskResponse", task
        raise ContractError(404, "NOT_FOUND")


class LocalHandler(Handler):
    def request_schema(self, method, path):
        return {
            ('POST', '/v1/repairs/retest'): 'RepairRetest',
            ('POST', '/v1/data/restore'): 'DatabaseRestore',
            ('POST', '/v1/update/stage'): 'UpdateStage',
            ('POST', '/v1/update/check'): 'Empty',
            ('POST', '/v1/update/download'): 'Empty',
            ('POST', '/v1/chat/cancel'): 'Empty',
            ('POST', '/v1/model/test'): 'ModelTest',
            ('POST', '/v1/model/key'): 'Empty',
            ('PUT', '/v1/settings'): 'SettingsWrite',
            ('POST', '/v1/profiles'): 'ProfileWrite',
            ('POST', '/v1/profiles/select'): 'ProfileId',
            ('POST', '/v1/profiles/delete'): 'ProfileId',
            ('POST', '/v1/profiles/import'): 'ProfileImport',
            ('POST', '/v1/history/clear'): 'Empty',
        }.get((method, path))

    def dispatch(self, body):
        if (self.command,self.path)==('GET','/v1/agent/progress'):
            with self.server.service.condition:
                turn=getattr(self.server,'agent_turn',None)
                active=bool(turn and turn.revision==self.server.service.revision)
                return 200,'ExtensionResponse',{'sceneRevision':self.server.service.revision,'active':active,'phase':turn.phase if active else '',
                    'toolTrace':list(turn.tool_trace) if active else [],'taskIds':sorted(turn.created_task_ids) if active else []}
        if (self.command,self.path)==('POST','/v1/chat/cancel'):
            event=getattr(self.server,'agent_cancel',None)
            if event:event.set()
            with self.server.service.condition:
                turn=getattr(self.server,'agent_turn',None)
                if turn:
                    for identifier in turn.created_task_ids:
                        self.server.service.cancel(self.server.service.tasks.get(identifier))
                self.server.service.condition.notify_all()
            return 200,'ExtensionResponse',{'cancelRequested':True}
        if (self.command, self.path) != ("POST", "/v1/chat"):
            try:
                return super().dispatch(body)
            except (ValueError, KeyError):
                raise ContractError(400, 'INVALID_INPUT') from None
            except (RuntimeError, OSError):
                raise ContractError(409, 'PERMISSION_REQUIRED') from None
        if not self.server.chat_slot.acquire(blocking=False):
            raise ContractError(409, "ACTION_CONFLICT")
        self.server.agent_cancel = threading.Event()
        self.server.agent_turn = None
        try:
            result = chat(
                self.server.service, body["prompt"], key=(
                    (self.server.service.secrets.get('model')
                     if self.server.service.store.get('model_key_configured', False)
                     else self.server.model_key)
                    if self.server.service.store.get('cloud_consent', False) else None
                ),
                diagnosis_requested=body["diagnosisRequested"], scene_revision=body["sceneRevision"],
                cancelled=self.server.agent_cancel.is_set,
                on_turn=lambda turn:setattr(self.server,"agent_turn",turn),
                task_ids=body.get('taskIds',()),page_context=body.get('page','agent'),
                disabled_reason='CONSENT_REQUIRED' if not self.server.service.store.get('cloud_consent',False) else 'NOT_CONFIGURED',
            )
            return 200, "ChatResponse", result
        finally:
            self.server.agent_turn=None
            self.server.chat_slot.release()


    def stream(self, task_id):
        try:
            after = int(self.headers.get("Last-Event-ID", "0"))
            if after < 0:
                raise ValueError("negative event ID")
        except ValueError:
            raise ContractError(400, "INVALID_INPUT") from None
        service = self.server.service
        with service.condition:
            task = service.get_task(task_id)
            task_events = service.events[task_id]
        self.headers_for(200, "text/event-stream; charset=utf-8")
        while True:
            with service.condition:
                service.condition.wait_for(
                    lambda: len(task_events) > after or task["state"] in TERMINAL
                )
                events = task_events[after:]
                done = task["state"] in TERMINAL
            for event in events:
                validate("Event", event)
                payload = json.dumps(event, ensure_ascii=False)
                self.wfile.write(f"id: {event['seq']}\nevent: {event['type']}\ndata: {payload}\n\n".encode())
                self.wfile.flush()
                after = event["seq"]
            if done:
                return

    def log_message(self, format, *args):
        # Request paths can contain task identifiers.
        pass


def main(*, watch_parent=False):
    if not (common.IS_MACOS or common.IS_WINDOWS):
        raise SystemExit("The network sidecar supports macOS and Windows.")
    with LoopbackHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        key = os.environ.pop("CNM_CONFIRMATION_KEY", "")
        os.environ.pop("CNM_ALLOW_LEGACY_CAMPUS_HTTP", None)
        guard = None  # Legacy data is imported without enabling authentication.
        store = Store(user_directory() / 'networkdesk.sqlite3')
        server.service = NetworkService(guard, key.encode() if len(key) >= 32 else None, store)
        from backend.migration import migrate
        try:
            if os.environ.get('CNM_TEST_DATA_DIR'):
                store.set_many({'legacy_migrated': True})
            else:
                migrate(server.service)
        except (OSError, RuntimeError, ValueError):
            server.service.notices.push('migration', '旧档案导入未完成，原数据已保留。可在设置中重新建立档案。')
        if store.get('active_profile'):
            server.service.guard = settings.active_guard(server.service)
        from backend.lifecycle import Monitor
        monitor = Monitor(server.service)
        monitor.start()
        server.chat_slot = threading.Lock()
        server.agent_cancel = threading.Event()
        server.agent_turn = None
        server.model_key = os.environ.pop("DEEPSEEK_API_KEY", None)
        parent_token = os.environ.pop("CNM_SESSION_TOKEN", None)
        server.token = parent_token or secrets.token_urlsafe(32)
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
        ready = {"port": server.server_port}
        if not parent_token:
            ready["token"] = server.token
        if watch_parent:
            def shutdown_on_eof():
                sys.stdin.buffer.read()
                server.shutdown()

            threading.Thread(target=shutdown_on_eof, daemon=True).start()
        print(json.dumps(ready), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            monitor.close()
            server.service.proxy.close()
            if guard is not None:
                guard.stop()
            if server.service.guard is not None:
                server.service.guard.stop()


if __name__ == "__main__":
    main(watch_parent=True)
