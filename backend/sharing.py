"""Internet-only HTTP/PAC data plane. It has no local management forwarding."""
import base64
import hmac
import ipaddress
import socket
import threading
import time
from urllib.parse import urlsplit

from shared_proxy import SharedProxy
import proxy_transport


class InternetSharing(SharedProxy):
    def __init__(self, *args, access_password='', **kwargs):
        super().__init__(*args, **kwargs)
        self.access_password=access_password
        self.generation=0
        self.session=threading.local()

    def start(self):
        if self.running:return True
        self.generation+=1
        return super().start()

    def stop(self):
        self.generation+=1
        self._running=False
        if self._listener:
            try:self._listener.close()
            except OSError:pass
        with self._connections_lock:connections=list(self._connections)
        for connection in connections:
            try:connection.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            connection.close()
        deadline=time.monotonic()+1
        for worker in self._threads[:]:
            worker.join(max(0,min(.1,deadline-time.monotonic())))
        self._threads=[]

    def _accept_loop(self):
        listener=self._listener
        while self.running and self._listener is listener:
            try:
                client,address=listener.accept()
                worker=threading.Thread(target=self._handle,args=(client,address[0]),daemon=True)
                worker.start()
                self._threads=[item for item in self._threads if item.is_alive()]+[worker]
            except socket.timeout:continue
            except OSError:break

    def _connect(self, host, port, timeout=10):
        # Resolve once and pin the validated address, including when using the local upstream.
        addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise PermissionError('Local and private management targets are not shared')
        if not self.running or getattr(self.session,'generation',self.generation)!=self.generation:
            raise OSError('Sharing session ended')
        address=addresses[0][4][0]
        if any(item[4][0] in self._my_ips for item in addresses):raise PermissionError('Local target blocked')
        return super()._connect(address,port,timeout)

    def _handle(self, client, client_ip):
        self.session.generation=self.generation
        with self._connections_lock:
            if len(self._connections) >= 64:
                client.close()
                return
            self._connections.add(client)
            self._active_clients[client_ip]=self._active_clients.get(client_ip,0)+1
        try:
            client.settimeout(10)
            data=bytearray()
            while b'\r\n\r\n' not in data and len(data)<32768:
                chunk=client.recv(min(4096,32768-len(data)))
                if not chunk:return
                data.extend(chunk)
            if b'\r\n\r\n' not in data:return
            header,rest=bytes(data).split(b'\r\n\r\n',1)
            lines=header.split(b'\r\n')
            method,target,version=lines[0].split(b' ')
            if version not in {b'HTTP/1.0',b'HTTP/1.1'}:return
            # Only origin-form guide/PAC is public. Absolute local URLs never bypass ACL.
            if method==b'GET' and target in {b'/',b'/proxy.pac'}:
                host=client.getsockname()[0]
                if target==b'/proxy.pac':
                    body=('function FindProxyForURL(url,host){return "PROXY %s:%d";}'%(host,self.port)).encode()
                    mime=b'application/x-ns-proxy-autoconfig'
                else:
                    body=('个人网络助手 HTTP 共享\n代理地址 %s:%d\nPAC http://%s:%d/proxy.pac\n'
                          '请在电脑上批准设备 IP。用户名 networkdesk，密码请向电脑使用者索取。\n'
                          '本入口不提供应用管理或其他本机服务。'%(host,self.port,host,self.port)).encode()
                    mime=b'text/plain; charset=utf-8'
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: '+mime+b'\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
                return
            if not self._check_allow(client_ip):
                client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');return
            expected=b'Basic '+base64.b64encode(('networkdesk:'+self.access_password).encode())
            supplied=next((line.split(b':',1)[1].strip() for line in lines[1:] if line.lower().startswith(b'proxy-authorization:')),b'')
            if not hmac.compare_digest(supplied,expected):
                client.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="NetworkDesk"\r\nContent-Length: 0\r\n\r\n');return
            if method==b'CONNECT':
                parsed=urlsplit('//'+target.decode('ascii'))
                port=parsed.port or 443
            elif method in {b'GET',b'POST',b'PUT',b'PATCH',b'DELETE',b'HEAD',b'OPTIONS'}:
                parsed=urlsplit(target.decode('ascii'))
                if parsed.scheme!='http':raise ValueError('Unsupported proxy target')
                port=parsed.port or 80
            else:raise ValueError('Unsupported proxy method')
            if not parsed.hostname or parsed.username or parsed.password:raise ValueError('Invalid authority')
            upstream=self._connect(parsed.hostname,port)
            if upstream is None:raise OSError('Upstream unavailable')
            if method==b'CONNECT':
                client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                self._relay(client,upstream,rest)
            else:
                path=parsed.path or '/'
                if parsed.query:path+='?'+parsed.query
                self._relay(client,upstream,proxy_transport.forward_head(lines,method,path.encode())+rest)
        except (OSError,ValueError):
            try:client.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
            except OSError:pass
        finally:
            with self._connections_lock:
                self._connections.discard(client)
                remaining=self._active_clients.get(client_ip,1)-1
                if remaining>0:self._active_clients[client_ip]=remaining
                else:self._active_clients.pop(client_ip,None)
            client.close()
