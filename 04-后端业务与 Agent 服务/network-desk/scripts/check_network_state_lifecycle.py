"""Real HTTP/process lifecycle with synthetic data, no cloud or OS writes.

Default runs source Python; --sidecar also verifies a frozen executable.
Uses only an isolated temporary database, never production history or secrets.
"""
import argparse
import json
import os
from pathlib import Path
from queue import Queue, Empty
import secrets
import socket
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.storage import Store  # noqa: E402
from backend.service import NetworkService  # noqa: E402


class Client:
    def __init__(self, directory, command):
        self.token = secrets.token_urlsafe(32)
        environment = dict(os.environ, CNM_TEST_DATA_DIR=str(directory), CNM_SESSION_TOKEN=self.token)
        for name in ('CNM_CONFIRMATION_KEY', 'DEEPSEEK_API_KEY'):
            environment.pop(name, None)
        self.process = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.opener = build_opener(ProxyHandler({}))
        ready = Queue()
        Thread(target=lambda: ready.put(self.process.stdout.readline()), daemon=True).start()
        try:
            self.port = json.loads(ready.get(timeout=45))['port']
        except (Empty, ValueError, KeyError):
            self.close()
            raise RuntimeError('Service did not become ready') from None

    def request(self, method, path, body=None, authenticated=True):
        headers = {'Content-Type': 'application/json'}
        if authenticated:
            headers['Authorization'] = 'Bearer ' + self.token
        request = Request(f'http://127.0.0.1:{self.port}{path}', method=method, headers=headers,
                          data=None if body is None else json.dumps(body).encode())
        with self.opener.open(request, timeout=15) as response:
            return json.load(response)['data']

    def denied(self, method, path, body, status, authenticated=True):
        try:
            self.request(method, path, body, authenticated)
        except HTTPError as error:
            try:
                assert error.code == status, (path, error.code)
            finally:
                error.close()
        else:
            raise AssertionError(f'{path} unexpectedly accepted')

    def close(self):
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
            raise RuntimeError('Service required forced shutdown') from None
        finally:
            if self.process.stdout:
                self.process.stdout.close()
        if hasattr(self, 'port'):
            try:
                with socket.create_connection(('127.0.0.1', self.port), timeout=2):
                    raise AssertionError('Listener survived shutdown')
            except ConnectionRefusedError:
                pass


def check(command):
    checks = []
    with tempfile.TemporaryDirectory(prefix='network-state-acceptance-') as folder:
        directory = Path(folder)
        path = directory / 'networkdesk.sqlite3'
        client = Client(directory, command)
        try:
            status = client.request('GET', '/v1/status')
            assert status['scene'] == 'unselected'
            assert not client.request('GET', '/v1/settings')['history_enabled']
            client.denied('GET', '/v1/status', None, 401, authenticated=False)
            client.request('PUT', '/v1/scene', {'scene': 'home', 'expectedRevision': status['sceneRevision']})
            client.request('PUT', '/v1/settings', {'history_enabled': True, 'model': 'deepseek-v4-pro', 'cloud_consent': False})
            profile = client.request('POST', '/v1/profiles', {'name': 'Synthetic acceptance profile',
                'username': 'synthetic-user', 'auth_url': 'https://campus.example', 'login_type': 'cmcc'})['profile']
            first_revision = client.request('GET', '/v1/status')['sceneRevision']
            checks.append('fresh_install_auth_scene_settings')
        finally:
            client.close()
        # Seed exact, explicitly synthetic completed and interrupted task rows.
        store = Store(path)
        try:
            service = NetworkService(store=store)
            with service.condition:
                completed = service.create_task('diagnose')
                service.transition(completed, 'succeeded')
                interrupted = service.create_task('diagnose')
                service.transition(interrupted, 'running')
        finally:
            store.close()
        client = Client(directory, command)
        try:
            status = client.request('GET', '/v1/status')
            assert status['scene'] == 'home' and status['sceneRevision'] > first_revision
            assert client.request('GET', '/v1/settings')['model'] == 'deepseek-v4-pro'
            assert any(row['id'] == profile['id'] for row in client.request('GET', '/v1/profiles')['profiles'])
            history = client.request('GET', '/v1/history')['tasks']
            assert any(row['taskId'] == interrupted['taskId'] and row['state'] == 'cancelled' for row in history)
            checks.append('restart_persistence_interrupted_task_cancelled')
            backup = client.request('GET', '/v1/data/backup')['path']
            # Preserve this checkpoint: clear_history intentionally updates the automatic backup.
            import shutil
            checkpoint = directory / 'selected-backup.sqlite3'
            shutil.copyfile(backup, checkpoint)
            client.request('POST', '/v1/history/clear', {})
            assert not client.request('GET', '/v1/history')['tasks']
            client.request('PUT', '/v1/scene', {'scene': 'campus', 'expectedRevision': status['sceneRevision']})
            client.denied('PUT', '/v1/scene', {'scene': 'home', 'expectedRevision': status['sceneRevision']}, 409)
            client.request('POST', '/v1/data/restore', {'path': str(checkpoint)})
            checks.append('clear_scene_stale_revision_restore_staging')
        finally:
            client.close()
        client = Client(directory, command)
        try:
            assert client.request('GET', '/v1/status')['scene'] == 'home'
            settings = client.request('GET', '/v1/settings')
            assert not settings['cloud_consent'] and not settings['guard_wanted']
            assert settings['recovery_notice']
            assert any(row['taskId'] == completed['taskId'] for row in client.request('GET', '/v1/history')['tasks'])
            client.request('POST', '/v1/history/clear', {})
            checks.append('restore_applied_original_preserved_cloud_guard_disabled')
        finally:
            client.close()
        assert list(directory.glob('networkdesk.before-restore-*'))
        # A process interrupted while preparing a restore must not brick startup.
        Path(str(path) + '.restore.pending').write_bytes(b'incomplete fixture')
        client = Client(directory, command)
        try:
            assert client.request('GET', '/v1/status')['scene'] == 'home'
            assert not client.request('GET', '/v1/history')['tasks']
            assert '准备未完成' in client.request('GET', '/v1/settings')['recovery_notice']
            checks.append('incomplete_restore_isolated_deleted_history_stays_deleted')
        finally:
            client.close()
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sidecar', type=Path)
    parser.add_argument('--output', type=Path, default=Path('build/state-lifecycle-acceptance.json'))
    args = parser.parse_args()
    command = [str(args.sidecar.resolve())] if args.sidecar else [sys.executable, '-m', 'backend.service']
    result = {'passed': True, 'mode': 'frozen' if args.sidecar else 'source', 'data': 'synthetic_isolated',
              'systemWrites': False, 'checks': check(command)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
