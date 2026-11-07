"""Loopback fixture service for the G0 contracts."""
import argparse
from copy import deepcopy
import hmac
import json
import os
import secrets
import signal
from socketserver import TCPServer
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

ROOT = Path(__file__).resolve().parent
SCHEMA = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
FIXTURES = json.loads((ROOT / "fixtures.json").read_text(encoding="utf-8"))
TERMINAL = {"cancelled", "succeeded", "failed", "partial"}


def validate(name, value):
    Draft202012Validator(
        {**SCHEMA, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
    ).validate(value)


def now():
    return datetime.now(timezone.utc)


class LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer normally reverse-resolves the bind address. The local IPC
        # service already has a numeric loopback address and needs no DNS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class ContractError(Exception):
    def __init__(self, status, code, **details):
        self.status = status
        self.code = code
        self.details = details


class MockService:
    def __init__(self, fixture):
        self.fixture = fixture
        self.scene = "home"
        self.revision = 1
        self.guard_enabled = False
        self.tasks = {}
        self.events = {}
        self.reports = {}
        self.previews = {}
        self.executions = {}
        self.condition = threading.Condition()

    def status(self):
        unknown = {"value": None, "reason": "NOT_OBSERVED"}
        return {
            "scene": self.scene, "sceneRevision": self.revision,
            "observedAt": now().isoformat(), "connection": "unknown",
            "gateway": unknown, "ssid": unknown,
            "guard": (
                "inactive" if not self.guard_enabled
                else "paused" if self.scene == "home" else "running"
            ),
        }

    def check_revision(self, revision):
        if revision != self.revision:
            raise ContractError(409, "STALE_SCENE", currentRevision=self.revision)

    def check_campus(self):
        if self.scene != "campus":
            raise ContractError(409, "UNSUPPORTED_CAPABILITY")

    def emit(self, task, kind, payload):
        events = self.events[task["taskId"]]
        events.append({
            "taskId": task["taskId"], "seq": len(events) + 1,
            "sceneRevision": task["sceneRevision"], "type": kind,
            "timestamp": now().isoformat(), "payload": payload,
        })
        self.condition.notify_all()

    def transition(self, task, state):
        if task["state"] not in TERMINAL:
            task["state"] = state
            self.emit(task, "state", {"state": state})

    def create(self, kind):
        task_id = secrets.token_hex(8)
        task = {
            "taskId": task_id, "kind": kind, "sceneRevision": self.revision,
            "state": "queued", "evidence": [], "nextSteps": [], "executedActions": [],
        }
        self.tasks[task_id] = task
        self.events[task_id] = []
        self.emit(task, "state", {"state": "queued"})
        return task

    def finish(self, task):
        # Long enough to reproduce cancellation or a scene switch by hand.
        time.sleep(3 if self.fixture in {"cancel", "stale_scene"} else 0.25)
        with self.condition:
            if task["state"] in TERMINAL:
                return
            if task["kind"] == "diagnose":
                fixture = FIXTURES[self.fixture]
                evidence = fixture["evidence"]
                task["evidence"] = [evidence]
                task["nextSteps"] = fixture["nextSteps"]
                self.emit(task, "evidence", evidence)
            self.transition(task, "succeeded")
            self.reports[task["taskId"]] = {
                "reportId": task["taskId"], "sceneRevision": task["sceneRevision"],
                "evidence": task["evidence"], "nextSteps": task["nextSteps"],
            }

    def route(self, method, path, body):
        if (method, path) == ("POST", "/v1/chat"):
            self.check_revision(body["sceneRevision"])
            return 200, "ChatResponse", {
                "text": "模型未连接，当前为模拟场景。", "source": "local",
                "taskIds": [], "evidenceIds": [],
            }
        if (method, path) == ("GET", "/v1/status"):
            return 200, "StatusResponse", self.status()
        if (method, path) == ("GET", "/v1/capabilities"):
            capabilities = []
            for kind in ("diagnose", "speed", "campus_auth", "campus_guard", "report"):
                available = self.scene == "campus" or not kind.startswith("campus_")
                capabilities.append({
                    "kind": kind, "available": available,
                    "reason": None if available else "UNSUPPORTED_CAPABILITY",
                })
            return 200, "CapabilitiesResponse", {
                "platform": "mock", "sceneRevision": self.revision,
                "capabilities": capabilities,
            }
        if (method, path) == ("PUT", "/v1/scene"):
            self.check_revision(body["expectedRevision"])
            if self.scene != body["scene"]:
                self.revision += 1
                self.scene = body["scene"]
                for task in self.tasks.values():
                    if task["kind"] == "campus_auth":
                        self.transition(task, "cancelled")
            return 200, "StatusResponse", self.status()
        if (method, path) == ("POST", "/v1/tasks"):
            self.check_revision(body["sceneRevision"])
            if body["kind"] == "campus_auth":
                self.check_campus()
            task = self.create(body["kind"])
            self.transition(task, "running")
            threading.Thread(target=self.finish, args=(task,), daemon=True).start()
            return 202, "TaskResponse", task
        if (method, path) == ("POST", "/v1/actions/preview"):
            self.check_revision(body["sceneRevision"])
            self.check_campus()
            preview = {
                "previewId": secrets.token_hex(8), "sceneRevision": self.revision,
                "impact": "模拟切换本机校园守护。",
                "originalState": {"enabled": self.guard_enabled},
                "expiresAt": (now() + timedelta(seconds=60)).isoformat(),
            }
            action = body["action"]
            if action == "campus_auth":
                if not body["params"]["enabled"]:
                    raise ContractError(400, "INVALID_INPUT")
                preview["impact"] = "模拟单次校园认证并复测。"
            self.previews[preview["previewId"]] = (preview, body["params"]["enabled"], action)
            return 200, "PreviewResponse", preview
        if (method, path) == ("POST", "/v1/actions/execute"):
            return 202, "TaskResponse", self.execute(body)
        if method == "GET" and path.startswith("/v1/reports/"):
            report = self.reports.get(path.removeprefix("/v1/reports/"))
            if report is None:
                raise ContractError(404, "NOT_FOUND")
            self.check_revision(report["sceneRevision"])
            return 200, "ReportResponse", report
        if path.startswith("/v1/tasks/"):
            task_id, _, suffix = path.removeprefix("/v1/tasks/").partition("/")
            task = self.get_task(task_id)
            if method == "GET" and not suffix:
                return 200, "TaskResponse", task
            if method == "POST" and suffix == "cancel":
                if task["state"] not in TERMINAL:
                    self.transition(task, "cancelling")
                    self.transition(task, "cancelled")
                return 200, "TaskResponse", task
        raise ContractError(404, "NOT_FOUND")

    def get_task(self, task_id):
        if task_id not in self.tasks:
            raise ContractError(404, "NOT_FOUND")
        return self.tasks[task_id]

    def execute(self, body):
        preview_id = body["previewId"]
        key = body["idempotencyKey"]
        if key in self.executions:
            executed_body, task = self.executions[key]
            if executed_body != body:
                raise ContractError(409, "ACTION_CONFLICT")
            return task
        stored = self.previews.get(preview_id)
        if stored is None:
            raise ContractError(403, "CONFIRMATION_REQUIRED")
        preview, enabled, action = stored
        self.check_revision(preview["sceneRevision"])
        if (
            body["confirmation"] != "fixture-user-approved:" + preview_id
            or now() >= datetime.fromisoformat(preview["expiresAt"])
        ):
            raise ContractError(403, "CONFIRMATION_REQUIRED")
        self.check_campus()
        if preview["originalState"]["enabled"] != self.guard_enabled:
            raise ContractError(409, "ACTION_CONFLICT")
        task = self.create(action)
        if action == "campus_guard":
            self.guard_enabled = enabled
        task["executedActions"] = [action]
        self.transition(task, "succeeded")
        self.executions[key] = (body, task)
        del self.previews[preview_id]
        return task


class Handler(BaseHTTPRequestHandler):
    def request_schema(self, method, path):
        return None

    def headers_for(self, status, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Request-ID", self.request_id)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def json_response(self, status, schema, body):
        validate(schema, body)
        self.headers_for(status, "application/json; charset=utf-8")
        self.wfile.write(json.dumps(body, ensure_ascii=False).encode("utf-8"))

    def parse_body(self, schema):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError("body length")
            body = json.loads(self.rfile.read(size))
            validate(schema, body)
            return body
        except (ValueError, ValidationError):
            raise ContractError(400, "INVALID_INPUT") from None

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
        self.headers_for(200, "text/event-stream; charset=utf-8")
        while True:
            with service.condition:
                service.condition.wait_for(
                    lambda: len(service.events[task_id]) > after or task["state"] in TERMINAL
                )
                events = service.events[task_id][after:]
                done = task["state"] in TERMINAL
            for event in events:
                validate("Event", event)
                payload = json.dumps(event, ensure_ascii=False)
                self.wfile.write(f"id: {event['seq']}\nevent: {event['type']}\ndata: {payload}\n\n".encode())
                self.wfile.flush()
                after = event["seq"]
            if done:
                return

    def dispatch(self, body):
        service = self.server.service
        with service.condition:
            return deepcopy(service.route(self.command, self.path, body))

    def handle_contract_request(self):
        self.request_id = secrets.token_hex(8)
        try:
            expected = ("Bearer " + self.server.token).encode()
            supplied = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(supplied, expected):
                raise ContractError(401, "UNAUTHENTICATED")
            if self.command == "GET" and self.path.startswith("/v1/tasks/") and self.path.endswith("/events"):
                self.stream(self.path.split("/")[3])
                return
            schema = {
                ("PUT", "/v1/scene"): "SceneChange",
                ("POST", "/v1/tasks"): "TaskCreate",
                ("POST", "/v1/chat"): "ChatRequest",
                ("POST", "/v1/actions/preview"): "PreviewRequest",
                ("POST", "/v1/actions/execute"): "Execute",
            }.get((self.command, self.path)) or self.request_schema(self.command, self.path)
            body = self.parse_body(schema) if schema else None
            status, result, data = self.dispatch(body)
            self.json_response(status, result, {"requestId": self.request_id, "data": data})
        except ContractError as error:
            self.json_response(error.status, "Error", {
                "requestId": self.request_id, "code": error.code,
                "message": error.code, "retryable": False, "details": error.details,
            })
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = do_POST = do_PUT = handle_contract_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=FIXTURES, default="dns_failure")
    args = parser.parse_args()
    with LoopbackHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.service = MockService(args.fixture)
        parent_token = os.environ.get("CNM_SESSION_TOKEN")
        server.token = parent_token or secrets.token_urlsafe(32)
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
        ready = {"port": server.server_port}
        if not parent_token:
            ready["token"] = server.token
        print(json.dumps(ready), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
