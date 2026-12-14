import http.client
import ipaddress
import json
import socket
import threading
import unittest
from unittest.mock import patch
from backend import lan_speed
from backend.privacy import redact_value
from contract.mock import validate


class LanSpeedTests(unittest.TestCase):
    def setUp(self):
        self.peer=lan_speed.Server('127.0.0.1',0,'synthetic-pairing-code')
        self.worker=threading.Thread(target=self.peer.serve_forever,daemon=True);self.worker.start()
        self.addCleanup(self.worker.join)
        self.addCleanup(self.peer.server_close)
        self.addCleanup(self.peer.shutdown)
        self.url='http://127.0.0.1:'+str(self.peer.server_port)
    def request(self,path,code=None,method='GET',body=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.peer.server_port,timeout=2)
        headers={'Authorization':'Bearer '+code} if code else {}
        try:
            connection.request(method,path,body=body,headers=headers)
            response=connection.getresponse();return response.status,response.read()
        finally:connection.close()
    def test_authentication_routes_and_size_caps(self):
        self.assertEqual(self.request('/health')[0],401)
        self.assertEqual(self.request('/health','wrong')[0],401)
        code='synthetic-pairing-code'
        status,body=self.request('/health',code)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['protocol'],'networkdesk-lan-v1')
        for path in ('/v1/status','/../../etc/passwd','http://example.com'):
            self.assertEqual(self.request(path,code)[0],404)
        self.assertEqual(self.request('/__down?bytes=190000001',code)[0],400)
        self.assertEqual(len(self.request('/__down?bytes=5',code)[1]),5)
    def test_slow_partial_headers_have_an_absolute_connection_deadline(self):
        self.peer.request_lifetime=.15
        client=socket.create_connection(('127.0.0.1',self.peer.server_port),timeout=1)
        try:
            client.sendall(b'GET /health HTTP/1.1\r\nHost: localhost\r\n')
            self.assertEqual(client.recv(1),b'')
        finally:client.close()
    def test_real_upload_download_and_budget_without_internet(self):
        with patch.object(lan_speed,'LAN_NETWORKS',(*lan_speed.LAN_NETWORKS,ipaddress.ip_network('127.0.0.0/8'))):
            result=lan_speed.measure({'server':self.url,'pairing_code':'synthetic-pairing-code','budget_bytes':2_000_000})
        self.assertGreater(result['download_mbps'],0);self.assertGreater(result['upload_mbps'],0)
        self.assertLessEqual(result['conditions']['payload_bytes'],2_000_000)
        self.assertEqual(result['conditions']['network'],'lan')
        self.assertIsNone(result['packet_loss_pct'])
        self.assertNotIn('synthetic-pairing-code',json.dumps(result))
    def test_public_loopback_hostnames_and_credentials_rejected(self):
        for url in ('https://example.com:443','http://1.1.1.1:8080','http://127.0.0.1:8080',
                    'http://192.168.1.2:8080?token=x','http://u:p@192.168.1.2:8080','http://192.168.1.2'):
            with self.assertRaises(ValueError):lan_speed.endpoint(url)
        self.assertEqual(lan_speed.endpoint('http://192.168.1.2:8080').port,8080)
    def test_cancellation_and_pairing_secret_contract_boundary(self):
        with patch.object(lan_speed,'LAN_NETWORKS',(*lan_speed.LAN_NETWORKS,ipaddress.ip_network('127.0.0.0/8'))):
            with self.assertRaises(InterruptedError):lan_speed.measure({'server':self.url,'pairing_code':'synthetic-pairing-code'},lambda:True)
        params={'server':'http://192.168.1.2:8080','network':'lan','pairing_code':'synthetic-code','budget_bytes':2_000_000}
        validate('TaskCreate',{'kind':'speed','params':params,'sceneRevision':1})
        self.assertEqual(redact_value(params)['pairing_code'],'[REDACTED]')
        for action in ('lan_server_start','lan_server_stop'):
            validate('PreviewRequest',{'action':action,'params':{},'sceneRevision':1,'target':'local'})

if __name__=='__main__':unittest.main()
