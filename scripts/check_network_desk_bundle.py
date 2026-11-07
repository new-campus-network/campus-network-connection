"""Extract the distributable and exercise real WebView IPC and shutdown."""

import os
import re
import socket
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from pathlib import Path


def main(archive):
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
        subprocess.run([executable], cwd=folder, env=env, timeout=90, check=True)
        result = report.read_text(encoding="utf-8") if report.exists() else ""
        match = re.fullmatch(r"BUNDLE_SMOKE passed=true port=(\d+)", result)
        if not match:
            raise RuntimeError("Packaged WebView did not complete the status IPC")
        try:
            with socket.create_connection(("127.0.0.1", int(match[1])), timeout=2):
                raise RuntimeError("Sidecar still listens after desktop exit")
        except ConnectionRefusedError:
            pass
    print("Extracted app signature, WebView IPC, and sidecar shutdown passed.")


if __name__ == "__main__":
    main(sys.argv[1])
