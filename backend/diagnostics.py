"""Small, bounded read-only probes. No credential-bearing URLs are accepted."""

import ipaddress
import json
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

from core import auth, common, netinfo


def inspect_connection():
    mode, ssid = netinfo.get_connection_mode()
    interface = netinfo.get_physical_interface() if common.IS_MACOS else None
    return {'mode': mode, 'ssid_available': bool(ssid), 'interface_available': bool(interface),
            'vpn': bool(netinfo.vpn_active())}


def dns_probe(host='www.baidu.com', timeout=5):
    # A child process bounds the system resolver, which has no portable per-call deadline.
    code = ('import socket,json,sys; print(json.dumps(sorted({(x[0],x[4][0]) for x in '
            'socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)})))')
    command = [sys.executable, '--resolve', host] if getattr(sys, 'frozen', False) else [sys.executable, '-c', code, host]
    started = time.monotonic()
    try:
        result = subprocess.run(command, capture_output=True,
                                timeout=timeout, **({'creationflags': common._NO_WINDOW} if common.IS_WINDOWS else {}))
        if result.returncode:
            return {'result': 'abnormal', 'reason': 'DNS_LOOKUP_FAILED'}
        addresses = json.loads(result.stdout)
        families = [row[0] for row in addresses]
        return {'result': 'normal', 'milliseconds': (time.monotonic() - started) * 1000,
                'ipv4': socket.AF_INET in families, 'ipv6': socket.AF_INET6 in families,
                'addresses': addresses}
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return {'result': 'unknown', 'reason': 'DNS_TIMEOUT'}


def public_target(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Use an HTTP(S) URL without credentials')
    resolved = dns_probe(parsed.hostname)
    if resolved['result'] != 'normal':
        return parsed, []
    addresses = resolved['addresses']
    if any(not ipaddress.ip_address(row[1]).is_global for row in addresses):
        raise ValueError('Only public website targets are supported')
    return parsed, addresses


def target_probe(url):
    parsed, resolved = public_target(url)
    if not resolved:
        return {'result': 'abnormal', 'reason': 'DNS_LOOKUP_FAILED'}
    # Never follow redirects to an unvalidated destination or forward cookies/credentials.
    import http.client

    started = time.monotonic()
    try:
        connection_type = http.client.HTTPSConnection if parsed.scheme == 'https' else http.client.HTTPConnection
        connection = connection_type(parsed.hostname, parsed.port, timeout=4)
        # Pin the already validated public address while preserving Host and TLS SNI.
        connection._create_connection = lambda address, timeout, source_address=None: socket.create_connection(
            (resolved[0][1], address[1]), timeout, source_address)
        try:
            connection.request('GET', parsed.path + ('?' + parsed.query if parsed.query else '') or '/',
                               headers={'User-Agent': 'NetworkDesk-Diagnostic/1'})
            response = connection.getresponse()
            response.read(1024)
            return {'result': 'normal' if 200 <= response.status < 300 else 'unknown',
                    'milliseconds': (time.monotonic() - started) * 1000}
        finally:
            connection.close()
    except (OSError, http.client.HTTPException):
        return {'result': 'abnormal', 'reason': 'TARGET_CONNECTION_FAILED'}


def details(params, cancelled):
    results = []
    try:
        connection = inspect_connection()
        results.append(('接入方式 · ' + connection['mode'], 'system', 'normal' if connection['mode'] != 'none' else 'unknown', None, None))
        results.append(('Wi-Fi 名称读取权限', 'system', 'normal' if connection['ssid_available'] else 'unknown', None, None))
    except Exception:
        results.append(('接入信息读取', 'system', 'unknown', None, None))
    if cancelled():
        return results
    dns = dns_probe()
    results.append(('系统 DNS 解析', 'probe', dns['result'], dns.get('milliseconds'), 'ms' if 'milliseconds' in dns else None))
    results.append(('DNS IPv4 地址记录', 'probe', 'normal' if dns.get('ipv4') else 'unknown', None, None))
    results.append(('DNS IPv6 地址记录（不代表路径连通）', 'probe', 'normal' if dns.get('ipv6') else 'unknown', None, None))
    try:
        results.append(('VPN / 隧道存在 · ' + ('是' if connection['vpn'] else '否'), 'system', 'normal', None, None))
    except UnboundLocalError:
        pass
    if cancelled():
        return results
    if params.get('website'):
        target = target_probe(params['website'])
        results.append(('指定网站 · ' + urlsplit(params['website']).hostname, 'probe', target['result'], target.get('milliseconds'), 'ms' if 'milliseconds' in target else None))
    return results
