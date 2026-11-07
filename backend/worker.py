"""Private executable worker entry points. Input is bounded JSON on stdin."""

import json
import sys


def run(mode):
    payload = json.loads(sys.stdin.buffer.read(65537))
    if mode == 'speed':
        from backend.speed_tasks import measure
        result = measure(payload)
    elif mode == 'internet':
        from backend.netprobe import online
        result = online()
    elif mode == 'portal_discovery':
        from core import portal
        result = portal.discover_auth_servers(payload['urls'])
    elif mode == 'portal_validation':
        from core import portal, auth
        status, body = auth.http_get(payload['url'], timeout=5, physical=True)
        result = status == 200 and portal._portal_like(auth.decode_gbk(body[:131072]))
    elif mode == 'details':
        from backend.diagnostics import details
        result = details(payload, lambda: False)
    else:
        raise ValueError('Unknown worker mode')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    run(sys.argv[1])
