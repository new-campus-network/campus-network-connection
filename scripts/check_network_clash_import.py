"""Frozen sidecar Clash import acceptance with synthetic data and local credentials only."""
import os,json,subprocess,tempfile,urllib.request,hmac,hashlib,time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.storage import Store,Secrets
with tempfile.TemporaryDirectory() as d:
 env=dict(os.environ,CNM_TEST_DATA_DIR=d,CNM_SESSION_TOKEN='synthetic-test-bearer',CNM_CONFIRMATION_KEY='synthetic-test-confirm-at-least-32-characters')
 p=subprocess.Popen([str(Path(sys.argv[1]).resolve())],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
 try:
  port=json.loads(p.stdout.readline())['port']
  def req(path,data=None):
   r=urllib.request.Request(f'http://127.0.0.1:{port}'+path,headers={'Authorization':'Bearer synthetic-test-bearer','Content-Type':'application/json'},data=json.dumps(data).encode() if data is not None else None)
   return json.load(urllib.request.urlopen(r))['data']
  status=req('/v1/status')
  v=req('/v1/actions/preview',{'action':'subscription_import','target':'local','params':{'text':'proxies:\n - {name: QA, type: ss, server: example.com, port: 443, cipher: aes-128-gcm, password: synthetic-fixture-only}','url':''},'sceneRevision':status['sceneRevision']})
  ident=v['previewId'];sig=hmac.new(b'synthetic-test-confirm-at-least-32-characters',f'cnm:campus-guard:{ident}'.encode(),hashlib.sha256).hexdigest()
  req('/v1/actions/execute',{'previewId':ident,'confirmation':sig,'idempotencyKey':'synthetic-import-test'})
  for _ in range(80):
   data=req('/v1/proxy')
   if data['operation']['state']!='running':break
   time.sleep(.25)
  assert data['operation']['state']=='succeeded', 'Clash operation did not succeed'
  assert data['subscription']['nodes']==[{'name':'QA','type':'ss'}], 'Node summary mismatch'
  print('Frozen Clash import and node persistence passed (synthetic data).')
 finally:
  p.stdin.close();p.wait(timeout=15)
  store=Store(Path(d)/'networkdesk.sqlite3')
  key=store.get('proxy_node_secret')
  if key:Secrets(store).delete(key)
  store.close()
