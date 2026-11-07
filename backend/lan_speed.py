"""Paired LAN throughput test: no file access, proxying, or management routes."""
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from statistics import median
from urllib.parse import parse_qs, urlsplit

LAN_NETWORKS=tuple(ipaddress.ip_network(value) for value in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
MAX_PAYLOAD=190_000_000


def lan_address(value):
    try:address=ipaddress.ip_address(value)
    except ValueError:raise ValueError('请输入另一台设备的局域网 IPv4 地址，不使用域名。') from None
    if not any(address in network for network in LAN_NETWORKS):
        raise ValueError('仅支持 10.x、172.16–31.x、192.168.x 局域网地址。')
    return str(address)


def endpoint(value):
    parsed=urlsplit(value)
    if parsed.scheme not in {'http','https'} or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'','/'}:
        raise ValueError('测速地址仅包含协议、局域网地址和端口。')
    lan_address(parsed.hostname or '')
    if not parsed.port:raise ValueError('请填写测速服务端口。')
    return parsed


class Server(ThreadingHTTPServer):
    request_lifetime=55
    daemon_threads=True
    block_on_close=False
    def __init__(self,host,port,code):
        self.code=code
        self.slots=threading.BoundedSemaphore(16)
        self.sockets=set();self.lock=threading.Lock()
        super().__init__((host,port),Handler)
    def process_request(self,request,address):
        if not self.slots.acquire(False):request.close();return
        with self.lock:self.sockets.add(request)
        try:super().process_request(request,address)
        except Exception:
            with self.lock:self.sockets.discard(request)
            self.slots.release();raise
    def process_request_thread(self,request,address):
        def expire():
            try:request.shutdown(socket.SHUT_RDWR);request.close()
            except OSError:pass
        deadline=threading.Timer(self.request_lifetime,expire);deadline.daemon=True;deadline.start()
        try:super().process_request_thread(request,address)
        finally:
            deadline.cancel()
            with self.lock:self.sockets.discard(request)
            self.slots.release()
    def close_clients(self):
        with self.lock:clients=list(self.sockets)
        for client in clients:
            try:client.shutdown(socket.SHUT_RDWR);client.close()
            except OSError:pass


class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*args):pass
    def setup(self):super().setup();self.connection.settimeout(5)
    def reply(self,status,body=b''):
        self.send_response(status);self.send_header('Content-Length',str(len(body)))
        self.send_header('Connection','close');self.end_headers()
        if body:self.wfile.write(body)
        self.close_connection=True
    def authorized(self):
        if not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+self.server.code):
            self.reply(401);return False
        return True
    def do_GET(self):
        try:
            if not self.authorized():return
            parsed=urlsplit(self.path)
            if parsed.path=='/health' and not parsed.query:
                self.reply(200,b'{"protocol":"networkdesk-lan-v1"}');return
            if parsed.path!='/__down':self.reply(404);return
            query=parse_qs(parsed.query,strict_parsing=True)
            if set(query)!={'bytes'} or len(query['bytes'])!=1:raise ValueError
            amount=int(query['bytes'][0])
            if not 0<=amount<=MAX_PAYLOAD:raise ValueError
            self.send_response(200);self.send_header('Content-Length',str(amount))
            self.send_header('Cache-Control','no-store');self.send_header('Connection','close');self.end_headers()
            chunk=os.urandom(65536)
            while amount:
                count=min(amount,len(chunk));self.wfile.write(chunk[:count]);amount-=count
            self.close_connection=True
        except (ValueError,TypeError):self.reply(400)
        except OSError:pass
    def do_POST(self):
        try:
            if not self.authorized():return
            if self.path!='/__up':self.reply(404);return
            if self.headers.get('Transfer-Encoding'):raise ValueError
            amount=int(self.headers.get('Content-Length','-1'))
            if not 0<=amount<=MAX_PAYLOAD:raise ValueError
            remaining=amount;deadline=time.monotonic()+50
            while remaining:
                if time.monotonic()>deadline:raise TimeoutError
                chunk=self.rfile.read(min(65536,remaining))
                if not chunk:raise OSError('Incomplete upload')
                remaining-=len(chunk)
            self.reply(200,json.dumps({'received':amount}).encode())
        except (ValueError,TypeError):self.reply(400)
        except OSError:pass


class LocalServer:
    def __init__(self):self.server=None;self.thread=None;self.timer=None;self.code=None
    def start(self,host):
        lan_address(host)
        if self.server:raise ValueError('测速服务已运行')
        code=secrets.token_urlsafe(18)
        server=Server(host,0,code)
        self.server=server;self.code=code
        self.thread=threading.Thread(target=server.serve_forever,daemon=True);self.thread.start()
        self.timer=threading.Timer(1800,self.stop);self.timer.daemon=True;self.timer.start()
        return self.snapshot()
    def stop(self):
        if self.timer:self.timer.cancel();self.timer=None
        server=self.server;self.server=None;self.code=None
        if server:
            server.shutdown();server.close_clients();server.server_close()
    def snapshot(self):
        server=self.server;code=self.code
        return {'running':bool(server),'url':('http://'+server.server_address[0]+':'+str(server.server_port)) if server else None,
                'pairing_code':code if server else None,'expires_seconds':1800}


def measure(params,cancelled=lambda:False):
    parsed=endpoint(params['server'])
    code=params.get('pairing_code','')
    if not code or len(code)>128:raise ValueError('需要对端显示的配对码。')
    budget=params.get('budget_bytes',2_000_000)
    if not 1_000_000<=budget<=MAX_PAYLOAD:raise ValueError('Invalid budget')
    started=time.monotonic();payload=0;latencies=[];loaded=[];stop=threading.Event();load_active=threading.Event()
    def connection():
        if cancelled():raise InterruptedError
        cls=http.client.HTTPSConnection if parsed.scheme=='https' else http.client.HTTPConnection
        return cls(parsed.hostname,parsed.port,timeout=4)
    def get(path,limit,count=True):
        nonlocal payload
        conn=connection();begin=time.monotonic()
        try:
            conn.request('GET',path,headers={'Authorization':'Bearer '+code})
            response=conn.getresponse()
            if response.status!=200:raise ValueError('配对码错误或测速服务不可用。')
            length=int(response.getheader('Content-Length','-1'))
            if not 0<=length<=limit:raise ValueError('Invalid response size')
            total=0
            if count and length>1024:load_active.set()
            while total<length:
                if cancelled():raise InterruptedError
                if time.monotonic()-started>55:raise TimeoutError
                chunk=response.read(min(65536,length-total))
                if not chunk:raise OSError('Incomplete sample')
                total+=len(chunk)
            if count:payload+=total
            return total,max(.000001,time.monotonic()-begin)
        finally:
            if count and path.startswith("/__down?bytes=") and limit>1024:load_active.clear()
            conn.close()
    # Confirm the peer protocol before sending a throughput upload.
    conn=connection()
    try:
        conn.request('GET','/health',headers={'Authorization':'Bearer '+code})
        response=conn.getresponse();body=response.read(1025);payload+=len(body)
        if response.status!=200 or len(body)>1024 or json.loads(body).get('protocol')!='networkdesk-lan-v1':
            raise ValueError('请连接个人网络助手的内网测速服务。')
    finally:conn.close()
    for _ in range(6):latencies.append(get('/__down?bytes=0',0)[1]*1000)
    def load_probe():
        while not stop.is_set():
            if not load_active.wait(.1):continue
            try:
                latency=get('/__down?bytes=0',0,False)[1]*1000
                if load_active.is_set():loaded.append(latency)
            except (OSError,ValueError):pass
            stop.wait(.25)
    probe=threading.Thread(target=load_probe,daemon=True);probe.start()
    try:
        down,down_time=get('/__down?bytes='+str(int(budget*.65)),int(budget*.65))
        upload=int(budget*.30);conn=connection();begin=time.monotonic()
        try:
            conn.putrequest('POST','/__up');conn.putheader('Authorization','Bearer '+code)
            conn.putheader('Content-Length',str(upload));conn.endheaders();load_active.set()
            remaining=upload;chunk=os.urandom(65536)
            while remaining:
                if cancelled():raise InterruptedError
                if time.monotonic()-started>55:raise TimeoutError
                size=min(remaining,len(chunk));conn.send(chunk[:size]);remaining-=size;payload+=size
            response=conn.getresponse();body=response.read(1025);payload+=len(body)
            if response.status!=200 or len(body)>1024 or json.loads(body).get('received')!=upload:raise ValueError('Upload not confirmed')
            up_time=max(.000001,time.monotonic()-begin)
        finally:load_active.clear();conn.close()
    finally:stop.set();probe.join(5)
    return {'latency_ms':median(latencies),'jitter_ms':sum(abs(a-b) for a,b in zip(latencies,latencies[1:]))/5,
            'download_mbps':down*8/down_time/1_000_000,'upload_mbps':upload*8/up_time/1_000_000,
            'loaded_latency_ms':median(loaded) if loaded else None,'packet_loss_pct':None,
            'conditions':{'network':'lan','node':parsed.hostname+':'+str(parsed.port),'path':'lan_direct',
                          'location':params.get('location',''),'budget_bytes':budget,'payload_bytes':payload,
                          'protocol':'NetworkDesk LAN HTTP payload v1','latency_method':'HTTP request round trip',
                          'packet_protocol':'not measured','packet_samples':0,'loaded_samples':len(loaded)}}
