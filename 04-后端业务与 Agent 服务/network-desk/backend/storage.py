"""Transactional user state. Secrets are stored separately by the OS."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
from datetime import datetime, timezone, timedelta


def user_directory():
    isolated = os.environ.get('CNM_TEST_DATA_DIR')
    if isolated and Path(isolated).is_absolute():
        return Path(isolated)
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/NetworkDesk'
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'NetworkDesk'


class Store:
    def __init__(self, path=None):
        self.lock = threading.RLock()
        self.path = Path(path) if path else None
        self.recovery_notice = None
        self.backup_error = False
        if path:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
        if path:
            from backend.data_recovery import open_database
            self.db, self.recovery_notice = open_database(path)
        else:
            self.db = sqlite3.connect(':memory:', check_same_thread=False)
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version > 1:
            self.db.close()
            raise RuntimeError('This data was written by a newer app; downgrade refused')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        with self.db:
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, scene TEXT NOT NULL,
                    created TEXT NOT NULL, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, scene TEXT NOT NULL,
                    created TEXT NOT NULL, category TEXT NOT NULL, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS secrets (id TEXT PRIMARY KEY, protected TEXT NOT NULL);
                PRAGMA user_version=1;
            ''')
        if path:
            os.chmod(path, 0o600)
        if self.recovery_notice:
            self.set_many({'data_recovery_notice': self.recovery_notice, 'guard_wanted': False, 'cloud_consent': False})
        # A killed process cannot leave a task claiming it is still running.
        with self.lock, self.db:
            for task_id, value in self.db.execute('SELECT id,value FROM tasks').fetchall():
                task = json.loads(value)
                if task.get('state') in {'running', 'queued', 'cancelling'}:
                    task['state'] = 'cancelled'
                    task['nextSteps'] = ['上次运行已中断，请重新检查当前网络。']
                    self.db.execute('UPDATE tasks SET value=? WHERE id=?', (json.dumps(task, ensure_ascii=False), task_id))

    def backup_now(self):
        if self.path is None:return
        temporary=Path(str(self.path)+'.backup.tmp')
        destination=Path(str(self.path)+'.backup')
        try:
            with self.lock:
                if self.db.in_transaction:return
                descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600);os.close(descriptor)
                backup=sqlite3.connect(temporary)
                try:self.db.backup(backup)
                finally:backup.close()
                os.replace(temporary,destination)
                os.chmod(destination,0o600)
                self.backup_error=False
        except (OSError,sqlite3.Error):self.backup_error=True

    def get(self, key, default=None):
        with self.lock:
            row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_many(self, values):
        with self.lock, self.db:
            self.db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',
                                [(k, json.dumps(v, ensure_ascii=False)) for k, v in values.items()])
        self.backup_now()

    def profiles(self):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute('SELECT value FROM profiles ORDER BY rowid')]

    def save_profile(self, profile):
        with self.lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?)',
                            (profile['id'], json.dumps(profile, ensure_ascii=False)))
        self.backup_now()

    def import_profiles(self, profiles):
        with self.lock, self.db:
            self.db.executemany('INSERT INTO profiles VALUES (?,?)',
                                [(p['id'], json.dumps(p, ensure_ascii=False)) for p in profiles])
        self.backup_now()

    def delete_profile(self, profile_id):
        with self.lock, self.db:
            self.db.execute('DELETE FROM profiles WHERE id=?', (profile_id,))
        self.backup_now()

    def task(self, task, scene):
        if not self.get('history_enabled', False):
            return
        with self.lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO tasks VALUES (?,?,?,?)',
                            (task['taskId'], scene, task.get('createdAt', timestamp()),
                             json.dumps(task, ensure_ascii=False)))

    def history(self, scene=None, limit=100):
        self.prune()
        with self.lock:
            query, args = ('SELECT value FROM tasks', [])
            if scene:
                query += ' WHERE scene=?'
                args.append(scene)
            query += ' ORDER BY created DESC, rowid DESC LIMIT ?'
            args.append(limit)
            return [json.loads(row[0]) for row in self.db.execute(query, args)]

    def event(self, scene, category, value):
        if not self.get('history_enabled', False):
            return
        with self.lock, self.db:
            self.db.execute('INSERT INTO events(scene,created,category,value) VALUES (?,?,?,?)',
                            (scene, timestamp(), category, json.dumps(value, ensure_ascii=False)))

    def timeline(self, scene=None):
        self.prune()
        with self.lock:
            query = 'SELECT created,scene,category,value FROM events'
            args = []
            if scene:
                query += ' WHERE scene=?'
                args.append(scene)
            query += ' ORDER BY id DESC LIMIT 500'
            return [dict(createdAt=r[0], scene=r[1], category=r[2], details=json.loads(r[3]))
                    for r in self.db.execute(query, args)]

    def prune(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.get('retention_days', 7))).isoformat()
        with self.lock, self.db:
            for table in ('tasks', 'events'):
                self.db.execute(f'DELETE FROM {table} WHERE created < ?', (cutoff,))

    def clear_history(self):
        with self.lock, self.db:
            self.db.execute('DELETE FROM tasks')
            self.db.execute('DELETE FROM events')
        with self.lock:
            self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.backup_now()

    def close(self):
        with self.lock:
            self.db.close()


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Secrets:
    def __init__(self, store):
        self.store = store

    def get(self, key):
        from core import common, config
        if common.IS_MACOS:
            return config.keychain_get('networkdesk-' + key)
        if common.IS_WINDOWS:
            with self.store.lock:
                row = self.store.db.execute('SELECT protected FROM secrets WHERE id=?', (key,)).fetchone()
            return config.dpapi_decrypt(row[0]) if row else ''
        raise RuntimeError('Secure credential storage is unavailable')

    def set(self, key, value):
        from core import common, config
        if not value:
            self.delete(key)
            return
        if common.IS_MACOS:
            if not config.keychain_set('networkdesk-' + key, value):
                raise RuntimeError('Keychain write failed')
        elif common.IS_WINDOWS:
            protected = config.dpapi_encrypt(value)
            if not protected:
                raise RuntimeError('Credential encryption failed')
            with self.store.lock, self.store.db:
                self.store.db.execute('INSERT OR REPLACE INTO secrets VALUES (?,?)', (key, protected))
        else:
            raise RuntimeError('Secure credential storage is unavailable')

    def delete(self, key):
        from core import common, config
        if common.IS_MACOS:
            config.keychain_delete('networkdesk-' + key)
        with self.store.lock, self.store.db:
            self.store.db.execute('DELETE FROM secrets WHERE id=?', (key,))
