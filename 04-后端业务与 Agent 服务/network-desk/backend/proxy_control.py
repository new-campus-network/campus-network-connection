"""User-confirmed local proxy and LAN sharing, separate from management HTTP."""
import hmac
import ipaddress
import secrets
import threading
import time
from datetime import timedelta

from backend.engine import Engine
from backend import repairs
from backend.campus import sign_confirmation
from backend.storage import timestamp
from contract.mock import ContractError, now, TERMINAL
from proxy_subscription import parse_subscription, fetch_subscription
from shared_proxy import get_lan_ips
from backend.sharing import InternetSharing

ACTIONS = repairs.ACTIONS | {'lan_server_start','lan_server_stop','subscription_refresh', 'sharing_check', 'update_apply', 'speed_test', 'campus_logout', 'tun_start', 'operation_cancel', 'engine_install', 'engine_start', 'engine_stop', 'node_switch', 'subscription_import',
           'sharing_start', 'sharing_stop', 'sharing_approve', 'sharing_revoke', 'sharing_rotate'}
IMPACTS = {
    'dns_auto':'将当前网络接口的DNS恢复为自动获取，解析可能短暂中断。执行前保存原设置，以便在同一网络恢复。',
    'dns_public':'将当前网络接口DNS设为1.1.1.1和223.5.5.5；校园内网域名可能无法解析。执行前保存原设置。',
    'disable_system_proxy':'停用当前用户的系统HTTP/HTTPS及PAC代理，依赖原代理的应用可能中断联网。执行前保存原设置。',
    'reconnect_network':'短暂断开并重新连接当前网络接口，进行中的连接可能中断。网络绑定变化时停止处理。',
    'restore_network':'恢复首次处理前保存的DNS和系统代理配置；只允许在原网络恢复，检测到冲突时拒绝覆盖。',
    'lan_server_start':'在当前局域网地址开放临时内网测速端口，30分钟后关闭。使用随机配对码，仅接收/发送测速字节，不提供文件和管理接口。HTTP配对码仅应在可信局域网使用。',
    'lan_server_stop':'关闭内网测速服务及其现有连接，配对码立即失效。',
    'subscription_refresh': '从受保护的原订阅地址更新；校验和保存成功前保留旧节点。',
    'sharing_check': '用同一共享实现执行回环客户端鉴权与HTTPS出口检查，不改变外部设备授权。',
    'update_apply': '安装已经校验的更新包并退出当前应用。启动检查失败会恢复旧版，个人配置保留。',
    'speed_test': '按计划参数执行网络测速（上限200MB载荷、60秒），结果记录实际条件。',
    'campus_logout': '停止校园守护并下线当前出口的本人会话。共享同一出口的连接可能一起中断。',
    'tun_start': '请求系统管理员授权，开启本机互联网 TUN 路由，局域网直连并保留系统 DNS。退出或服务失联将关闭；最长12小时需重启。与已有 VPN 可能冲突。',
    'operation_cancel': '取消正在运行的代理操作；已完成的系统授权步骤需要等待清理。',
    'engine_install': '从官方 GitHub 下载并校验固定版本 Mihomo 引擎（GPL-3.0）。',
    'engine_start': '开启本机 HTTP/SOCKS 代理端口；仅使用主动配置该端口的应用。',
    'engine_stop': '关闭本机代理端口；使用该端口的应用将中断连接。',
    'node_switch': '切换出口节点并检测；失败时恢复原节点。',
    'subscription_import': '导入 Clash / VLESS / Hysteria2 节点。原始订阅和凭据仅安全保存在本机。',
    'sharing_start': '开放局域网 HTTP/PAC 代理数据入口。新客户端须逐台批准；不开放应用管理。',
    'sharing_stop': '停止共享并关闭所有现有客户端连接。',
    'sharing_approve': '允许指定局域网 IP 使用共享；IP 可能在重新联网后变更。',
    'sharing_revoke': '撤销指定 IP，关闭全部现有连接；其他已授权设备可重新连接。',
    'sharing_rotate': '更换共享密码、撤销全部设备并关闭现有连接。重新接入须再次批准。',
}


class ProxyControl:
    def __init__(self, service, engine=None):
        self.service = service
        self.engine = engine or Engine()
        from backend.lan_speed import LocalServer
        self.lan_server = LocalServer()
        self.sharing = None
        self.pending = set()
        self.previews = {}
        self.executed = {}
        self.generation = 0
        self.operation = None
        self.cancel_event = threading.Event()

    def close(self):
        self.lan_server.stop()
        self.cancel_event.set()
        if self.sharing:
            self.sharing.stop()
        self.engine.stop()

    def snapshot(self):
        from backend.repair_journeys import rows
        visible_operation=self.operation if self.operation and (self.operation['state']=='running' or self.operation.get('scene',self.service.scene)==self.service.scene) else None
        return {'repairJourneys':rows(self.service), 'lan_speed':self.lan_server.snapshot(), 'operation': visible_operation, 'engine': self.engine.snapshot(),
                'subscription': self.service.store.get('subscription_summary', {'nodes': [], 'rejected': 0}),
                'sharing': {'running': bool(self.sharing and self.sharing.running),
                            'port': self.sharing.port if self.sharing else None,
                            'addresses': [self.sharing.host] if self.sharing and self.sharing.running else [],
                            'allowed': sorted(self.sharing.allowed) if self.sharing else [],
                            'pending': sorted(self.pending),
                            'policy': 'IP逐台授权 + HTTP代理密码；撤销会断开已有连接',
                            'username': 'networkdesk',
                            'password': self.sharing.access_password if self.sharing and self.sharing.running else None,
                            'upstream': bool(self.sharing and self.sharing.upstream_proxy)}}

    def guides(self):
        if not self.sharing or not self.sharing.running:
            return {'guides': []}
        import base64, io, qrcode
        guides=[]
        for host in [self.sharing.host]:
            url=f'http://{host}:{self.sharing.port}/'
            image=qrcode.make(url)
            buffer=io.BytesIO();image.save(buffer,format='PNG')
            guides.append({'url':url, 'pac':url+'proxy.pac', 'qr':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()})
        return {'guides':guides}

    def preview(self, body, cancelled=lambda:False):
        self.service.check_revision(body['sceneRevision'])
        if not self.service.confirmation_key:
            raise ContractError(403, 'CONFIRMATION_REQUIRED')
        action, params = body['action'], body['params']
        from backend.process import run_worker
        bound = run_worker("repair_inspect",{},cancelled,12) if action in repairs.ACTIONS else None
        if action == 'campus_logout':
            from backend.campus_sessions import snapshot
            snapshot(self.service)
        if self.operation and self.operation['state'] == 'running' and action != 'operation_cancel':
            raise ContractError(409, 'ACTION_CONFLICT')
        if self.service.active is not None and self.service.active['state'] not in TERMINAL and action not in {'operation_cancel', 'engine_stop', 'sharing_stop', 'engine_install', 'subscription_import'}:
            raise ContractError(409, 'ACTION_CONFLICT')
        if action not in ACTIONS:
            raise ContractError(400, 'INVALID_INPUT')
        if action in {'sharing_approve', 'sharing_revoke'}:
            address = ipaddress.ip_address(params['ip'])
            if address.version != 4 or address.is_loopback or address.is_multicast or address.is_unspecified:
                raise ContractError(400, 'INVALID_INPUT')
        if len(self.previews) >= 32:
            del self.previews[next(iter(self.previews))]
        identifier = secrets.token_hex(16)
        expiry = now() + timedelta(seconds=60)
        self.previews[identifier] = (body, expiry, self.generation, bound)
        return {'previewId': identifier, 'sceneRevision': self.service.revision,
                'impact': IMPACTS.get(action, '修改本机网络设置；已保存原值，可在同一网络恢复。当前动作：'+action), 'originalState': {'enabled': self.engine.running},
                'expiresAt': expiry.isoformat()}

    def execute(self, body):
        key, identifier = body['idempotencyKey'], body['previewId']
        if key in self.executed:
            previous, result = self.executed[key]
            if previous != body:
                raise ContractError(409, 'ACTION_CONFLICT')
            self.service.check_revision(result['sceneRevision'])
            return result
        stored = self.previews.get(identifier)
        if not stored or not self.service.confirmation_key or not hmac.compare_digest(
                body['confirmation'], sign_confirmation(self.service.confirmation_key, identifier)):
            raise ContractError(403, 'CONFIRMATION_REQUIRED')
        request, expiry, generation, bound = stored
        if self.service.active is not None and self.service.active['state'] not in TERMINAL:
            if request['action'] in {'engine_stop', 'sharing_stop'}:
                self.service.cancel(self.service.active)
            elif request['action'] not in {'operation_cancel', 'engine_install', 'subscription_import'}:
                raise ContractError(409, 'ACTION_CONFLICT')
        self.service.check_revision(request['sceneRevision'])
        if expiry <= now():
            del self.previews[identifier]
            raise ContractError(403, 'CONFIRMATION_REQUIRED')
        if generation != self.generation:
            raise ContractError(409, 'ACTION_CONFLICT')
        del self.previews[identifier]  # consume before side effects; no replay after partial failure
        self.generation += 1
        action, params = request['action'], request['params']
        outcome = 'failed'
        try:
            if action in repairs.ACTIONS | {'engine_install', 'subscription_import', 'subscription_refresh', 'node_switch', 'engine_start', 'tun_start'}:
                self.cancel_event.clear()
                operation = {'id': secrets.token_hex(8), 'action': action, 'state': 'running','scene':self.service.scene,'sceneRevision':self.service.revision}
                self.operation = operation
                if action in repairs.ACTIONS:
                    from backend.repair_journeys import begin
                    begin(self.service,operation,bound)
                def work():
                    outcome = 'failed'
                    try:
                        if action in repairs.ACTIONS:
                            repairs.run(self.service, action, bound, self.cancel_event.is_set)
                            if self.cancel_event.is_set():raise InterruptedError("Cancellation requested after system handoff")
                        else:
                            self.perform(action, params)
                        operation['state'] = 'succeeded'
                        outcome = 'succeeded'
                    except InterruptedError:
                        operation['state'] = 'cancelled'
                        operation['message']='已请求取消；系统授权阶段可能已完成部分修改，请复测或使用恢复原设置。'
                        outcome = 'cancelled'
                    except Exception as error:
                        if __import__('os').environ.get('CNM_TEST_DATA_DIR'):
                            import traceback, sys
                            print(type(error).__name__, file=sys.stderr)
                            traceback.print_tb(error.__traceback__, file=sys.stderr)
                        operation['state'] = 'failed'
                        operation['message'] = '操作未完成，请检查网络、订阅格式或系统授权后重试。'
                    finally:
                        if action in repairs.ACTIONS:
                            from backend.repair_journeys import finish_action
                            with self.service.condition:finish_action(self.service,operation)
                        self.service.store.event(operation['scene'], 'proxy_operation', {'action': action, 'outcome': outcome})
                threading.Thread(target=work, daemon=True).start()
                result = {'operationId': operation['id'], 'state': 'running'}
            else:
                result = self.perform(action, params)
            outcome = 'succeeded'
            result = {'sceneRevision': self.service.revision, 'action': action, 'result': result}
            if len(self.executed) >= 64:
                del self.executed[next(iter(self.executed))]
            self.executed[key] = (body.copy(), result)
            return result
        finally:
            self.service.store.event(self.service.scene, 'confirmed_action', {'action': action, 'outcome': outcome, 'at': timestamp()})

    def nodes(self):
        value=__import__('json').loads(self.service.secrets.get(self.service.store.get('proxy_node_secret','proxy-nodes')) or '[]')
        return value.get('nodes',[]) if isinstance(value,dict) else value

    def perform(self, action, params):
        if action == 'lan_server_start':
            if self.lan_server.server:raise ContractError(409,'ACTION_CONFLICT')
            from backend.lan_speed import lan_address
            hosts=[]
            for host in get_lan_ips():
                try:hosts.append(lan_address(host))
                except ValueError:pass
            if not hosts:raise ContractError(409,'UNSUPPORTED_CAPABILITY')
            return self.lan_server.start(hosts[0])
        if action == 'lan_server_stop':
            self.lan_server.stop();return {'stopped':True}
        if action == 'update_apply':
            from backend.updates import launch
            return launch(self.service)
        if action == 'sharing_check':
            return self.service.start_diagnosis('sharing_check', {})
        if action == 'speed_test':
            return self.service.start_diagnosis('speed', params)
        if action == 'campus_logout':
            from backend.campus_sessions import logout
            return logout(self.service)
        if action == 'operation_cancel':
            self.cancel_event.set()
            return {'requested': True}
        if action == 'engine_install':
            started = time.monotonic()
            return self.engine.install(lambda: self.cancel_event.is_set() or time.monotonic() - started > 120)
        if action == 'subscription_refresh':
            stored=__import__('json').loads(self.service.secrets.get(self.service.store.get('proxy_node_secret','proxy-nodes')) or '{}')
            if not isinstance(stored,dict) or not stored.get('url'):raise ValueError('No stored subscription URL')
            return self.perform('subscription_import',{'url':stored['url']})
        if action == 'subscription_import':
            raw = fetch_subscription(params['url'], timeout=15) if params.get('url') else params['text']
            nodes, rejected = parse_subscription(raw)
            if self.engine.running:
                raise ContractError(409, 'ACTION_CONFLICT')
            if len(nodes)>500:raise ValueError('Subscription node limit exceeded')
            encoded=__import__('json').dumps({'nodes':nodes,'url':params.get('url')})
            if len(encoded.encode())>100000:raise ValueError('Subscription storage limit exceeded')
            previous=self.service.store.get('proxy_node_secret','proxy-nodes')
            identifier='proxy-nodes-'+secrets.token_hex(12)
            self.service.secrets.set(identifier,encoded)
            summary = {'nodes': [{'name': n['name'], 'type': n['type']} for n in nodes], 'rejected': rejected,'can_update':bool(params.get('url'))}
            try:self.service.store.set_many({'subscription_summary': summary,'proxy_node_secret':identifier})
            except Exception:
                self.service.secrets.delete(identifier)
                raise
            try:self.service.secrets.delete(previous)
            except OSError:pass
            return summary
        if action == 'tun_start':
            nodes = self.nodes()
            return self.engine.start_tun(nodes, self.cancel_event.is_set)
        if action == 'engine_start':
            nodes = self.nodes()
            self.engine.start(nodes)
            return self.engine.snapshot()
        if action == 'engine_stop':
            if self.sharing and self.sharing.upstream_proxy:
                self.sharing.stop()
            self.engine.stop()
            return {'stopped': True}
        if action == 'node_switch':
            return self.engine.switch(params['group'], params['node'], self.cancel_event.is_set)
        if action == 'sharing_start':
            if params.get('upstream') and not self.engine.running:
                raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
            if self.sharing and self.sharing.running:
                raise ContractError(409, 'ACTION_CONFLICT')
            upstream = {'host': '127.0.0.1', 'port': self.engine.port, 'type': 'http'} if params.get('upstream') else None
            def ask(ip):
                with self.service.condition:
                    if len(self.pending) < 64:
                        self.pending.add(ip)
                return False
            addresses=get_lan_ips()
            if not addresses:raise ContractError(409,'PERMISSION_REQUIRED')
            self.sharing = InternetSharing(host=addresses[0],port=params.get('port', 8080), on_ask=ask, upstream_proxy=upstream, access_password=secrets.token_urlsafe(18))
            if not self.sharing.start():
                raise ContractError(409, 'ACTION_CONFLICT')
            return {'port': self.sharing.port}
        if action == 'sharing_stop':
            if self.sharing:
                self.sharing.stop()
            self.pending.clear()
            return {'stopped': True}
        if not self.sharing or not self.sharing.running:
            raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
        if action == 'sharing_approve':
            if params['ip'] not in self.pending:
                raise ContractError(409, 'ACTION_CONFLICT')
            with self.sharing._allow_lock:
                self.sharing.allowed.add(params['ip'])
            self.pending.discard(params['ip'])
        elif action in {'sharing_revoke', 'sharing_rotate'}:
            allowed = set(self.sharing.allowed)
            allowed.discard(params.get('ip'))
            if action == 'sharing_rotate':
                allowed.clear()
                self.sharing.access_password = secrets.token_urlsafe(18)
            self.sharing.stop()
            self.sharing.allowed = allowed
            if not self.sharing.start():
                raise ContractError(409, 'ACTION_CONFLICT')
        return {'completed': True}
