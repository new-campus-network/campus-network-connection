"""Exercise the G0 sidecar lifecycle before desktop bundling."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import subprocess
import sys
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def check_sidecar(command):
    token = secrets.token_urlsafe(32)
    with subprocess.Popen(
        command,
        env={**os.environ, "CNM_SESSION_TOKEN": token},
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as child:
        try:
            ready = Queue()
            Thread(target=lambda: ready.put(child.stdout.readline()), daemon=True).start()
            try:
                line = ready.get(timeout=10)
            except Empty as exc:
                raise RuntimeError("Sidecar did not report readiness") from exc
            try:
                message = json.loads(line)
                port = message["port"]
                if set(message) != {"port"} or type(port) is not int or not 0 < port < 65536:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise RuntimeError("Invalid sidecar readiness message") from None
            url = f"http://127.0.0.1:{port}/v1/status"
            try:
                with urlopen(url, timeout=3):
                    raise RuntimeError("Unauthenticated request was accepted")
            except HTTPError as exc:
                if exc.code != 401:
                    raise
            request = Request(url, headers={"Authorization": f"Bearer {token}"})
            with urlopen(request, timeout=3) as response:
                status = json.load(response)
            if not status["requestId"] or status["data"]["scene"] != "home":
                raise RuntimeError("Unexpected status response")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                    raise RuntimeError("Sidecar required forced termination")

    try:
        with urlopen(url, timeout=3):
            raise RuntimeError("Sidecar port still serves requests after shutdown")
    except URLError as exc:
        if not isinstance(exc.reason, ConnectionRefusedError):
            raise


if __name__ == "__main__":
    mock = Path(__file__).resolve().parents[1] / "contract" / "mock.py"
    command = sys.argv[1:] or [sys.executable, str(mock), "--fixture", "dns_failure"]
    check_sidecar(command)
    check_sidecar(command)
    print("Sidecar authentication, shutdown, and restart passed.")
