"""Only the authenticated account's own source-IP session may be logged out."""
from urllib.parse import urlsplit
from core.selfservice import SelfServiceClient
from core import common
from contract.mock import ContractError


def client(service):
    if service.scene != 'campus' or not service.guard_available() or service.guard.fingerprint() is None:
        raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
    profile = service.guard.profile
    # This existing Dr.COM adapter has fixed HTTP endpoints; never downgrade HTTPS.
    if urlsplit(profile['auth_url']).scheme != 'http' or not profile.get('allow_http'):
        raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
    return SelfServiceClient(profile['auth_url'], profile['username'], '', profile['login_type'], timeout=5)


def snapshot(service):
    adapter = client(service)
    session = adapter.current_session()
    if not session or not session.get('online'):
        return {'current': None, 'devices': [], 'notice':'当前出口会话未确认；请使用学校官方自服务。'}
    expected = service.guard.profile['username']+common.SUFFIX.get(service.guard.profile['login_type'], '@cmcc')
    if session.get('uid') not in {expected, service.guard.profile['username']}:
        raise ContractError(409, 'PERMISSION_REQUIRED')
    devices = adapter.list_online_devices()
    return {'current': session, 'devices': [{k:v for k,v in row.items() if k!='_raw'} for row in devices],
            'notice':'列表属于当前账号；适配门户仅支持下线当前出口会话。经共享出口的设备可能一起中断。'}


def logout(service):
    state = snapshot(service)
    if not state['current']:
        raise ContractError(409, 'PERMISSION_REQUIRED')
    if service.guard:
        service.guard.stop()
    service.store.set_many({'guard_wanted': False})
    ok, _message = client(service).logout()
    verified = client(service).current_session()
    return {'loggedOut': bool(ok and verified and not verified.get('online')), 'guardStopped': True}
