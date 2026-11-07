import base64
import socket
import threading
import unittest
from unittest.mock import patch
from backend.sharing import InternetSharing

class SharingIsolationTests(unittest.TestCase):
    def setUp(self):
        with patch.object(InternetSharing,'_collect_my_ips',return_value={'127.0.0.1'}):
            self.proxy=InternetSharing(port=0,host='127.0.0.1',access_password='test-only-password',allowed={'127.0.0.1'})
        self.assertTrue(self.proxy.start());self.addCleanup(self.proxy.stop)
    def request(self,target,headers=b''):
        with socket.create_connection(('127.0.0.1',self.proxy.port),timeout=2) as connection:
            connection.sendall(b'GET '+target+b' HTTP/1.1\r\nHost: example.test\r\n'+headers+b'\r\n')
            return connection.recv(4096)
    def test_guide_does_not_contain_password_or_management(self):
        response=self.request(b'/')
        self.assertIn(b'200 OK',response);self.assertNotIn(b'test-only-password',response)
        self.assertNotIn(b'200 OK',self.request(b'/v1/status'))
    def test_authentication_required_even_for_approved_client(self):
        self.assertIn(b'407 Proxy Authentication Required',self.request(b'http://example.test/'))
    def test_authenticated_client_cannot_reach_loopback_management(self):
        header=b'Proxy-Authorization: Basic '+base64.b64encode(b'networkdesk:test-only-password')+b'\r\n'
        for target in [b'http://127.0.0.1:8081/v1/status',b'http://192.168.1.1/',b'http://[::1]:8081/']:
            self.assertIn(b'502 Bad Gateway',self.request(target,header))
    def test_revoked_device_is_rejected(self):
        self.proxy.allowed.clear()
        header=b'Proxy-Authorization: Basic '+base64.b64encode(b'networkdesk:test-only-password')+b'\r\n'
        self.assertIn(b'403 Forbidden',self.request(b'http://example.test/',header))

if __name__=='__main__':unittest.main()
