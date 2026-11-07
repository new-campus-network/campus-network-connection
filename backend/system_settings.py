"""User-scoped desktop startup, using the trusted host executable path."""

import os
from pathlib import Path
import plistlib
import subprocess
import sys

from contract.mock import ContractError


def set_autostart(enabled):
    executable = os.environ.get('CNM_DESKTOP_EXE')
    if not executable or not Path(executable).is_file():
        raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
    if sys.platform == 'darwin':
        path = Path.home() / 'Library/LaunchAgents/com.campusnettools.networkdesk.plist'
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            temporary.write_bytes(plistlib.dumps({'Label': 'com.campusnettools.networkdesk',
                                                  'ProgramArguments': [executable], 'RunAtLoad': True,
                                                  'ProcessType': 'Interactive'}))
            temporary.replace(path)
        else:
            path.unlink(missing_ok=True)
    elif sys.platform == 'win32':
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
            if enabled:
                winreg.SetValueEx(key, 'NetworkDesk', 0, winreg.REG_SZ, '"' + executable + '"')
            else:
                try:
                    winreg.DeleteValue(key, 'NetworkDesk')
                except FileNotFoundError:
                    pass
    else:
        raise ContractError(409, 'UNSUPPORTED_CAPABILITY')
