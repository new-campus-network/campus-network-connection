import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from backend.process import run_worker


class WorkerCancellationTests(unittest.TestCase):
    def test_cancel_terminates_real_worker(self):
        original = subprocess.Popen
        children = []
        def sleeping_child(command, **kwargs):
            if '-m' not in command or 'backend.worker' not in command:
                return original(command, **kwargs)
            child = original([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
            children.append(child)
            return child
        cancelled = threading.Event()
        timer = threading.Timer(.25, cancelled.set)
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()
        with patch('backend.process.subprocess.Popen', side_effect=sleeping_child):
            with self.assertRaises(InterruptedError):
                run_worker('speed', {}, cancelled.is_set, 10)
        self.assertLess(time.monotonic() - started, 2)
        self.assertIsNotNone(children[0].poll())
