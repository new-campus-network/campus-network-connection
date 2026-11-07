"""Read-only portal verification before enabling credential-bearing actions."""

from backend import settings
from backend.process import run_worker
from contract.mock import TERMINAL
from core import auth, netinfo, portal


def run(service, task):
    params = service.task_params[task['taskId']]
    try:
        if task['kind'] == 'portal_discovery':
            urls = [p['auth_url'] for p in service.store.profiles()]
            candidates = run_worker('portal_discovery', {'urls': urls}, lambda: task['state'] in TERMINAL, 25)['candidates']
            with service.condition:
                if task['state'] in TERMINAL:
                    return
                service.portal_candidates = [{k: v for k, v in item.items() if k in {'url', 'source', 'confidence'}} for item in candidates]
                service.record(task, '发现的认证门户候选', 'probe', 'normal' if candidates else 'unknown', len(candidates), 'count')
                task['nextSteps'] = ['选择与学校官方认证地址一致的候选，填写档案后验证并绑定。']
                service.transition(task, 'succeeded' if candidates else 'partial')
            return
        profile = next((p for p in service.store.profiles() if p['id'] == params['id']), None)
        if not profile:
            raise ValueError('Profile does not exist')
        mode, ssid = netinfo.get_connection_mode()
        gateway = netinfo.get_gateway()
        if not gateway:
            raise ValueError('No gateway')
        supported = run_worker('portal_validation', {'url': profile['auth_url']}, lambda: task['state'] in TERMINAL, 10)
        if profile['auth_url'].startswith('http://') and not profile.get('allow_http'):
            supported = False
        if gateway != netinfo.get_gateway() or (ssid and ssid != netinfo.get_ssid()):
            raise ValueError('Network changed')
        with service.condition:
            if task['state'] in TERMINAL or task['sceneRevision'] != service.revision:
                return
            current_profile = next((p for p in service.store.profiles() if p['id'] == profile['id']), None)
            if current_profile != profile:
                raise ValueError('Profile changed while validation was running')
            if supported:
                profile.update(ssid=ssid or '', gateway=gateway, validated=True)
                service.store.save_profile(profile)
                if service.store.get('active_profile') == profile['id']:
                    service.guard = settings.active_guard(service)
            service.record(task, '门户特征与当前网络验证', 'probe', 'normal' if supported else 'unknown')
            task['nextSteps'] = ['当前网络已绑定，可选择该档案进行认证。'] if supported else ['未确认门户支持，请核对学校官方地址和 HTTP 选项。']
            service.transition(task, 'succeeded' if supported else 'partial')
    except Exception:
        with service.condition:
            if task['state'] not in TERMINAL:
                task['nextSteps'] = ['门户或网络验证未完成，检查地址、网络与权限后重试。']
                service.transition(task, 'partial' if task['evidence'] else 'failed')
    finally:
        with service.condition:
            service.active = None
            service.condition.notify_all()
