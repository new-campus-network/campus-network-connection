"""Actual curl transfers against a controlled server, with no public network dependency."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import os,threading,unittest
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
from core import speed

class Endpoint(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        amount=int(parse_qs(urlsplit(self.path).query).get('bytes',['0'])[0])
        self.send_response(200);self.send_header('Content-Length',str(amount));self.end_headers()
        if amount:self.server.download_requested+=amount
        try:
            while amount:
                size=min(amount,16384);self.wfile.write(b'x'*size);amount-=size
        except OSError:pass
    def do_POST(self):
        remaining=int(self.headers['Content-Length']);total=remaining
        while remaining:
            data=self.rfile.read(min(16384,remaining))
            if not data:break
            remaining-=len(data)
        self.server.upload_received+=total-remaining
        result=str(total-remaining).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(result)));self.end_headers();self.wfile.write(result)

class SpeedBudgetTests(unittest.TestCase):
    def setUp(self):
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Endpoint)
        self.server.daemon_threads=True;self.server.download_requested=0;self.server.upload_received=0
        worker=threading.Thread(target=self.server.serve_forever,daemon=True);worker.start()
        self.addCleanup(worker.join);self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        proxy=patch.dict(os.environ,{'NO_PROXY':'127.0.0.1','no_proxy':'127.0.0.1'});proxy.start();self.addCleanup(proxy.stop)
        self.origin='http://127.0.0.1:'+str(self.server.server_port)
    def test_actual_transfer_budget_and_success_denominator(self):
        result=speed.run_speed_test(server=self.origin,download_bytes=1_300_000,upload_bytes=300_000,follow_redirects=False)
        self.assertEqual(self.server.download_requested,1_300_000)
        self.assertEqual(self.server.upload_received,300_000)
        self.assertLessEqual(result['payload_bytes'],2_000_000)
        self.assertEqual(result['success_rate'],100)
        self.assertGreater(result['download_mbps'],0);self.assertGreater(result['upload_mbps'],0)
    def test_oversized_response_is_rejected(self):
        with self.assertRaises(RuntimeError):speed._curl_speed_request(self.origin+'/__down?bytes=100000',max_download=4096,follow_redirects=False)
