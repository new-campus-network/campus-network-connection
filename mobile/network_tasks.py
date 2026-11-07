"""Portable mobile tasks with payload limits and no desktop process dependency."""
import json
import ssl
import time
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def opener():
    return build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=__import__('certifi').where())))


def diagnose(cancelled=lambda: False):
    results = []
    for url, name, expected in [
        ('https://www.apple.com/library/test/success.html', 'Apple HTTPS', b'Success'),
        ('https://www.baidu.com', 'Baidu HTTPS', b'<')]:
        if cancelled():
            raise InterruptedError
        start = time.monotonic()
        try:
            with opener().open(url, timeout=8) as response:
                data = response.read(32768)
                result = 'normal' if response.status == 200 and expected in data else 'unknown'
                results.append({'target': name, 'result': result, 'milliseconds': round((time.monotonic()-start)*1000, 1)})
        except Exception:
            results.append({'target': name, 'result': 'unknown', 'reason': '目标不可达、证书或网络受限'})
    return {'kind': 'diagnose', 'results': results, 'at': time.time()}


def speed(cancelled=lambda: False):
    budget = 2_000_000
    started = time.monotonic()
    with opener().open('https://speed.cloudflare.com/__down?bytes=1000000', timeout=15) as response:
        total = 0
        while total < 1_000_000:
            if cancelled() or time.monotonic()-started > 50:
                raise InterruptedError
            chunk = response.read(min(32768, 1_000_000-total))
            if not chunk:
                break
            total += len(chunk)
    down_duration = time.monotonic()-started
    if total < 65536:
        raise RuntimeError('下载样本不足')
    upload = b'\0' * 200_000
    start_up = time.monotonic()
    if cancelled():
        raise InterruptedError
    with opener().open(Request('https://speed.cloudflare.com/__up', data=upload, method='POST',
                               headers={'Content-Type':'application/octet-stream'}), timeout=15) as response:
        response.read(1024)
    up_duration = time.monotonic()-start_up
    return {'kind':'speed', 'at':time.time(), 'node':'speed.cloudflare.com', 'path':'当前手机网络',
            'download_mbps':round(total*8/1_000_000/max(down_duration,.001),2),
            'upload_mbps':round(len(upload)*8/1_000_000/max(up_duration,.001),2),
            'payload_bytes':total+len(upload), 'budget_bytes':budget,
            'notice':'HTTP 传输平均速率；不代表 ICMP 丢包或信号强度。'}


def answer(question, records, key=None, consent=False, model="deepseek-flash"):
    if model not in {"deepseek-flash","deepseek-v4-pro"}:raise ValueError("Unsupported model")
    from privacy import redact, redact_value
    if key and consent:
        body = {'model':model,'max_tokens':600,'thinking':{'type':'disabled'},
                'messages':[{'role':'system','content':'根据提供的真实网络证据用中文解释。无证据时说明待检测，不声称已修复。不能运行命令或索要密码。'},
                            {'role':'user','content':redact(question)+'\n'+json.dumps(redact_value(records[-2:]),ensure_ascii=False)}]}
        with opener().open(Request('https://api.deepseek.com/chat/completions', data=json.dumps(body).encode(),
                                   headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}), timeout=15) as response:
            return redact(json.load(response)['choices'][0]['message']['content'])
    latest = records[-1] if records else None
    return '本地助手：'+ ('当前没有检测证据，请先运行网络检查。' if latest is None else
            '最近观测：'+json.dumps(latest,ensure_ascii=False)+'。先确认接入方式；单个目标失败不能判定全网故障。校园场景可检查官方认证页，家庭场景可移动位置后对照测速。')


def lan_speed(cancelled, server, code):
    try:
        from lan_speed import measure
    except ImportError:
        from backend.lan_speed import measure
    result=measure({'server':server,'pairing_code':code,'budget_bytes':2_000_000},cancelled)
    result.update(kind='lan_speed',at=time.time())
    return result
