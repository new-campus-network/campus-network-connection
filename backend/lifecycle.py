"""Maintain user guard intent and record intervals with no observation."""

import threading
import time
from backend.process import run_worker


class Monitor:
    def __init__(self, service):
        self.service = service
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def run(self):
        state = None
        backup_at = time.monotonic()+600
        next_probe = time.monotonic() + 60
        previous = time.monotonic()
        previous_wall = time.time()
        while not self.stop.wait(10):
            current = time.monotonic()
            gap = max(current - previous, time.time() - previous_wall)
            if gap > 25:
                self.service.store.event(self.service.scene, 'monitoring_gap',
                                         {'seconds': round(gap)})
            if current >= backup_at:
                self.service.store.backup_now()
                backup_at=current+600
            previous = current
            previous_wall = time.time()
            with self.service.condition:
                self.service.resume_guard()
                revision, scene = self.service.revision, self.service.scene
                idle = self.service.active is None
            if current >= next_probe and idle and scene != 'unselected':
                next_probe = current + 60
                try:
                    online = run_worker('internet', {}, self.stop.is_set, 15)
                except (OSError, RuntimeError, TimeoutError, InterruptedError):
                    continue
                with self.service.condition:
                    if revision != self.service.revision:
                        state = None
                        continue
                    if state is not None and online != state:
                        category = 'network_recovered' if online else 'network_lost'
                        self.service.store.event(scene, category, {'online': online})
                        self.service.notices.push(category, '网络访问已恢复。' if online else '外网探测失败，可打开应用检查。')
                    state = online

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
