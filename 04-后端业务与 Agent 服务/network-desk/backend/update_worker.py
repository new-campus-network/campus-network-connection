"""Atomic app replacement with previous-version rollback on failed startup."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def alive(pid):
    if sys.platform=='win32':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.windll.kernel32
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x100000,False,pid)
        if not handle:return False
        try:return kernel.WaitForSingleObject(handle,0)==258
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False


def replace(source,target):
    deadline=time.monotonic()+20
    while True:
        try:os.replace(source,target);return
        except PermissionError:
            if time.monotonic()>deadline:raise
            time.sleep(.5)


def apply(state, wait=True, starter=None):
    target=Path(state['target']);candidate=Path(state['candidate']);identifier=state['id']
    health=Path(state['health']);health.unlink(missing_ok=True)
    if wait:
        deadline=time.monotonic()+90
        while alive(state['desktop_pid']) or alive(state['service_pid']):
            if time.monotonic()>deadline:raise TimeoutError('Existing app did not exit')
            time.sleep(.25)
    environment=os.environ.copy();environment['CNM_UPDATE_HEALTH']=str(health);environment['CNM_UPDATE_NONCE']=state['nonce']
    def start(path):
        if starter:return starter(path,environment)
        return subprocess.Popen([str(path)],env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    changed=[]
    process=None
    success=False
    if state['platform']=='macos':
        staged=target.with_name('.networkdesk-stage-'+identifier+'.app')
        backup=target.with_name('.networkdesk-backup-'+identifier+'.app')
        shutil.copytree(candidate,staged)
        pairs=[(target,staged,backup)]
        executable=lambda root:root/'Contents/MacOS/network-desk'
    else:
        backup=target/('.networkdesk-backup-'+identifier);backup.mkdir()
        staged=target/('.networkdesk-stage-'+identifier);staged.mkdir()
        names=['NetworkDesk.exe','network-sidecar.exe','networkdesk-version.json']
        for name in names:shutil.copy2(candidate/name,staged/name)
        pairs=[(target/name,staged/name,backup/name) for name in names]
        executable=lambda root:root/'NetworkDesk.exe'
    try:
        for destination,new,old in pairs:
            existed=destination.exists()
            if existed:replace(destination,old)
            changed.append((destination,old,existed))
            replace(new,destination)
        process=start(executable(target))
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            if health.is_file() and health.read_text()==state['nonce']:
                success=True;break
            if process.poll() is not None:break
            time.sleep(.25)
        if not success:raise RuntimeError('New app failed its WebView/service health check')
    finally:
        if not success:
            if process is not None and process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            for destination,old,existed in reversed(changed):
                if destination.is_dir():shutil.rmtree(destination)
                elif destination.exists():destination.unlink()
                if existed and old.exists():replace(old,destination)
            environment.pop('CNM_UPDATE_HEALTH',None);environment.pop('CNM_UPDATE_NONCE',None)
            start(executable(target))
        if staged.exists():shutil.rmtree(staged,ignore_errors=True)
        Path(state['health']).parent.joinpath('result.json').write_text(json.dumps({'installed':success,'version':state['version'],'previousBackup':str(backup)}))
    return success


def run(path):
    state=json.loads(Path(path).read_text())
    apply(state)

if __name__=='__main__':run(sys.argv[1])
