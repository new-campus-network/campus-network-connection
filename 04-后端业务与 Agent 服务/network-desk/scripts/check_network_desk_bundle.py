"""Extract the distributable and exercise real WebView IPC and shutdown."""

import os
import re
import socket
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from pathlib import Path


def main(archive,cloud=False,ui_v3=False,ui_v4=False):
    with tempfile.TemporaryDirectory(prefix="network-desk-smoke-") as folder:
        if sys.platform == "win32":
            with ZipFile(archive) as bundle:
                bundle.extractall(folder)
            executable = Path(folder) / "NetworkDesk.exe"
        else:
            subprocess.run(["ditto", "-x", "-k", archive, folder], check=True)
            (app,) = Path(folder).glob("*.app")
            subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
            executable = app / "Contents/MacOS/network-desk"
        env = os.environ.copy()
        for name in ("CNM_PYTHON", "PYTHONHOME", "PYTHONPATH", "DEEPSEEK_API_KEY",
                     "CNM_ALLOW_LEGACY_CAMPUS_HTTP"):
            env.pop(name, None)
        report = Path(folder) / "bundle-smoke.txt"
        env["CNM_BUNDLE_SMOKE"] = str(report)
        env["CNM_TEST_DATA_DIR"] = str(Path(folder) / "user-data")
        env.pop("CNM_SMOKE_REQUIRE_CLOUD",None)
        env.pop("CNM_V3_QA_REPORT",None)
        env.pop("CNM_V4_QA_REPORT",None)
        if ui_v3:
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from backend.storage import Store
            store=Store(Path(env["CNM_TEST_DATA_DIR"])/'networkdesk.sqlite3')
            store.set_many({'scene':'home','legacy_migrated':True,'cloud_consent':False,'model_key_configured':False,'notifications':False})
            store.close()
            qa=Path(__file__).resolve().parents[1]/'build/bug-ui-1.5.0/regressions.json'
            qa.parent.mkdir(parents=True,exist_ok=True)
            env['CNM_V3_QA_REPORT']=str(qa)

        if cloud:
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from backend.storage import Store,Secrets
            store=Store(Path(env["CNM_TEST_DATA_DIR"])/'networkdesk.sqlite3')
            try:
                if not Secrets(store).get('model'):raise RuntimeError('Test model credential is not configured')
                store.set_many({'model_key_configured':True,'cloud_consent':True,'model':'deepseek-flash','legacy_migrated':True})
            finally:store.close()
            env["CNM_SMOKE_REQUIRE_CLOUD"]='1'
        if ui_v4:
            if not cloud: raise RuntimeError('--ui-v4 requires --cloud for a real provider test')
            store=Store(Path(env["CNM_TEST_DATA_DIR"])/'networkdesk.sqlite3')
            store.set_many({'scene':'home','cloud_consent':False,'notifications':False})
            store.close()
            qa=Path(__file__).resolve().parents[1]/'build/bug-ui-1.5.1/cloud-regressions.json'
            qa.parent.mkdir(parents=True,exist_ok=True)
            env['CNM_V4_QA_REPORT']=str(qa)
        subprocess.run([executable], cwd=folder, env=env, timeout=90, check=True)
        result = report.read_text(encoding="utf-8") if report.exists() else ""
        match = re.fullmatch(r"BUNDLE_SMOKE passed=true port=(\d+)", result)
        if not match:
            raise RuntimeError("Packaged WebView did not complete the status IPC")
        if sys.platform == "win32":
            # Windows firewall can silently drop connects to a closed loopback
            # port. Query the owning OS table instead of treating a timeout as
            # either success or proof of a leaked listener.
            command = ("$ErrorActionPreference='Stop'; "
                       f"$listeners=@(Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq {int(match[1])}); "
                       "if ($listeners.Count -ne 0) { throw 'Sidecar still listens after desktop exit' }")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                           check=True, timeout=20, capture_output=True)
        else:
            try:
                with socket.create_connection(("127.0.0.1", int(match[1])), timeout=2):
                    raise RuntimeError("Sidecar still listens after desktop exit")
            except ConnectionRefusedError:
                pass
    print("Extracted app signature, WebView IPC, and sidecar shutdown passed.")


if __name__ == "__main__":
    main(sys.argv[1],cloud="--cloud" in sys.argv[2:],ui_v3="--ui-v3" in sys.argv[2:],ui_v4="--ui-v4" in sys.argv[2:])
