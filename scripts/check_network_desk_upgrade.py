"""Stage and replace actual macOS app bundles in a temporary installation.

The old app has already exited: this exercises staging, replacement, new
WebView health, previous-bundle preservation and SQLite history compatibility.
"""
import argparse,json,os,plistlib,subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.storage import Store
from backend.service import NetworkService
from backend.updates import stage,digest
from backend.update_worker import apply


def main():
    parser=argparse.ArgumentParser();parser.add_argument('old_archive');parser.add_argument('new_archive');args=parser.parse_args()
    if sys.platform!='darwin':raise SystemExit('macOS bundle check only')
    with tempfile.TemporaryDirectory(prefix='networkdesk-real-upgrade-') as folder:
        root=Path(folder);installed=root/'installed';installed.mkdir()
        subprocess.run(['ditto','-x','-k',str(Path(args.old_archive).resolve()),str(installed)],check=True)
        target=next(installed.glob('*.app'));executable=target/'Contents/MacOS/network-desk'
        old_version=plistlib.loads((target/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']
        data_dir=root/'data';processes=[]
        environment={'CNM_TEST_DATA_DIR':str(data_dir),'CNM_DESKTOP_EXE':str(executable),'CNM_DESKTOP_VERSION':old_version,'CNM_DESKTOP_PID':str(os.getpid())}
        with patch.dict(os.environ,environment):
            store=Store(data_dir/'networkdesk.sqlite3');service=NetworkService(store=store)
            try:
                store.set_many({'scene':'home','history_enabled':True,'legacy_migrated':True});service.scene='home'
                with service.condition:
                    task=service.create_task('diagnose');service.transition(task,'succeeded')
                saved_id=task['taskId']
                result=stage(service,{'path':str(Path(args.new_archive).resolve()),'sha256':digest(args.new_archive)})
                manifest=Path(store.get('staged_update'));state=json.loads(manifest.read_text())
            finally:store.close()
            def start(path,env):
                process=subprocess.Popen([str(path)],env=dict(env,CNM_TEST_DATA_DIR=str(data_dir)),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                processes.append(process);return process
            try:
                assert apply(state,wait=False,starter=start)
                assert plistlib.loads((target/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']==result['version']
                backup=target.with_name('.networkdesk-backup-'+state['id']+'.app')
                assert plistlib.loads((backup/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']==old_version
                print(f"REAL_UPGRADE_STAGE_SIGNATURE_SWAP_HEALTH_BACKUP_PASS {old_version} -> {result['version']}")
            finally:
                for process in processes:
                    if process.poll() is None:process.terminate()
                    try:process.wait(timeout=8)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            after=Store(data_dir/'networkdesk.sqlite3')
            try:
                assert any(task['taskId']==saved_id for task in after.history('home'))
                print('UPGRADE_EXISTING_HISTORY_PRESERVED_PASS')
            finally:after.close()

if __name__=='__main__':main()
