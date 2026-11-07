"""Privileged fixed-operation entry. Never accepts commands or shell fragments."""
import json
import os
import sys
from pathlib import Path


def run(path):
    elevated = bool(__import__('ctypes').windll.shell32.IsUserAnAdmin()) if sys.platform=='win32' else os.geteuid()==0
    if not elevated:raise PermissionError('Administrator permission required')
    data=Path(path).read_bytes()
    if len(data)>65536:raise ValueError('Request exceeds limit')
    body=json.loads(data)
    if set(body)!={'action','state','original'}:raise ValueError('Invalid repair request')
    from backend.repairs import apply
    apply(body['action'],body['state'],body['original'])

if __name__=='__main__':run(sys.argv[1])
