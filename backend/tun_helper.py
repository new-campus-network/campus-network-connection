"""Narrow elevated worker: verify pinned archive, fixed TUN config, parent lease.

No shell, arbitrary command, config include, provider, or persistent system DNS.
A lost lease stops the engine, removing its process-owned TUN interface/routes.
"""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

PINNED = {
    'darwin': '060b64b0f2c9a310831db0fe4adb2878de67bfa606c311813c1f13966aa504b6',
    'win32': '7aaf636a4f2172dcd8ec34ac4f52797b059195e5afd6409508c963e545f8864d',
}


def configuration(request):
    if set(request) != {'archive', 'nodes', 'controller', 'port', 'secret', 'lease', 'stop'}:
        raise ValueError('Invalid privileged request')
    for key in ('controller', 'port'):
        if type(request[key]) is not int or not 1024 <= request[key] <= 65535:
            raise ValueError('Invalid port')
    if not isinstance(request['secret'], str) or not 32 <= len(request['secret']) <= 128:
        raise ValueError('Invalid secret')
    nodes = request['nodes']
    if not isinstance(nodes, list) or len(nodes) > 500:
        raise ValueError('Invalid nodes')
    allowed = {'name','type','server','port','uuid','password','udp','network','tls','servername',
               'skip-cert-verify','flow','client-fingerprint','reality-opts','ws-opts','grpc-opts',
               'sni','obfs','obfs-password'}
    for node in nodes:
        if not isinstance(node, dict) or set(node)-allowed or node.get('type') not in {'vless','hysteria2'}:
            raise ValueError('Unsupported privileged node')
        if not isinstance(node.get('name'), str) or not isinstance(node.get('server'), str):
            raise ValueError('Invalid node identity')
    return {'mixed-port': request['port'], 'allow-lan': False, 'bind-address':'127.0.0.1',
            'external-controller': '127.0.0.1:'+str(request['controller']), 'secret':request['secret'],
            'mode':'rule','log-level':'silent','ipv6':True,'proxies':nodes,
            'proxy-groups':[{'name':'节点选择','type':'select','proxies':[n['name'] for n in nodes] or ['DIRECT']}],
            'rules':['IP-CIDR,127.0.0.0/8,DIRECT','IP-CIDR,10.0.0.0/8,DIRECT','IP-CIDR,172.16.0.0/12,DIRECT','IP-CIDR,192.168.0.0/16,DIRECT','IP-CIDR,169.254.0.0/16,DIRECT','IP-CIDR6,fc00::/7,DIRECT','IP-CIDR6,fe80::/10,DIRECT','MATCH,节点选择'],
            'dns':{'enable':True,'listen':'127.0.0.1:0','enhanced-mode':'redir-host',
                   'nameserver':['https://1.1.1.1/dns-query','https://dns.alidns.com/dns-query']},
            'tun':{'enable':True,'stack':'mixed','auto-route':True,'strict-route':True,
                   'auto-detect-interface':True,'dns-mode':'disabled','dns-hijack':['any:53'],
                   'route-exclude-address':['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16','fc00::/7','fe80::/10']}}


def run(request_path):
    elevated = bool(__import__('ctypes').windll.shell32.IsUserAnAdmin()) if sys.platform == 'win32' else os.geteuid() == 0
    if not elevated:
        raise PermissionError('Administrator permission required')
    raw = Path(request_path).read_bytes()
    if len(raw) > 512_000:
        raise ValueError('Request exceeds limit')
    request = json.loads(raw)
    config = configuration(request)
    archive = Path(request['archive']).read_bytes()
    if len(archive) > 100_000_000 or hashlib.sha256(archive).hexdigest() != PINNED[sys.platform]:
        raise ValueError('Pinned archive mismatch')
    if sys.platform == 'darwin':
        binary = gzip.decompress(archive)
    else:
        with ZipFile(io.BytesIO(archive)) as source:
            names = [name for name in source.namelist() if name.endswith('.exe')]
            if len(names) != 1:
                raise ValueError('Unexpected engine archive')
            binary = source.read(names[0])
    lease, stop = Path(request['lease']), Path(request['stop'])
    with tempfile.TemporaryDirectory(prefix='networkdesk-tun-') as directory:
        base = Path(directory)
        executable = base / ('mihomo.exe' if sys.platform == 'win32' else 'mihomo')
        executable.write_bytes(binary)
        executable.chmod(0o700)
        config_file = base/'runtime.json'
        config_file.write_text(json.dumps(config,ensure_ascii=False))
        config_file.chmod(0o600)
        process = subprocess.Popen([str(executable),'-d',directory,'-f',str(config_file)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic()+12*60*60
        try:
            while process.poll() is None and time.monotonic()<deadline:
                if stop.exists() or not lease.exists() or time.time()-lease.stat().st_mtime > 15:
                    break
                time.sleep(1)
        finally:
            try:
                from urllib.request import Request, build_opener, ProxyHandler
                client=build_opener(ProxyHandler({}))
                update=Request('http://127.0.0.1:'+str(request['controller'])+'/configs',
                               data=b'{"tun":{"enable":false}}',method='PATCH',
                               headers={'Content-Type':'application/json','Authorization':'Bearer '+request['secret']})
                with client.open(update,timeout=2) as response:response.read(1024)
            except Exception:
                pass
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=3)

if __name__ == '__main__':
    run(sys.argv[1])
