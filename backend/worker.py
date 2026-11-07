"""Private executable worker entry points. Input is bounded JSON on stdin."""

import json
import sys


def run(mode):
    payload = json.loads(sys.stdin.buffer.read(512001))
    if mode == 'model':
        from backend.deepseek import complete
        from urllib.error import HTTPError
        try:result=complete(payload['key'],payload['messages'],payload['tools'],payload.get('model','deepseek-flash'))
        except HTTPError as error:result={'_provider_error':'AUTHENTICATION' if error.code in {401,403} else ('RATE_LIMITED' if error.code==429 else ('QUOTA' if error.code==402 else 'NETWORK_OR_RESPONSE'))}
    elif mode == 'repair_inspect':
        from backend.repairs import inspect
        result=inspect()
    elif mode == 'speed':
        from backend.speed_tasks import measure
        result = measure(payload)
    elif mode == 'node_probe':
        from urllib.request import Request,build_opener,ProxyHandler
        from urllib.parse import quote
        url='http://127.0.0.1:'+str(int(payload['port']))+'/proxies/'+quote(payload['node'],safe='')+'/delay?url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=5000'
        request=Request(url,headers={'Authorization':'Bearer '+payload['secret']})
        with build_opener(ProxyHandler({})).open(request,timeout=7) as response:result=json.loads(response.read(65536))
    elif mode == 'sharing_check':
        from backend.sharing_check import run
        result=run(payload)
    elif mode == 'internet':
        from backend.netprobe import online
        result = online()
    elif mode == 'portal_discovery':
        from core import portal
        result = portal.discover_auth_servers(payload['urls'])
    elif mode == 'portal_validation':
        from core import portal, auth
        status, body = auth.http_get(payload['url'], timeout=5, physical=True)
        text=auth.decode_gbk(body[:131072]).lower()
        result = status == 200 and any(marker in text for marker in ('dr.com','drcom','eportal'))
    elif mode == 'details':
        from backend.diagnostics import details
        result = details(payload, lambda: False)
    else:
        raise ValueError('Unknown worker mode')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    run(sys.argv[1])
