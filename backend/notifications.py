"""Merge repeated connectivity notices; only native host drains this queue."""
import time
from collections import deque

class Notices:
    def __init__(self):
        self.items = deque(maxlen=8)
        self.last = {}
    def push(self, category, message):
        current = time.monotonic()
        if current - self.last.get(category, -300) < 120:
            return
        self.last[category] = current
        self.items.append({'title': '个人网络助手', 'body': message})
    def drain(self):
        items = list(self.items)
        self.items.clear()
        return items
