"""Verified local candidate staging for private GitHub browser downloads."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
from zipfile import ZipFile, BadZipFile

from backend.storage import user_directory
from contract.mock import ContractError
from core import common


def digest(path):
    result=hashlib.sha256()
    with open(path,'rb') as stream:
        while data:=stream.read(1024*1024):result.update(data)
    return result.hexdigest()


def archive_members(path):
    with ZipFile(path,metadata_encoding="utf-8") as archive:
        rows=archive.infolist()
        if len(rows)>10000 or sum(row.file_size for row in rows)>1_000_000_000:
            raise ValueError('Update archive exceeds limits')
        for row in rows:
            name=row.filename.replace('\\','/')
            parts=PurePosixPath(name).parts
            if not parts or name.startswith('/') or '..' in parts or any(':' in part for part in parts) or '\0' in name:
                raise ValueError('Unsafe archive path')
            if stat.S_ISLNK(row.external_attr>>16):raise ValueError('Archive symlinks are not supported')
        return rows


def _stage_impl(service, body):
    source=Path(body['path'])
    expected=body['sha256'].lower().strip()
    if not re.fullmatch('[0-9a-f]{64}',expected) or source.stat().st_size>500_000_000 or digest(source)!=expected:
        raise ValueError('Update checksum mismatch')
    desktop=Path(os.environ.get('CNM_DESKTOP_EXE','')).resolve()
    if not desktop.is_file():raise ContractError(409,'UNSUPPORTED_CAPABILITY')
    rows=archive_members(source)
    identifier=secrets.token_hex(8)
    folder=user_directory()/'updates'/identifier
    folder.mkdir(parents=True,mode=0o700)
    try:
        if common.IS_MACOS:
            target=desktop.parents[2]
            if target.suffix!='.app':raise ContractError(409,'UNSUPPORTED_CAPABILITY')
            roots={PurePosixPath(row.filename).parts[0] for row in rows if not row.filename.startswith('__MACOSX/')}
            if len(roots)!=1 or not next(iter(roots)).endswith('.app'):raise ValueError('Unexpected app archive')
            subprocess.run(['/usr/bin/ditto','-x','-k',str(source),str(folder)],check=True,timeout=30,capture_output=True)
            candidate=folder/next(iter(roots))
            subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(candidate)],check=True,timeout=20,capture_output=True)
            info=plistlib.loads(candidate.joinpath('Contents/Info.plist').read_bytes())
            if info.get('CFBundleIdentifier')!='com.campusnettools.networkdesk':raise ValueError('Unexpected app identity')
            version=info['CFBundleShortVersionString']
        else:
            if desktop.name.lower()!='networkdesk.exe':raise ContractError(409,'UNSUPPORTED_CAPABILITY')
            target=desktop.parent
            with ZipFile(source) as archive:archive.extractall(folder)
            candidate=folder
            if not all(folder.joinpath(name).is_file() for name in ['NetworkDesk.exe','network-sidecar.exe','networkdesk-version.json']):
                raise ValueError('Update lacks required files')
            metadata=json.loads(folder.joinpath('networkdesk-version.json').read_text(encoding='utf-8-sig'))
            if metadata.get('product')!='NetworkDesk':raise ValueError('Unexpected app identity')
            version=metadata['version']
        if not re.fullmatch(r'\d+\.\d+\.\d+',version):raise ValueError('Invalid version')
        current=os.environ.get('CNM_DESKTOP_VERSION','1.0.0')
        if tuple(map(int,version.split('.'))) <= tuple(map(int,current.split('.'))):
            raise ValueError('Only newer versions may be installed')
        state={'id':identifier,'version':version,'current':current,'candidate':str(candidate),'target':str(target),
               'archive_sha256':expected,'platform':'macos' if common.IS_MACOS else 'windows',
               'desktop_pid':int(os.environ['CNM_DESKTOP_PID']), 'service_pid':os.getpid(),
               'desktop':str(desktop),'health':str(folder/'health'),'nonce':secrets.token_hex(24)}
        manifest=folder/'update.json';manifest.write_text(json.dumps(state));manifest.chmod(0o600)
        service.store.set_many({'staged_update':str(manifest)})
        return {'id':identifier,'version':version,'current':current,'verified':True,
                'message':'完整性与应用身份已检查。确认安装后应用退出；启动失败将恢复旧版，用户数据保留。'}
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise


def stage(service,body):
    try:return _stage_impl(service,body)
    except (ValueError,OSError,BadZipFile,subprocess.CalledProcessError,subprocess.TimeoutExpired):
        raise ContractError(400,'INVALID_INPUT',reason='更新包的完整性、格式、签名或版本校验未通过。') from None


def launch(service):
    manifest=Path(service.store.get('staged_update',''))
    if not manifest.is_file():raise ContractError(404,'NOT_FOUND')
    state=json.loads(manifest.read_text())
    if not Path(state['candidate']).exists():raise ContractError(404,'NOT_FOUND')
    # Copy the frozen helper out of the install directory, avoiding Windows locks.
    if getattr(sys,'frozen',False):
        helper=manifest.parent/('update-helper.exe' if common.IS_WINDOWS else 'update-helper')
        shutil.copy2(sys.executable,helper);helper.chmod(0o700)
        argv=[str(helper),'--apply-update',str(manifest)]
    else:argv=[sys.executable,'-m','backend.update_worker',str(manifest)]
    kwargs={'creationflags':common._NO_WINDOW|0x00000008} if common.IS_WINDOWS else {'start_new_session':True}
    subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kwargs)
    return {'started':True}
