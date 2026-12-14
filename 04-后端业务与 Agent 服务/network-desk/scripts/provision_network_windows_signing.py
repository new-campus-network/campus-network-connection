"""Provision one free project signing identity without printing private material.

Stores the encrypted PFX outside Git; its password goes to the OS secret store.
The optional --github flag installs only the two required repository secrets.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.storage import Store,Secrets,user_directory


def run(argv, **kwargs):
    result = subprocess.run(argv,capture_output=True,**kwargs)
    if result.returncode:
        raise RuntimeError(argv[1] + ': ' + result.stderr.decode(errors='replace')[:600])
    return result


def main():
    directory=user_directory()/'signing';directory.mkdir(parents=True,mode=0o700,exist_ok=True)
    pfx=directory/'networkdesk-windows.p12';certificate=directory/'networkdesk-windows.crt'
    store=Store();vault=Secrets(store)
    password=vault.get('windows-signing')
    if pfx.exists() and pfx.stat().st_size == 0 and not password:
        pfx.unlink()  # a failed export created no private material
    if pfx.exists() != bool(password):
        raise RuntimeError('Existing signing state is incomplete; preserve it and recover before proceeding')
    if not pfx.exists():
        password=secrets.token_urlsafe(36)
        with tempfile.TemporaryDirectory(prefix='networkdesk-signing-') as temporary:
            base=Path(temporary);key=base/'private.pem';passfile=base/'pass'
            passfile.write_text(password+'\n'+password+'\n');passfile.chmod(0o600)
            extensions=base/'extensions';extensions.write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=codeSigning\n')
            run(['openssl','genrsa','-aes256','-passout','file:'+str(passfile),'-out',str(key),'3072'])
            request=base/'request.csr'
            run(['openssl','req','-new','-key',str(key),'-passin','file:'+str(passfile),'-subj','/CN=Network Desk Project Signing/','-out',str(request)])
            run(['openssl','x509','-req','-in',str(request),'-signkey',str(key),'-passin','file:'+str(passfile),'-days','7300','-sha256','-extfile',str(extensions),'-out',str(certificate)])
            run(['openssl','pkcs12','-export','-out',str(pfx),'-inkey',str(key),'-passin','file:'+str(passfile),'-in',str(certificate),'-name','networkdesk','-passout','file:'+str(passfile)])
        pfx.chmod(0o600)
        vault.set('windows-signing',password)
    der=run(['openssl','x509','-in',str(certificate),'-outform','DER']).stdout
    fingerprint=hashlib.sha256(der).hexdigest()
    public=ROOT/'frontend/src-tauri/signing';public.mkdir(exist_ok=True)
    public.joinpath('windows-cert.sha256').write_text(fingerprint+'\n')
    if '--github' in sys.argv:
        for name,value in [('NETWORK_DESK_WINDOWS_PFX',base64.b64encode(pfx.read_bytes()).decode()),('NETWORK_DESK_WINDOWS_PFX_PASSWORD',password)]:
            run(['gh','secret','set',name,'--repo','new-campus-network/campus-network-connection'],input=value.encode())
    print(json.dumps({'certificate_sha256':fingerprint,'encrypted_backup':str(pfx),'github_configured':'--github' in sys.argv}))

if __name__=='__main__':main()
