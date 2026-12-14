"""Small, bounded read-only probes. No credential-bearing URLs are accepted."""

import ipaddress
import json
import re
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

from core import common, netinfo


def inspect_connection():
    mode, ssid = netinfo.get_connection_mode()
    interface = netinfo.get_physical_interface() if common.IS_MACOS else None
    if common.IS_WINDOWS:
        try:
            result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                "(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1).InterfaceIndex"],
                capture_output=True,timeout=3,creationflags=common._NO_WINDOW)
            interface=int(result.stdout.decode('ascii').strip()) if result.returncode==0 else None
        except (OSError,ValueError,subprocess.TimeoutExpired):pass
    return {'gateway':netinfo.get_gateway(), 'mode': mode, 'ssid': ssid, 'interface': interface, 'ssid_available': bool(ssid), 'interface_available': bool(interface),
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


def gateway_probe(gateway):
    import ipaddress
    ipaddress.ip_address(gateway)
    argv=['ping','-n','2','-w','1000',gateway] if common.IS_WINDOWS else ['/sbin/ping','-n','-c','2','-W','1000',gateway]
    try:
        result=subprocess.run(argv,capture_output=True,timeout=4,
                              **({'creationflags':common._NO_WINDOW} if common.IS_WINDOWS else {}))
        return 'normal' if result.returncode==0 else 'unknown'
    except (OSError,subprocess.TimeoutExpired):return 'unknown'


def radio_info(interface):
    if common.IS_WINDOWS:
        data=netinfo._run_decode(['netsh','wlan','show','interfaces'],timeout=4)
        signal=re.search(r'(?:Signal|信号)\s*:\s*(\d+)%',data,re.I)
        channel=re.search(r'(?:Channel|频道|信道)\s*:\s*(\d+)',data,re.I)
        return {'signal_percent':int(signal[1]) if signal else None, 'channel':int(channel[1]) if channel else None}
    try:
        result=subprocess.run(['/usr/sbin/system_profiler','SPAirPortDataType','-json'],capture_output=True,timeout=6)
        data=json.loads(result.stdout)
        def find(value):
            if isinstance(value,dict):
                if value.get('_name')==interface:
                    current=value.get('spairport_current_network_information',{})
                    return {'channel':current.get('spairport_network_channel'),'signal':current.get('spairport_signal_noise')}
                for item in value.values():
                    found=find(item)
                    if found:return found
            elif isinstance(value,list):
                for item in value:
                    found=find(item)
                    if found:return found
            return None
        return find(data) or {}
    except (OSError,ValueError,subprocess.TimeoutExpired):return {}


def details(params, cancelled):
    results = []
    connection = {}
    try:
        connection = inspect_connection()
        results.append(('接入方式 · ' + connection['mode'], 'system', 'normal' if connection['mode'] != 'none' else 'unknown', None, None))
        results.append(('Wi-Fi 名称读取权限', 'system', 'normal' if connection['ssid_available'] else 'unknown', None, None))
    except Exception:
        results.append(('接入信息读取', 'system', 'unknown', None, None))
    if cancelled():
        return {'rows': results, 'connection': connection}
    gateway=netinfo.get_gateway()
    if gateway:
        results.append(('默认网关 ICMP（受过滤时无法确认）','probe',gateway_probe(gateway),None,None))
    radio=radio_info(connection.get('interface')) if connection.get('mode')=='wifi' else {}
    connection['radio']=radio
    if radio.get('signal_percent') is not None:
        results.append(('Wi-Fi 信号（系统百分比）','system','normal',radio['signal_percent'],'%'))
    else:
        results.append(('Wi-Fi 信号与频段（系统未提供时待确认）','system','normal' if radio.get('signal') else 'unknown',None,None))
    from backend.netprobe import sample, TARGETS
    import concurrent.futures
    def family_probe(family):
        return ('IPv'+str(family)+' HTTPS 系统路径（失败时不推断全网故障）','probe',
                'normal' if sample(*TARGETS[0],family=family) else 'unknown',None,None)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results.extend(pool.map(family_probe,[4,6]))
    if connection.get('vpn') and not cancelled():
        physical=sample(*TARGETS[0],physical=True)
        results.append(('HTTPS 物理路径对照','probe','normal' if physical else 'unknown',None,None))
    dns = dns_probe()
    results.append(('系统 DNS 解析', 'probe', dns['result'], dns.get('milliseconds'), 'ms' if 'milliseconds' in dns else None))
    results.append(('DNS IPv4 地址记录', 'probe', 'normal' if dns.get('ipv4') else 'unknown', None, None))
    results.append(('DNS IPv6 地址记录（不代表路径连通）', 'probe', 'normal' if dns.get('ipv6') else 'unknown', None, None))
    try:
        results.append(('VPN / 隧道存在 · ' + ('是' if connection['vpn'] else '否'), 'system', 'normal', None, None))
    except UnboundLocalError:
        pass
    if cancelled():
        return {'rows': results, 'connection': connection}
    if params.get('website'):
        target = target_probe(params['website'])
        results.append(('指定网站 · ' + urlsplit(params['website']).hostname, 'probe', target['result'], target.get('milliseconds'), 'ms' if 'milliseconds' in target else None))
    return {'rows': results, 'connection': connection}
