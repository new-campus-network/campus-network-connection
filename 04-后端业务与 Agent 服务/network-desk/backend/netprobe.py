"""Small HTTPS expected-body probes, bounded by payload and worker deadline."""
import concurrent.futures
import subprocess
from core import common, netinfo

TARGETS=[('https://www.apple.com/library/test/success.html',200,b'Success'),
         ('https://connectivitycheck.gstatic.com/generate_204',204,b'')]


def sample(url,status,body,family=None,physical=False):
    argv=['/usr/bin/curl' if common.IS_MACOS else 'curl.exe','--silent','--show-error','--max-time','4',
          '--max-filesize','4096','--max-redirs','0','--write-out','\n%{http_code}']
    if family:argv.append('--ipv'+str(family))
    if physical:
        interface=netinfo.get_physical_interface()
        if not interface:return False
        argv+=['--noproxy','*','--interface',interface]
    argv.append(url)
    try:
        result=subprocess.run(argv,capture_output=True,timeout=6,
            **({'creationflags':common._NO_WINDOW} if common.IS_WINDOWS else {}))
        payload,_,code=result.stdout.rpartition(b'\n')
        return result.returncode==0 and code==str(status).encode() and (not body or body in payload)
    except (OSError,subprocess.TimeoutExpired):return False


def online(physical=False):
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        return any(pool.map(lambda target:sample(*target,physical=physical),TARGETS))
