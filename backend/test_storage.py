import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.storage import Store
from backend.service import NetworkService


class StateTests(unittest.TestCase):
    def test_scene_and_history_survive_restart_without_reusing_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.db'
            store = Store(path)
            service = NetworkService(store=store)
            self.assertEqual(service.scene, 'unselected')
            service.route('PUT', '/v1/scene', {'scene': 'home', 'expectedRevision': service.revision})
            store.set_many({'history_enabled': True})
            with service.condition:
                task = service.create_task('diagnose')
                service.transition(task, 'succeeded')
            previous_revision = service.revision
            store.close()
            store = Store(path)
            self.addCleanup(store.close)
            service = NetworkService(store=store)
            self.assertEqual(service.scene, 'home')
            self.assertGreater(service.revision, previous_revision)
            self.assertEqual(store.history('home')[0]['taskId'], task['taskId'])
            service.route('POST', '/v1/history/clear', {})
            self.assertFalse(store.history())

    def test_profile_secret_not_in_sql_or_export_and_rebinding_invalidates_validation(self):
        store = Store()
        self.addCleanup(store.close)
        service = NetworkService(store=store)
        with patch.object(service.secrets, 'set') as write:
            _, _, result = service.route('POST', '/v1/profiles', {
                'name': '测试', 'username': 'test-user', 'password': 'private-secret',
                'auth_url': 'https://campus.example', 'login_type': 'cmcc', 'gateway': '192.0.2.1',
            })
        write.assert_called_once()
        profile = result['profile']
        self.assertNotIn('password', profile)
        raw = '\n'.join(store.db.iterdump())
        self.assertNotIn('private-secret', raw)
        profile['validated'] = True
        store.save_profile(profile)
        _, _, result = service.route('POST', '/v1/profiles', {**profile, 'auth_url': 'https://other.example'})
        self.assertFalse(result['profile']['validated'])

    def test_history_disabled_by_default(self):
        store = Store()
        self.addCleanup(store.close)
        store.task({'taskId': 'example'}, 'home')
        self.assertEqual(store.history(), [])
