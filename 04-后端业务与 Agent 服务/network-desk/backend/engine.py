"""Install a pinned upstream engine and control its loopback-only API."""

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import threading
import shlex
from urllib.parse import quote
from urllib.request import build_opener, ProxyHandler, Request
from zipfile import ZipFile

from backend.storage import user_directory
from contract.mock import ContractError
from core import common

VERSION = 'v1.19.33'
ASSETS = {
    'darwin': ('mihomo-darwin-arm64-v1.19.33.gz', '060b64b0f2c9a310831db0fe4adb2878de67bfa606c311813c1f13966aa504b6'),
    'win32': ('mihomo-windows-amd64-compatible-v1.19.33.zip', '7aaf636a4f2172dcd8ec34ac4f52797b059195e5afd6409508c963e545f8864d'),
}


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Engine:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory else user_directory() / 'engine'
        self.binary = self.directory / ('mihomo.exe' if common.IS_WINDOWS else 'mihomo')
        self.process = None
        self.controller = None
        self.port = None
        self.secret = secrets.token_urlsafe(32)
        self.config_file = self.directory / 'runtime.json'
        self.lease = self.directory / 'lease'
        self.stop_file = self.directory / 'stop'
        self.elevated = False
        self.recovery_required = None
        self.client = build_opener(ProxyHandler({}))

    def install(self, cancelled=lambda: False):
        name, digest = ASSETS[sys.platform]
        url = f'https://github.com/MetaCubeX/mihomo/releases/download/{VERSION}/{name}'
        data = bytearray()
        with self.client.open(url, timeout=15) as response:
            while chunk := response.read(65536):
                if cancelled():
                    raise InterruptedError
                data.extend(chunk)
                if len(data) > 100_000_000:
                    raise ValueError('Engine archive exceeds limit')
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Engine archive checksum mismatch')
        if name.endswith('.gz'):
            binary = gzip.decompress(data)
        else:
            with ZipFile(io.BytesIO(data)) as archive:
                candidates = [item for item in archive.namelist() if item.endswith('.exe')]
                if len(candidates) != 1:
                    raise ValueError('Unexpected engine archive')
                binary = archive.read(candidates[0])
        self.directory.mkdir(parents=True, exist_ok=True)
        self.directory.joinpath('archive').write_bytes(data)
        temporary = self.binary.with_suffix('.download')
        temporary.write_bytes(binary)
        os.chmod(temporary, 0o700)
        temporary.replace(self.binary)
        manifest = {'version': VERSION, 'sha256': hashlib.sha256(binary).hexdigest(),
                    'source': 'https://github.com/MetaCubeX/mihomo', 'license': 'GPL-3.0',
                    'archive_sha256': digest}
        self.directory.joinpath('manifest.json').write_text(json.dumps(manifest))
        return manifest

    def installed(self):
        try:
            manifest = json.loads(self.directory.joinpath('manifest.json').read_text())
            return self.binary.is_file() and hashlib.sha256(self.binary.read_bytes()).hexdigest() == manifest['sha256']
        except (OSError, ValueError, KeyError):
            return False

    def start(self, nodes):
        if self.running:
            return
        if not self.installed():
            raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
        self.controller, self.port = free_port(), free_port()
        config = {
            'mixed-port': self.port, 'allow-lan': False, 'bind-address': '127.0.0.1',
            'external-controller': f'127.0.0.1:{self.controller}', 'secret': self.secret,
            'mode': 'rule', 'log-level': 'warning', 'ipv6': True,
            'proxies': nodes,
            'proxy-groups': [{'name': '节点选择', 'type': 'select', 'proxies': [p['name'] for p in nodes] or ['DIRECT']}],
            'rules': ['IP-CIDR,127.0.0.0/8,DIRECT','IP-CIDR,10.0.0.0/8,DIRECT','IP-CIDR,172.16.0.0/12,DIRECT','IP-CIDR,192.168.0.0/16,DIRECT','IP-CIDR,169.254.0.0/16,DIRECT','IP-CIDR6,fc00::/7,DIRECT','IP-CIDR6,fe80::/10,DIRECT','MATCH,节点选择'], 'tun': {'enable': False},
        }
        self.config_file.write_text(json.dumps(config, ensure_ascii=False))
        os.chmod(self.config_file, 0o600)
        kwargs = {'creationflags': common._NO_WINDOW} if common.IS_WINDOWS else {}
        worker=[sys.executable, '--engine-worker'] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'backend.engine_worker']
        self.process = subprocess.Popen(worker+[str(self.binary), str(self.directory), str(self.config_file)],
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
        deadline = time.monotonic() + 8
        try:
            while time.monotonic() < deadline and self.running:
                try:
                    self.request('GET', '/version')
                    return
                except OSError:
                    time.sleep(.1)
            raise RuntimeError('Local engine did not become ready')
        except Exception:
            self.stop()
            raise

    def start_tun(self, nodes, cancelled=lambda: False):
        if self.running:
            raise ContractError(409, 'ACTION_CONFLICT')
        if not self.installed() or not self.directory.joinpath('archive').is_file():
            raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
        self.controller, self.port = free_port(), free_port()
        self.stop_file.unlink(missing_ok=True)
        self.lease.touch()
        self.elevated = True
        request_file = self.directory / 'tun-request.json'
        request_file.write_text(json.dumps({'archive': str(self.directory/'archive'), 'nodes': nodes,
            'controller': self.controller, 'port': self.port, 'secret': self.secret,
            'lease': str(self.lease), 'stop': str(self.stop_file)}, ensure_ascii=False))
        request_file.chmod(0o600)
        command = [sys.executable, '--tun-helper', str(request_file)] if getattr(sys, 'frozen', False) else [
            sys.executable, str(Path(__file__).with_name('tun_helper.py')), str(request_file)]
        if common.IS_MACOS:
            # AppleScript receives a quoted command as data; user approval is OS-mediated.
            shell = shlex.join(command)
            script = 'do shell script ' + json.dumps(shell, ensure_ascii=False) + ' with administrator privileges'
            self.process = subprocess.Popen(['/usr/bin/osascript', '-e', script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            def psquote(value): return "'" + str(value).replace("'", "''") + "'"
            arguments = subprocess.list2cmdline(command[1:])
            script = 'Start-Process -FilePath '+psquote(command[0])+' -ArgumentList '+psquote(arguments)+' -Verb RunAs -Wait'
            self.process = subprocess.Popen(['powershell.exe','-NoProfile','-Command',script],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=common._NO_WINDOW)
        def heartbeat():
            while self.running and not os.path.exists(self.stop_file):
                self.lease.touch()
                time.sleep(2)
        threading.Thread(target=heartbeat, daemon=True).start()
        try:
            deadline = time.monotonic()+90
            while self.running and time.monotonic()<deadline:
                if cancelled(): raise InterruptedError
                try:
                    self.request('GET', '/version')
                    return self.snapshot()
                except OSError: time.sleep(.2)
            raise RuntimeError('TUN administrator approval or startup failed')
        except Exception:
            self.stop()
            raise
        finally:
            request_file.unlink(missing_ok=True)

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    def stop(self):
        if self.elevated:
            self.stop_file.touch()
            self.lease.unlink(missing_ok=True)
        if self.running:
            try:
                self.request('PATCH', '/configs', {'tun': {'enable': False}})
            except OSError:
                pass
            if self.process.stdin:
                self.process.stdin.close()
            elif not self.elevated:
                self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.process = None
        self.elevated = False
        self.directory.joinpath('tun-request.json').unlink(missing_ok=True)
        self.config_file.unlink(missing_ok=True)

    def request(self, method, path, body=None):
        if not self.running:
            raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
        request = Request(f'http://127.0.0.1:{self.controller}{path}',
                          data=json.dumps(body).encode() if body is not None else None,
                          method=method, headers={'Authorization': 'Bearer ' + self.secret,
                                                  'Content-Type': 'application/json'})
        with self.client.open(request, timeout=8 if '/delay?' in path else 1) as response:
            payload = response.read(2_000_000)
            return json.loads(payload) if payload else {}

    def snapshot(self):
        result = {'installed': self.installed(), 'running': self.running, 'version': VERSION,
                  'port': self.port if self.running else None, 'scope': '本机 TUN（互联网路由；局域网直连）' if self.elevated and self.running else '本机 HTTP/SOCKS 端口', 'groups': [], 'recovery_required':self.recovery_required}
        if self.running:
            values = self.request('GET', '/proxies').get('proxies', {})
            result['groups'] = [{'name': name, 'current': value.get('now'), 'nodes': value['all']}
                                for name, value in values.items() if 'all' in value]
            result['tun_enabled'] = self.request('GET', '/configs').get('tun', {}).get('enable', False)
        return result

    def switch(self, group, node, cancelled=lambda:False):
        state = self.request('GET', '/proxies')['proxies']
        if group not in state or node not in state[group].get('all', []):
            raise ContractError(400, 'INVALID_INPUT')
        original = state[group].get('now')
        path = '/proxies/' + quote(group, safe='')
        if cancelled():raise InterruptedError
        self.request('PUT', path, {'name': node})
        try:
            from backend.process import run_worker
            sample = run_worker('node_probe', {'port':self.controller,'secret':self.secret,'node':node}, cancelled, 8)
            if not sample.get('delay'):
                raise RuntimeError('Node check failed')
            return sample
        except Exception:
            if original:
                try:self.request('PUT', path, {'name': original})
                except Exception:
                    self.recovery_required={'group':group,'previous':original}
                    raise RuntimeError('Node check and rollback failed; restart the proxy') from None
            raise
