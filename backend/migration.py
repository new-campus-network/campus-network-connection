"""Read-only legacy import with a protected backup and deterministic IDs."""
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from core import common, config
from backend.storage import user_directory


def migrate(service, source=None):
    if service.store.get('legacy_migrated', False):
        return
    source = Path(source or common.CONFIG_PATH)
    if not source.is_file():
        service.store.set_many({'legacy_migrated': True})
        return
    data = source.read_bytes()
    if len(data) > 2_000_000:
        raise ValueError('Legacy configuration exceeds import limit')
    legacy = json.loads(data)
    rows = legacy.get('profiles', [])
    if not isinstance(rows, list):
        raise ValueError('Invalid legacy profile list')
    backup = user_directory() / 'migration-backup.json'
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    imported = []
    for index, row in enumerate(rows[:50]):
        if not isinstance(row, dict) or row.get('profile_type', 'campus') != 'campus':
            continue
        parsed = urlsplit(row.get('auth_url', ''))
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.fragment:
            continue
        identifier = hashlib.sha256((str(source.resolve()) + ':' + str(index)).encode()).hexdigest()[:24]
        profile = {k: str(row.get(k, ''))[:512] for k in ('name', 'ssid', 'gateway', 'username', 'auth_url', 'login_type')}
        profile['auth_url']=parsed._replace(query='',fragment='').geturl()
        profile.update(id=identifier, validated=False, allow_http=False)
        password = row.get('password', '')
        if row.get('password_store') == 'keychain':
            password = config.keychain_get(row.get('secret_id', ''))
        elif row.get('password_store') == 'dpapi':
            password = config.dpapi_decrypt(row.get('password_enc', ''))
        if password:
            service.secrets.set('profile-' + identifier, password)
        profile['has_password'] = bool(password)
        imported.append(profile)
    # SQLite transaction commits all imported metadata and the marker together.
    # Retrying after a crash replaces only deterministic migration IDs.
    with service.store.lock, service.store.db:
        for profile in imported:
            service.store.db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?)',
                                     (profile['id'], json.dumps(profile, ensure_ascii=False)))
        service.store.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('legacy_migrated', 'true'))
