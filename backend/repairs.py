"""Fixed local repairs with network-bound preview, protected original and restore."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from core import common, netinfo
from contract.mock import ContractError

ACTIONS = {'dns_auto','dns_public','disable_system_proxy','reconnect_network','restore_network'}


def command(argv):
    result = subprocess.run(argv,capture_output=True,timeout=15,
        **({'creationflags':common._NO_WINDOW} if common.IS_WINDOWS else {}))
    if result.returncode:
        raise RuntimeError('System network command failed')
    return result.stdout.decode('utf-8',errors='replace').strip()


def ps(script):
    return command(['powershell.exe','-NoProfile','-NonInteractive','-Command',script])


def inspect():
    gateway = netinfo.get_gateway()
    if not gateway:
        raise ContractError(409,'PERMISSION_REQUIRED')
    if common.IS_MACOS:
        interface = netinfo.get_physical_interface()
        output=command(['/usr/sbin/networksetup','-listnetworkserviceorder'])
        mapping=re.findall(r'\(\d+\) ([^\n]+)\n\(Hardware Port: [^\n]*, Device: ([^)]+)\)', output)
        service=next((name for name,device in mapping if device==interface),None)
        if not service:
            raise ContractError(409,'UNSUPPORTED_CAPABILITY')
        dns=command(['/usr/sbin/networksetup','-getdnsservers',service]).splitlines()
        dns=[value for value in dns if re.fullmatch(r'[0-9a-fA-F:.]+',value)]
        proxies={}
        for kind in ['webproxy','securewebproxy','autoproxyurl','proxyautodiscovery']:
            values=command(['/usr/sbin/networksetup','-get'+kind,service])
            proxies[kind]=dict(line.split(': ',1) for line in values.splitlines() if ': ' in line)
        return {'platform':'macos','interface':interface,'gateway':gateway,'service':service,'dns':dns,'proxies':proxies}
    script="""$r=Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1;
    $a=Get-NetAdapter -InterfaceIndex $r.InterfaceIndex;
    $reg=Get-ItemProperty ('HKLM:\\SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters\\Interfaces\\{'+$a.InterfaceGuid.ToString()+'}');
    $p=Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings';
    @{interface=[int]$r.InterfaceIndex;gateway=$r.NextHop;dns=[string]$reg.NameServer;
    proxyEnabled=[int]$p.ProxyEnable;proxyServer=[string]$p.ProxyServer;autoConfig=[string]$p.AutoConfigURL} | ConvertTo-Json -Compress"""
    data=json.loads(ps(script));data['platform']='windows';return data


def binding(state):
    return tuple(state.get(key) for key in ('platform','interface','gateway','service'))


def apply(action, state, original=None):
    """Runs elevated; only allowlisted operations and a currently matching interface."""
    current=inspect()
    if binding(current)!=binding(state):
        raise ValueError('Network changed')
    if action not in ACTIONS:
        raise ValueError('Unknown network action')
    if common.IS_MACOS:
        service=current['service'];interface=current['interface']
        if action=='restore_network':
            for kind in current['proxies']:
                for field in ('Server','URL'):
                    if current['proxies'][kind].get(field) != original['proxies'][kind].get(field):
                        raise ValueError('Proxy destination changed; review before restore')
        if action in {'dns_auto','dns_public','restore_network'}:
            dns=[] if action=='dns_auto' else ['1.1.1.1','223.5.5.5']
            if action=='restore_network':dns=(original or {})['dns']
            if any(not re.fullmatch(r'[0-9a-fA-F:.]+',value) for value in dns):raise ValueError('Invalid DNS')
            command(['/usr/sbin/networksetup','-setdnsservers',service,*(dns or ['Empty'])])
        if action in {'disable_system_proxy','restore_network'}:
            for kind in ['webproxy','securewebproxy','autoproxyurl','proxyautodiscovery']:
                values = (original or {}).get('proxies',{}).get(kind,{})
                enabled = values.get('Enabled')=='Yes' or values.get('Auto Proxy Discovery')=='On' if action=='restore_network' else False
                # Restore only enable flags. Server/URL values were never edited by disable.
                if action=='restore_network' and current['proxies'][kind].get('Server') != original['proxies'][kind].get('Server'):
                    raise ValueError('Proxy server changed; restore requires manual review')
                names={'webproxy':'-setwebproxystate','securewebproxy':'-setsecurewebproxystate','autoproxyurl':'-setautoproxystate','proxyautodiscovery':'-setproxyautodiscovery'}
                command(['/usr/sbin/networksetup',names[kind],service,'on' if enabled else 'off'])
        if action=='reconnect_network':
            command(['/usr/sbin/networksetup','-setairportpower',interface,'off'])
            try:command(['/usr/sbin/networksetup','-setairportpower',interface,'on'])
            except Exception:
                command(['/usr/sbin/networksetup','-setairportpower',interface,'on']);raise
    else:
        index=int(current['interface'])
        if action in {'dns_auto','dns_public','restore_network'}:
            dns='' if action=='dns_auto' else '1.1.1.1,223.5.5.5'
            if action=='restore_network':dns=(original or {})['dns']
            values=[value for value in re.split(r'[,;\s]+',dns) if value]
            if any(not re.fullmatch(r'[0-9a-fA-F:.]+',value) for value in values):raise ValueError('Invalid DNS')
            argument=('-ServerAddresses @('+','.join("'"+value+"'" for value in values)+')') if values else '-ResetServerAddresses'
            ps('Set-DnsClientServerAddress -InterfaceIndex '+str(index)+' '+argument+' -ErrorAction Stop')
        if action=='reconnect_network':
            # Renew DHCP without disabling the adapter, preserving a recovery path.
            ps('Get-NetAdapter -InterfaceIndex '+str(index)+' | Restart-NetAdapter -Confirm:$false -ErrorAction Stop')
        # WinINet HKCU proxy must be changed in the original user process, not an admin account.


def run(service, action, expected, cancelled=lambda:False):
    current=inspect()
    if binding(current)!=binding(expected):raise ContractError(409,'PERMISSION_REQUIRED')
    original=None
    if action=='restore_network':
        original=json.loads(service.secrets.get('repair-backup') or '{}')
        if not original or binding(original)!=binding(current):raise ContractError(409,'PERMISSION_REQUIRED')
    else:
        # Preserve the pre-first-change state until user explicitly restores it.
        if not service.secrets.get('repair-backup'):
            service.secrets.set('repair-backup',json.dumps(current))
    if cancelled():raise InterruptedError
    if common.IS_WINDOWS and action in {'disable_system_proxy','restore_network'}:
        import winreg
        data=original if action=='restore_network' else current
        if action=='restore_network' and (data['proxyServer']!=current['proxyServer'] or current['autoConfig'] not in {'',data['autoConfig']}):
            raise ContractError(409,'ACTION_CONFLICT')
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Internet Settings',0,winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key,'ProxyEnable',0,winreg.REG_DWORD,data['proxyEnabled'] if original else 0)
            if not original and current['autoConfig']:winreg.DeleteValue(key,'AutoConfigURL')
            elif original:winreg.SetValueEx(key,'AutoConfigURL',0,winreg.REG_SZ,original['autoConfig'])
        import ctypes
        ctypes.windll.Wininet.InternetSetOptionW(0,39,0,0);ctypes.windll.Wininet.InternetSetOptionW(0,37,0,0)
        if action=='disable_system_proxy':return {'changed':True,'retestRequired':True}
    with tempfile.TemporaryDirectory(prefix='networkdesk-repair-') as directory:
        request=Path(directory)/'request.json'
        request.write_text(json.dumps({'action':action,'state':current,'original':original}));request.chmod(0o600)
        argv=[sys.executable,'--repair-helper',str(request)] if getattr(sys,'frozen',False) else [sys.executable,'-m','backend.repair_helper',str(request)]
        if common.IS_MACOS:
            shell='cd '+shlex.quote(str(Path(__file__).resolve().parents[1]))+' && '+shlex.join(argv) if not getattr(sys,'frozen',False) else shlex.join(argv)
            process=subprocess.Popen(['/usr/bin/osascript','-e','do shell script '+json.dumps(shell, ensure_ascii=False)+' with administrator privileges'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        else:
            quote=lambda value:"'"+value.replace("'","''")+"'"
            script='$p=Start-Process -FilePath '+quote(argv[0])+' -ArgumentList '+quote(subprocess.list2cmdline(argv[1:]))+' -Verb RunAs -Wait -PassThru;exit $p.ExitCode'
            process=subprocess.Popen(['powershell.exe','-NoProfile','-Command',script],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=common._NO_WINDOW)
        try:
            process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.terminate();process.wait(timeout=5);raise RuntimeError('Administrator approval timed out')
        if process.returncode:raise RuntimeError('System permission or repair failed')
    if action=='restore_network':service.secrets.delete('repair-backup')
    return {'changed':True,'retestRequired':True,'cancelRequested':cancelled()}
