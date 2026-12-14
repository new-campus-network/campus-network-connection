"""Validated settings and profile API backed by the user store."""

import secrets
import os
from urllib.parse import urlsplit, urlunsplit

from backend.campus import CampusGuard
from contract.mock import ContractError

DEFAULTS = {
    'history_enabled': False, 'retention_days': 7, 'notifications': True,
    'close_to_tray': True, 'autostart': False, 'model': 'deepseek-flash',
    'cloud_consent': False, 'guard_wanted': False,
}


def snapshot(service):
    result = {k: service.store.get(k, v) for k, v in DEFAULTS.items()}
    from backend.deepseek import SUPPORTED_MODELS
    result['app_version']=os.environ.get('CNM_DESKTOP_VERSION','development')
    result['supported_models']=list(SUPPORTED_MODELS)
    result['model_key_configured'] = service.store.get('model_key_configured', False)
    result['recovery_notice'] = service.store.recovery_notice or service.store.get('data_recovery_notice')
    result['backup_warning'] = service.store.backup_error
    result['active_profile'] = service.store.get('active_profile')
    return result


def public_profile(profile):
    return {k: v for k, v in profile.items() if k not in {'password', 'secret_id'}}


def active_guard(service):
    profile_id = service.store.get('active_profile')
    profile = next((p for p in service.store.profiles() if p['id'] == profile_id), None)
    if profile is None or not profile.get('validated'):
        return None
    loaded = dict(profile, password=service.secrets.get('profile-' + profile_id))
    return CampusGuard(loaded) if CampusGuard.supports(loaded, loaded.get('allow_http', False)) else None


def profile_url(value, optional=False):
    if not value and optional:return ''
    if any(ord(char)<32 for char in value):raise ContractError(400,'INVALID_INPUT')
    parsed=urlsplit(value)
    if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password:
        raise ContractError(400,'INVALID_INPUT')
    try:parsed.port
    except ValueError:raise ContractError(400,'INVALID_INPUT') from None
    return urlunsplit((parsed.scheme,parsed.netloc,parsed.path,'',''))


def save_profile(service, body):
    profile_id = body.get('id') or secrets.token_hex(12)
    existing = next((p for p in service.store.profiles() if p['id'] == profile_id), {})
    profile = {**existing, **body, 'id': profile_id}
    for field in ('auth_url','official_url','selfservice_url'):
        if field in profile:profile[field]=profile_url(profile[field],optional=field!='auth_url')
    password = profile.pop('password', None)
    url = urlsplit(profile['auth_url'])
    if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password or url.fragment:
        raise ContractError(400, 'INVALID_INPUT')
    if profile.get('validated') and any(existing.get(k) != profile.get(k) for k in ('auth_url', 'ssid', 'gateway', 'username', 'login_type')):
        profile['validated'] = False
    profile['validated'] = existing.get('validated', False) and profile.get('validated', False)
    if password is not None:
        service.secrets.set('profile-' + profile_id, password)
        profile['has_password'] = bool(password)
    service.store.save_profile(profile)
    return {'profile': public_profile(profile)}


def routes(service, method, path, body):
    if path == '/v1/model/key' and method == 'POST':
        # Explicit settings-only read; never part of settings snapshots or agent tools.
        return {'model_key':service.secrets.get('model') if service.store.get('model_key_configured',False) else ''}
    if path == '/v1/model/test' and method == 'POST':
        draft=body.get('model_key')
        if draft is None and (not service.store.get('cloud_consent', False) or not service.store.get('model_key_configured', False)):
            raise ContractError(403, 'PERMISSION_REQUIRED')
        from backend.deepseek import test_connection
        return test_connection(draft if draft is not None else service.secrets.get('model'),body.get('model',service.store.get('model','deepseek-flash')))
    if path == '/v1/portal/candidates' and method == 'GET':
        return {'candidates': service.portal_candidates}
    if path == '/v1/profiles/import' and method == 'POST':
        imported = []
        for item in body['profiles']:
            item = {k: v for k, v in item.items() if k not in {'id', 'validated', 'password'}}
            for field in ('auth_url','official_url','selfservice_url'):
                if field in item:item[field]=profile_url(item[field],optional=field!='auth_url')
            url = urlsplit(item['auth_url'])
            if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password or url.fragment:
                raise ContractError(400, 'INVALID_INPUT')
            imported.append(dict(item, id=secrets.token_hex(12), validated=False))
        service.store.import_profiles(imported)
        return {'profiles': imported}
    if path == '/v1/settings':
        if method == 'GET':
            return snapshot(service)
        if method == 'PUT':
            if 'autostart' in body:
                from backend.system_settings import set_autostart
                set_autostart(body['autostart'])
            if 'model_key' in body:
                service.secrets.set('model', body['model_key'])
                service.store.set_many({'model_key_configured': bool(body['model_key'])})
            values = {k: v for k, v in body.items() if k in DEFAULTS}
            service.store.set_many(values)
            if body.get('history_enabled') is False:
                service.store.clear_history()
                service.repair_journeys.clear()
            return snapshot(service)
    if path == '/v1/profiles':
        if method == 'GET':
            return {'profiles': [public_profile(p) for p in service.store.profiles()],
                    'activeProfile': service.store.get('active_profile')}
        if method == 'POST':
            return save_profile(service, body)
    if path == '/v1/profiles/select' and method == 'POST':
        if not any(p['id'] == body['id'] for p in service.store.profiles()):
            raise ContractError(404, 'NOT_FOUND')
        if service.guard:
            service.guard.stop()
        service.store.set_many({'active_profile': body['id'], 'guard_wanted': False})
        service.guard = active_guard(service)
        return {'activeProfile': body['id']}
    if path == '/v1/profiles/delete' and method == 'POST':
        if service.store.get('active_profile') == body['id']:
            if service.guard:
                service.guard.stop()
            service.guard = None
            service.store.set_many({'active_profile': None, 'guard_wanted': False})
        service.secrets.delete('profile-' + body['id'])
        service.store.delete_profile(body['id'])
        return {'deleted': True}
    if path == '/v1/profiles/export' and method == 'GET':
        return {'format': 'networkdesk-profiles-v1',
                'profiles': [{k: v for k, v in public_profile(p).items() if k != 'has_password'}
                             for p in service.store.profiles()]}
    if path == '/v1/history' and method == 'GET':
        from backend.reports import report
        return report(service)
    if path == '/v1/history/clear' and method == 'POST':
        service.store.clear_history()
        service.repair_journeys.clear()
        service.tasks = {k: t for k, t in service.tasks.items() if t['state'] not in {'succeeded', 'failed', 'partial', 'cancelled'}}
        service.events = {k: v for k, v in service.events.items() if k in service.tasks}
        return {'deleted': True}
    return None
