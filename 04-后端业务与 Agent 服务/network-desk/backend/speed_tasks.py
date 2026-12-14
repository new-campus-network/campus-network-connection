"""Cancellation-bounded speed measurements with explicit sampling conditions."""

import os
import re
import subprocess
import threading
from statistics import median

from core import common, speed
from backend.diagnostics import public_target


def measure(params):
    if params.get("network") == "lan":
        from backend.lan_speed import measure as measure_lan
        return measure_lan(params)
    budget = params.get('budget_bytes', 2_000_000)
    server = params.get('server', 'https://speed.cloudflare.com')
    parsed, addresses = public_target(server)
    if not addresses or parsed.query or parsed.path not in {'', '/'}:
        raise ValueError('Speed node must be a reachable public compatible server origin')
    stop = threading.Event()
    loaded = []
    loaded_bytes = []
    ping = {'protocol': 'ICMP', 'samples': 10, 'loss_pct': None}

    def packet_probe():
        command = ['ping', '-n', '10', '-w', '1000', '1.1.1.1'] if common.IS_WINDOWS else [
            '/sbin/ping', '-c', '10', '-i', '0.2', '-W', '1000', '1.1.1.1']
        try:
            result = subprocess.run(command, capture_output=True, timeout=15,
                                    env=dict(os.environ, LC_ALL='C'),
                                    **({'creationflags': common._NO_WINDOW} if common.IS_WINDOWS else {}))
            match = re.search(rb'(\d+(?:\.\d+)?)\s*%', result.stdout)
            if match:
                ping['loss_pct'] = float(match[1])
        except (OSError, subprocess.TimeoutExpired):
            pass

    def load_probe():
        while not stop.is_set():
            try:
                sample = speed._curl_speed_request(server + '/__down?bytes=0',
                                                   physical=params.get('path') == 'physical', timeout=3, follow_redirects=False, max_download=1024, proxy_url=params.get("proxy_url"))
                loaded.append(speed._latency_from_timing(sample))
                loaded_bytes.append(sample['downloaded'])
            except Exception:
                pass
            stop.wait(1)

    load_thread = None
    def progress(text):
        nonlocal load_thread
        if load_thread is None and '下载速度' in text:
            load_thread = threading.Thread(target=load_probe, daemon=True)
            load_thread.start()

    packet_thread = threading.Thread(target=packet_probe, daemon=True)
    packet_thread.start()
    try:
        result = speed.run_speed_test(path=params.get('path', 'current'),
                                      download_bytes=int(budget * .70), upload_bytes=int(budget * .15),
                                      server=server, progress=progress, follow_redirects=False, proxy_url=params.get("proxy_url"))
    finally:
        stop.set()
        if load_thread:
            load_thread.join(timeout=7)
        packet_thread.join(timeout=16)
    result.pop('remote_ip', None)
    result['loaded_latency_ms'] = median(loaded) if loaded else None
    result['packet_loss_pct'] = ping['loss_pct']
    result['conditions'] = {
        'node': parsed.hostname, 'path': params.get('path', 'current'),
        'location': params.get('location', ''), 'budget_bytes': budget,
        'proxy_node': params.get('proxy_node'),
        'protocol': 'HTTPS payload', 'payload_bytes': int(result.get('payload_bytes', 0) + sum(loaded_bytes)),
        'packet_protocol': 'ICMP', 'packet_samples': ping['samples'], 'packet_target': '1.1.1.1',
        'latency_method': 'curl TCP/TLS timings', 'loaded_samples': len(loaded),
    }
    return result
