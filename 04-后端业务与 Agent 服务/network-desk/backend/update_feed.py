"""Public, platform-specific update feed. No GitHub user credential is required."""
import json
import os
import platform
import re
import ssl
import threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler
import certifi
from backend.storage import user_directory
from backend.updates import digest, stage
from contract.mock import ContractError

ORIGIN='https://campusnet-manager.nanyu20050927.chatgpt.site'
FEED=ORIGIN+'/updates/networkdesk.json'
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+\.\d+\.\d+',value):raise ValueError('Invalid version')
    return tuple(map(int,value.split('.')))

def target():
    system={'Darwin':'macos','Windows':'windows'}.get(platform.system(),'unsupported')
    arch={'arm64':'arm64','aarch64':'arm64','x86_64':'x64','AMD64':'x64'}.get(platform.machine(),platform.machine())
    return system+'-'+arch

def open_url(url):
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc!=urlsplit(ORIGIN).netloc or parsed.username or parsed.password:raise ValueError('Unexpected update origin')
    return build_opener(NoRedirect(),HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))).open(Request(url,headers={'Cache-Control':'no-cache','User-Agent':'NetworkDesk-Updater'}),timeout=15)

def select(feed,current,platform_id):
    version(current)
    if feed.get('format')!='networkdesk-updates-v1':raise ValueError('Unknown feed format')
    row=feed.get('platforms',{}).get(platform_id)
    if row is None:return {'state':'unavailable','current':current,'message':'暂未提供此平台的更新包。'}
    latest=row['version'];newer=version(latest)>version(current)
    if not re.fullmatch(r'[0-9a-f]{64}',row.get('sha256','')):raise ValueError('Missing checksum')
    size=row.get('bytes')
    if type(size) is not int or not 0<size<=500_000_000:raise ValueError('Invalid size')
    url=row['url'];parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc!=urlsplit(ORIGIN).netloc or not parsed.path.endswith('.zip') or parsed.username or parsed.password:raise ValueError('Unexpected artifact URL')
    return {'state':'available' if newer else 'current','current':current,'latest':latest,
            'artifact':dict(row),'message':'发现新版本，可直接下载。' if newer else '已经是最新版本，无需下载。'}

class UpdateFeed:
    def __init__(self,service):
        self.service=service;self.lock=threading.Lock();self.value={'state':'idle','message':'点击检查更新。'}
    def snapshot(self):
        with self.lock:return {k:v for k,v in self.value.items() if k!='artifact'}
    def check(self):
        with self.lock:
            if self.value['state'] in {'checking','downloading'}:raise ContractError(409,'ACTION_CONFLICT')
            self.value={'state':'checking','message':'正在检查更新…'}
        try:
            with open_url(FEED) as response:
                raw=response.read(131073)
            if len(raw)>131072:raise ValueError('Feed too large')
            result=select(json.loads(raw),os.environ.get('CNM_DESKTOP_VERSION','0.0.0'),target())
        except Exception:
            result={'state':'failed','message':'无法检查更新，请检查网络后重试。'}
        with self.lock:self.value=result
        return self.snapshot()
    def download(self):
        with self.lock:
            if self.value['state']!='available':raise ContractError(409,'ACTION_CONFLICT')
            row=dict(self.value['artifact']);self.value.update(state='downloading',received=0,total=row['bytes'],message='正在下载更新…')
        def work():
            folder=user_directory()/'downloads'
            path=folder/('NetworkDesk-'+target()+'-v'+row['version']+'.zip');partial=path.with_suffix('.part')
            try:
                folder.mkdir(parents=True,exist_ok=True)
                count=0
                with open_url(row['url']) as response,partial.open('wb') as out:
                    while chunk:=response.read(262144):
                        count+=len(chunk)
                        if count>row['bytes']:raise ValueError('Oversized update')
                        out.write(chunk)
                        with self.lock:self.value['received']=count
                if count!=row['bytes'] or digest(partial)!=row['sha256']:raise ValueError('Update checksum mismatch')
                partial.replace(path)
                staged=stage(self.service,{'path':str(path),'sha256':row['sha256']})
                with self.lock:self.value.update(state='downloaded',message='下载及校验完成，可安装更新。',version=staged['version'])
            except Exception:
                partial.unlink(missing_ok=True)
                with self.lock:self.value.update(state='failed',message='下载或校验失败，请重新检查更新后重试。')
        threading.Thread(target=work,daemon=True).start()
        return self.snapshot()
