"""Extract the distributable and exercise real WebView IPC and shutdown."""

import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path


def main(archive):
    with tempfile.TemporaryDirectory(prefix="network-desk-smoke-") as folder:
        subprocess.run(["ditto", "-x", "-k", archive, folder], check=True)
        (app,) = Path(folder).glob("*.app")
        subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
        env = os.environ.copy()
        for name in ("CNM_PYTHON", "PYTHONHOME", "PYTHONPATH", "DEEPSEEK_API_KEY",
                     "CNM_ALLOW_LEGACY_CAMPUS_HTTP"):
            env.pop(name, None)
        env["CNM_BUNDLE_SMOKE"] = "1"
        result = subprocess.run(
            [app / "Contents/MacOS/network-desk"], cwd=folder, env=env,
            stdout=subprocess.PIPE, text=True, timeout=45, check=True,
        )
        match = re.search(r"^BUNDLE_SMOKE passed=true port=(\d+)$", result.stdout, re.M)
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
