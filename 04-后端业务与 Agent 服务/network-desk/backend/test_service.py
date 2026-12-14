import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.agent_tools import AgentTurn
from backend.campus import CampusGuard, sign_confirmation
from backend.desktop import confirm_action
from backend.service import LocalHandler, NetworkService
from contract.mock import ContractError, LoopbackHTTPServer
from core import auth


class ServiceTest(unittest.TestCase):
    def setUp(self):
        details = patch('backend.service.detail_probe', return_value=[])
        details.start()
        self.addCleanup(details.stop)
        internet = patch('backend.service.internet_probe', side_effect=lambda cancelled: auth.check_internet())
        internet.start()
        self.addCleanup(internet.stop)
        with patch("socket.getfqdn", side_effect=AssertionError("Loopback startup tried to resolve DNS")):
            self.server = LoopbackHTTPServer(("127.0.0.1", 0), LocalHandler)
        self.server.token = "test-token"
        self.server.chat_slot = threading.Lock()
        self.server.model_key = None
        self.service = self.server.service = NetworkService()
        worker = threading.Thread(target=self.server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_agent_progress_is_current_turn_only_and_disappears_across_scenes(self):
        self.assertFalse(self.request('/v1/agent/progress')['active'])
        turn=AgentTurn(self.service);self.server.agent_turn=turn
        with self.service.condition:
            task=self.service.create_task('diagnose');self.service.create_task('diagnose')
            turn.created_task_ids.add(task['taskId'])
        progress=self.request('/v1/agent/progress')
        self.assertEqual(progress['taskIds'],[task['taskId']])
        self.assertTrue(progress['active'])
        self.request('/v1/scene',{'scene':'campus','expectedRevision':self.service.revision},method='PUT')
        self.assertFalse(self.request('/v1/agent/progress')['active'])
        self.assertEqual(self.request('/v1/agent/progress')['taskIds'],[])

    def request(self, path, body=None, *, method=None, after=None):
        headers = {"Authorization": "Bearer test-token"}
        if after is not None:
            headers["Last-Event-ID"] = str(after)
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers=headers, method=method,
        )
        with urlopen(request, timeout=4) as response:
            data = response.read().decode()
            return data if response.headers["Content-Type"].startswith("text/event-stream") else json.loads(data)["data"]

    def test_shared_evidence_and_scene_scope(self):
        with patch("core.netinfo.get_gateway", return_value="192.0.2.1"), patch(
            "core.auth.check_internet", return_value=False
        ):
            status = self.request("/v1/status")
            args = {"sceneRevision": status["sceneRevision"], "params": {"symptom": "no_internet"}}
            turn = AgentTurn(self.service, diagnosis_requested=True)
            task = turn.call("start_light_diagnosis", args)
            path = "/v1/tasks/" + task["taskId"]
            events = self.request(path + "/events", after=2)
        self.assertNotIn("id: 2\n", events)
        self.assertIn("event: evidence", events)
        snapshot = self.request(path)
        self.assertEqual(snapshot["state"], "succeeded")
        self.assertEqual(snapshot["evidence"][-1]["result"], "abnormal")
        self.assertEqual(snapshot, turn.call("read_task_evidence", {"taskId": task["taskId"]}))
        report = self.request("/v1/reports/" + task["taskId"])
        self.assertEqual(report["evidence"], snapshot["evidence"])
        self.assertNotIn("192.0.2.1", json.dumps(self.request("/v1/status")))
        with self.assertRaises(ContractError) as denied:
            AgentTurn(self.service).call("start_light_diagnosis", args)
        self.assertEqual(denied.exception.code, "PERMISSION_REQUIRED")
        self.request("/v1/scene", {"scene": "campus", "expectedRevision": 1}, method="PUT")
        with self.assertRaises(ContractError) as stale:
            turn.call("read_status", {})
        self.assertEqual(stale.exception.code, "STALE_SCENE")
        with self.assertRaises(HTTPError) as stale_http:
            self.request(path)
        self.assertEqual(stale_http.exception.code, 409)

    def test_cancel_discards_in_flight_result(self):
        started, release = threading.Event(), threading.Event()

        def probe():
            started.set()
            release.wait(4)
            return True

        with patch("core.netinfo.get_gateway", return_value=None), patch(
            "core.auth.check_internet", side_effect=probe
        ):
            task = self.request("/v1/tasks", {
                "kind": "diagnose", "sceneRevision": 1, "params": {"symptom": "no_internet"},
            })
            self.assertTrue(started.wait(3))
            path = "/v1/tasks/" + task["taskId"]
            try:
                self.assertEqual(self.request(path + "/cancel", method="POST")["state"], "cancelled")
                self.assertIn("cancelled", self.request(path + "/events"))
            finally:
                release.set()
            with self.service.condition:
                self.assertTrue(self.service.condition.wait_for(lambda: self.service.active is None, 3))
        self.assertEqual(len(self.request(path)["evidence"]), 1)
        self.assertEqual(self.request("/v1/status")["connection"], "unknown")

    def test_guard_requires_confirmation_and_rechecks_before_login(self):
        key = b"test-confirmation-key"
        profile = {
            "auth_url": "https://campus.example", "gateway": "192.0.2.1",
            "username": "test-account", "password": "test-secret",
        }
        guard = self.service.guard = CampusGuard(profile)
        self.service.confirmation_key = key
        self.addCleanup(guard.stop)
        self.request("/v1/scene", {"scene": "campus", "expectedRevision": 1}, method="PUT")
        request = {
            "action": "campus_guard", "target": "local",
            "params": {"enabled": True}, "sceneRevision": 2,
        }
        with patch("core.netinfo.get_gateway", return_value="192.0.2.1") as gateway, patch(
            "core.auth.auth_reachable", return_value=True
        ), patch("core.auth.check_auth", side_effect=[False, True]), patch(
            "core.auth.try_login", return_value=True
        ) as login, patch("core.auth.check_internet", return_value=True):
            preview = self.request("/v1/actions/preview", request)
            body = {"previewId": preview["previewId"], "confirmation": "invalid", "idempotencyKey": "key"}
            with self.assertRaises(HTTPError) as denied:
                self.request("/v1/actions/execute", body)
            self.assertEqual(denied.exception.code, 403)
            body["confirmation"] = sign_confirmation(key, preview["previewId"])
            gateway.return_value = "192.0.2.2"
            with self.assertRaises(HTTPError) as changed:
                self.request("/v1/actions/execute", body)
            self.assertEqual(changed.exception.code, 409)
            login.assert_not_called()
            gateway.return_value = "192.0.2.1"
            task = self.request("/v1/actions/execute", body)
            path = "/v1/tasks/" + task["taskId"]
            self.request(path + "/events")
            snapshot = self.request(path)
            self.assertEqual(snapshot["state"], "succeeded")
            self.assertEqual(snapshot, self.request("/v1/actions/execute", body))
            self.assertEqual(snapshot["evidence"][0]["result"], "normal")
            self.assertNotIn("test-secret", json.dumps(snapshot))
            login.assert_called_once()
        self.request("/v1/scene", {"scene": "home", "expectedRevision": 2}, method="PUT")
        self.assertTrue(guard.stop_event.is_set())

    def test_desktop_decline_and_confirm_single_authentication(self):
        self.service.guard = CampusGuard({
            "auth_url": "http://campus.example", "gateway": "192.0.2.1",
            "username": "account", "password": "secret",
        })
        self.service.confirmation_key = b"desktop-test-confirmation"
        self.request("/v1/scene", {"scene": "campus", "expectedRevision": 1}, method="PUT")
        with patch("core.netinfo.get_gateway", return_value="192.0.2.1"), patch(
            "core.auth.auth_reachable", return_value=True
        ), patch("core.auth.check_auth", side_effect=[False, True]), patch(
            "core.auth.try_login", return_value=True
        ) as login, patch("core.auth.check_internet", return_value=True):
            def decline(impact):
                self.assertIn("HTTP", impact)
                return False

            self.assertIsNone(confirm_action(self.service, "campus_auth", True, decline))
            login.assert_not_called()
            task_id = confirm_action(self.service, "campus_auth", True, lambda _: True)
            path = "/v1/tasks/" + task_id
            self.request(path + "/events")
            self.assertEqual(self.request(path)["state"], "succeeded")
            self.assertEqual(self.request("/v1/status")["guard"], "inactive")
            login.assert_called_once()

    def test_speed_and_model_offline_fallback(self):
        with patch("backend.service.run_worker", return_value={
            "latency_ms": 10, "jitter_ms": 1, "download_mbps": 50, "upload_mbps": 20,
            "remote_ip": "192.0.2.1",
        }):
            task = self.request("/v1/tasks", {"kind": "speed", "sceneRevision": 1, "params": {}})
            path = "/v1/tasks/" + task["taskId"]
            self.request(path + "/events")
        report = self.request("/v1/reports/" + task["taskId"])
        self.assertEqual(len(report["evidence"]), 6)
        self.assertEqual(report["evidence"][-1]["result"], "unknown")
        self.assertNotIn("192.0.2.1", json.dumps(report))
        reply = self.request("/v1/chat", {
            "prompt": "查看网络状态", "sceneRevision": 1, "diagnosisRequested": False,
        })
        self.assertEqual(reply["source"], "local")
