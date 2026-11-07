"""Cancelable, deadline-bounded worker trees for blocking system/network calls."""

import json
import os
import signal
import subprocess
import sys
import time

from core import common


def terminate(process):
    if process.poll() is not None:
        return
    if common.IS_WINDOWS:
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                       capture_output=True, timeout=5, creationflags=common._NO_WINDOW)
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        if not common.IS_WINDOWS:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.kill()
        process.wait(timeout=2)


def run_worker(mode, params, cancelled, timeout):
    command = [sys.executable, '--worker', mode] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'backend.worker', mode]
    kwargs = {'creationflags': common._NO_WINDOW} if common.IS_WINDOWS else {'start_new_session': True}
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               **kwargs)
    payload = json.dumps(params).encode()
    deadline = time.monotonic() + timeout
    try:
        while True:
            if cancelled():
                raise InterruptedError('Task cancelled')
            if time.monotonic() >= deadline:
                raise TimeoutError('Task deadline exceeded')
            try:
                output, _ = process.communicate(input=payload, timeout=0.1)
                if process.returncode != 0:
                    raise RuntimeError('Probe worker failed')
                return json.loads(output)
            except subprocess.TimeoutExpired:
                payload = None
    finally:
        terminate(process)
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe:
                pipe.close()
