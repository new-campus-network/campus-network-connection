"""Exercise an isolated loopback instance of the same authenticated data plane."""
import base64
import http.client
import secrets
import ssl
from backend.sharing import InternetSharing
import certifi


def run(params):
    password=secrets.token_urlsafe(24)
    proxy=InternetSharing(host='127.0.0.1',port=0,allowed={'127.0.0.1'},access_password=password,upstream_proxy=params.get('upstream'))
    if not proxy.start():raise RuntimeError('Shared listener unavailable')
    try:
        connection=http.client.HTTPSConnection('127.0.0.1',proxy.port,timeout=6,
            context=ssl.create_default_context(cafile=certifi.where()))
        authorization='Basic '+base64.b64encode(('networkdesk:'+password).encode()).decode()
        connection.set_tunnel('www.apple.com',443,headers={'Proxy-Authorization':authorization})
        try:
            connection.request('GET','/library/test/success.html')
            response=connection.getresponse();body=response.read(4096)
            return response.status==200 and b'Success' in body
        finally:connection.close()
    finally:proxy.stop()
