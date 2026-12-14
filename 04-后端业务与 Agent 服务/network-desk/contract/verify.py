"""Validate G0 schemas and exercise the mock over its actual HTTP boundary."""
import json
import os
import secrets
import subprocess
import sys
import unittest
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from openapi_spec_validator import validate as validate_openapi

from mock import Draft202012Validator, FIXTURES, ROOT, SCHEMA, validate


@contextmanager
def mock(fixture):
    token = secrets.token_urlsafe(32)
    with subprocess.Popen(
        [sys.executable, str(ROOT / "mock.py"), "--fixture", fixture],
        env={**os.environ, "CNM_SESSION_TOKEN": token},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    ) as process:
        try:
            ready = json.loads(process.stdout.readline())
            if set(ready) != {"port"}:
                raise AssertionError("readiness payload must contain only the port")

            def request(path, method="GET", body=None, authenticated=True, after=None):
                headers = {"Content-Type": "application/json"}
                if authenticated:
                    headers["Authorization"] = f"Bearer {token}"
                if after is not None:
                    headers["Last-Event-ID"] = str(after)
                payload = json.dumps(body).encode() if body is not None else None
                req = Request(f"http://127.0.0.1:{ready['port']}{path}", data=payload,
                              headers=headers, method=method)
                try:
                    response = urlopen(req, timeout=10)
                except HTTPError as error:
                    response = error
                with response:
                    raw = response.read().decode()
                    if response.headers.get_content_type() == "text/event-stream":
                        events = [json.loads(line[6:]) for line in raw.splitlines()
                                  if line.startswith("data: ")]
                        for event in events:
                            validate("Event", event)
                        return response.status, events
                    body = json.loads(raw)
                    if response.headers["X-Request-ID"] != body["requestId"]:
                        raise AssertionError("request IDs differ")
                    if response.status >= 400:
                        validate("Error", body)
                    return response.status, body.get("data", body)

            yield request
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def diagnosis(revision=1):
    return {"kind": "diagnose", "sceneRevision": revision, "params": {"symptom": "no_internet"}}


class ContractTest(unittest.TestCase):
    def test_schemas_and_fixtures(self):
        Draft202012Validator.check_schema(SCHEMA)
        spec_path = ROOT / "openapi.json"
        specification = json.loads(spec_path.read_text(encoding="utf-8"))
        validate_openapi(specification, base_uri=spec_path.as_uri())
        agents = json.loads((ROOT / "agent-tools.json").read_text(encoding="utf-8"))
        for tool in agents["tools"]:
            for key in ("inputSchema", "outputSchema"):
                name = tool[key]["$ref"].rsplit("/", 1)[1]
                self.assertIn(name, SCHEMA["$defs"])
        for fixture in FIXTURES.values():
            validate("Evidence", fixture["evidence"])
        offline = FIXTURES["model_offline"]
        answer = offline["agentAnswer"]
        validate("AgentAnswer", answer)
        self.assertEqual(answer["observations"][0]["evidenceId"], offline["evidence"]["evidenceId"])

    def test_fixture_flow_and_reconnect(self):
        for fixture in ("normal", "dns_failure", "portal", "proxy_failure", "model_offline"):
            with self.subTest(fixture=fixture), mock(fixture) as call:
                code, error = call("/v1/status", authenticated=False)
                self.assertEqual((code, error["code"]), (401, "UNAUTHENTICATED"))
                self.assertEqual(call("/v1/status")[1]["scene"], "home")
                self.assertEqual(call("/v1/tasks", "POST", {"params": {"password": "bad"}})[0], 400)
                code, task = call("/v1/tasks", "POST", diagnosis())
                self.assertEqual(code, 202)
                task_path = "/v1/tasks/" + task["taskId"]
                code, events = call(task_path + "/events")
                self.assertEqual(code, 200)
                self.assertEqual([event["seq"] for event in events], [1, 2, 3, 4])
                self.assertEqual(call(task_path + "/events", after=2)[1], events[2:])
                snapshot = call(task_path)[1]
                self.assertEqual(snapshot["state"], "succeeded")
                self.assertEqual(snapshot["evidence"], [FIXTURES[fixture]["evidence"]])
                self.assertEqual(call("/v1/reports/" + task["taskId"])[1]["evidence"], snapshot["evidence"])

    def test_cancellation(self):
        with mock("cancel") as call:
            task = call("/v1/tasks", "POST", diagnosis())[1]
            path = "/v1/tasks/" + task["taskId"]
            cancelled = call(path + "/cancel", "POST")[1]
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertEqual(call(path + "/cancel", "POST")[1], cancelled)
            self.assertEqual(call(path + "/events")[1][-1]["payload"]["state"], "cancelled")

    def test_scene_and_confirmed_action(self):
        with mock("stale_scene") as call:
            auth = {"kind": "campus_auth", "sceneRevision": 1, "params": {}}
            code, error = call("/v1/tasks", "POST", auth)
            self.assertEqual((code, error["code"]), (409, "UNSUPPORTED_CAPABILITY"))
            self.assertEqual(call("/v1/scene", "PUT", {"scene": "campus", "expectedRevision": 1})[1]["sceneRevision"], 2)
            code, error = call("/v1/tasks", "POST", diagnosis())
            self.assertEqual((code, error["code"]), (409, "STALE_SCENE"))
            preview_body = {"action": "campus_guard", "target": "local", "params": {"enabled": True}, "sceneRevision": 2}
            preview = call("/v1/actions/preview", "POST", preview_body)[1]["previewId"]
            execute = {"previewId": preview, "confirmation": "no", "idempotencyKey": "enable-1"}
            self.assertEqual(call("/v1/actions/execute", "POST", execute)[0], 403)
            execute["confirmation"] = "fixture-user-approved:" + preview
            code, task = call("/v1/actions/execute", "POST", execute)
            self.assertEqual(code, 202)
            self.assertEqual(call("/v1/actions/execute", "POST", execute)[1], task)
            self.assertEqual(call("/v1/actions/execute", "POST", {**execute, "previewId": "other"})[1]["code"], "ACTION_CONFLICT")
            auth["sceneRevision"] = 2
            auth_task = call("/v1/tasks", "POST", auth)[1]["taskId"]
            next_preview = call("/v1/actions/preview", "POST", preview_body)[1]["previewId"]
            status = call("/v1/scene", "PUT", {"scene": "home", "expectedRevision": 2})[1]
            self.assertEqual(status["guard"], "paused")
            self.assertEqual(call("/v1/tasks/" + auth_task)[1]["state"], "cancelled")
            stale = {"previewId": next_preview, "confirmation": "fixture-user-approved:" + next_preview, "idempotencyKey": "enable-2"}
            self.assertEqual(call("/v1/actions/execute", "POST", stale)[1]["code"], "STALE_SCENE")


if __name__ == "__main__":
    unittest.main()
