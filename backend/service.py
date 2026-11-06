"""Local G0 sidecar for network status and read-only diagnostics."""

import hmac
import json
import os
import secrets
import signal
import sys
import threading
from datetime import timedelta
from http.server import ThreadingHTTPServer

from backend.campus import load_guard, sign_confirmation
from backend.deepseek import chat
from contract.mock import ContractError, Handler, TERMINAL, now, validate
from core import auth, common, netinfo, speed


class NetworkService:
    def __init__(self, guard=None, confirmation_key=None):
        self.scene = "home"
        self.revision = 1
        self.condition = threading.Condition()
        self.tasks = {}
        self.events = {}
        self.active = None
        self.observation = None
        self.guard = guard
        self.confirmation_key = confirmation_key
        self.previews = {}
        self.executions = {}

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
            "ssid": {"value": None, "reason": "NOT_OBSERVED"},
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
        task["state"] = state
        self.emit(task, "state", {"state": state})

    def record(self, task, target, source, result, measurement=None, unit=None):
        evidence = {
            "evidenceId": secrets.token_hex(8), "targetLabel": target,
            "source": source, "result": result, "observedAt": now().isoformat(),
            "measurement": measurement, "unit": unit,
            "reason": "NOT_OBSERVED" if result == "unknown" else None,
        }
        task["evidence"].append(evidence)
        self.emit(task, "evidence", evidence)

    def diagnose(self, task):
        try:
            gateway = bool(netinfo.get_gateway())
            with self.condition:
                if task["state"] in TERMINAL:
                    return
                self.record(task, "默认网关", "system", "normal" if gateway else "unknown")
            online = auth.check_internet()
            with self.condition:
                if task["state"] in TERMINAL:
                    return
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
            measurements = speed.run_speed_test(
                download_bytes=1_000_000, upload_bytes=200_000, progress=progress,
            )
            with self.condition:
                if task["state"] in TERMINAL:
                    return
                for key, label, unit in (
                    ("latency_ms", "延迟", "ms"), ("jitter_ms", "抖动", "ms"),
                    ("download_mbps", "下载", "Mbps"), ("upload_mbps", "上传", "Mbps"),
                ):
                    self.record(task, label, "probe", "normal", measurements[key], unit)
                self.transition(task, "succeeded")
        except Exception:
            with self.condition:
                if task["state"] not in TERMINAL:
                    task["nextSteps"] = ["测速服务未返回有效结果，请稍后重试。"]
                    self.transition(task, "failed")
        finally:
            with self.condition:
                self.active = None
                self.condition.notify_all()

    def create_task(self, kind):
        if len(self.tasks) >= 64:
            oldest = next(key for key, task in self.tasks.items() if task["state"] in TERMINAL)
            del self.tasks[oldest]
            del self.events[oldest]
        task_id = secrets.token_hex(8)
        task = {
            "taskId": task_id, "kind": kind, "sceneRevision": self.revision,
            "state": "queued", "evidence": [], "nextSteps": [], "executedActions": [],
        }
        self.tasks[task_id] = task
        self.events[task_id] = []
        self.transition(task, "queued")
        return task

    def start_diagnosis(self, kind="diagnose"):
        if self.active is not None:
            raise ContractError(409, "ACTION_CONFLICT")
        task = self.create_task(kind)
        self.active = task
        self.transition(task, "running")
        worker = self.diagnose if kind == "diagnose" else self.measure_speed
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
                self.transition(task, "succeeded" if result == "normal" else "partial")

    def route(self, method, path, body):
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
                        ("speed", True), ("campus_auth", self.guard_available()),
                        ("campus_guard", self.guard_available()),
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
                self.observation = None
            return 200, "StatusResponse", self.status()
        if (method, path) == ("POST", "/v1/tasks"):
            self.check_revision(body["sceneRevision"])
            if body["kind"] == "campus_auth":
                raise ContractError(403, "CONFIRMATION_REQUIRED")
            return 202, "TaskResponse", self.start_diagnosis(body["kind"])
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
    def dispatch(self, body):
        if (self.command, self.path) != ("POST", "/v1/chat"):
            return super().dispatch(body)
        if not self.server.chat_slot.acquire(blocking=False):
            raise ContractError(409, "ACTION_CONFLICT")
        try:
            result = chat(
                self.server.service, body["prompt"], key=self.server.model_key,
                diagnosis_requested=body["diagnosisRequested"], scene_revision=body["sceneRevision"],
            )
            return 200, "ChatResponse", result
        finally:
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
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        key = os.environ.pop("CNM_CONFIRMATION_KEY", "")
        allow_http = os.environ.pop("CNM_ALLOW_LEGACY_CAMPUS_HTTP", "") == "1"
        guard = load_guard(allow_legacy_http=allow_http) if len(key) >= 32 else None
        server.service = NetworkService(guard, key.encode() if guard is not None else None)
        server.chat_slot = threading.Lock()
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
            if guard is not None:
                guard.stop()


if __name__ == "__main__":
    main()
