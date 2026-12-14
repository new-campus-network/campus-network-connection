"""Opt-in real model -> frozen service -> diagnostic -> report acceptance.

Uses the system-stored test credential, temporary data, read-only network probes,
no native confirmation key, and never writes system network configuration.
"""
import argparse,json,os,secrets,subprocess,sys,tempfile,time
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.storage import Store,Secrets


def main():
    parser=argparse.ArgumentParser();parser.add_argument('sidecar');parser.add_argument('--cloud',action='store_true',required=True);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='networkdesk-agent-live-') as directory:
        root=Path(directory);store=Store(root/'networkdesk.sqlite3')
        try:
            if not Secrets(store).get('model'):raise RuntimeError('Test credential is unavailable')
            store.set_many({'scene':'home','model':'deepseek-flash','cloud_consent':True,'model_key_configured':True,'legacy_migrated':True})
        finally:store.close()
        env=dict(os.environ,CNM_TEST_DATA_DIR=str(root));env.pop('CNM_CONFIRMATION_KEY',None);env.pop('DEEPSEEK_API_KEY',None)
        token=secrets.token_urlsafe(32);env['CNM_SESSION_TOKEN']=token
        process=subprocess.Popen([str(Path(args.sidecar).resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,text=True)
        try:
            port=json.loads(process.stdout.readline())['port'];opener=build_opener(ProxyHandler({}))
            def request(path,body=None):
                req=Request(f'http://127.0.0.1:{port}'+path,data=None if body is None else json.dumps(body).encode(),headers={'Authorization':'Bearer '+token})
                with opener.open(req,timeout=75) as response:return json.load(response)['data']
            status=request('/v1/status');revision=status['sceneRevision']
            first=request('/v1/chat',{'prompt':'请调用start_light_diagnosis检查网络并读取现有证据，不修改系统设置，报告稍后生成。','sceneRevision':revision,'diagnosisRequested':True,'page':'agent','taskIds':[]})
            assert first['source']=='deepseek' and first['taskIds'],'Provider did not complete a diagnostic tool round'
            task_id=first['taskIds'][0];deadline=time.monotonic()+65
            while time.monotonic()<deadline:
                task=request('/v1/tasks/'+task_id)
                if task['state'] not in {'running','queued','cancelling'}:break
                time.sleep(.2)
            assert task['state'] in {'succeeded','partial'},'Diagnostic did not produce evidence'
            report=request('/v1/reports/'+task_id)
            second=request('/v1/chat',{'prompt':'调用prepare_report为已授权task整理报告，区分实际观测和未知，禁止声称已修改或修复。','sceneRevision':revision,'diagnosisRequested':False,'page':'agent','taskIds':[task_id]})
            assert second['source']=='deepseek' and second['evidenceIds'],'Provider report did not cite host evidence'
            assert any(step['tool']=='prepare_report' and step['outcome']=='completed' for step in second.get('toolTrace',[])),'Provider did not prepare the scoped report'
            assert set(second['evidenceIds'])<={row['evidenceId'] for row in report['evidence']}
            print(json.dumps({'passed':True,'provider':'deepseek','taskState':task['state'],'evidenceCount':len(report['evidence']),'modelEvidenceReferences':len(second['evidenceIds']),'systemModifications':False}))
        finally:
            if process.stdin:process.stdin.close()
            try:process.wait(timeout=8)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            if process.stdout:process.stdout.close()

if __name__=='__main__':main()
