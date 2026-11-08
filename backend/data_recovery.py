"""SQLite snapshot recovery; original damaged files are always quarantined."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time


def validate_database(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>100_000_000:
        raise ValueError('Invalid database size')
    connection=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        if connection.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Database integrity check failed')
        if connection.execute('PRAGMA user_version').fetchone()[0]!=1:raise ValueError('Unsupported database version')
        objects=connection.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if any(kind in {'view','trigger'} for kind,_ in objects):raise ValueError('Database views/triggers are not accepted')
        required={'settings','profiles','tasks','events','secrets'}
        if {name for kind,name in objects if kind=='table'} != required:raise ValueError('Unexpected database schema')
        for table,columns in {'settings':['key','value'],'profiles':['id','value'],'tasks':['id','scene','created','value'],
                              'events':['id','scene','created','category','value'],'secrets':['id','protected']}.items():
            if [row[1] for row in connection.execute('PRAGMA table_info('+table+')')]!=columns:raise ValueError('Unexpected table columns')
    finally:connection.close()


def quarantine(path,category):
    path=Path(path)
    destination=path.with_name(path.stem+'.'+category+'-'+str(time.time_ns())+path.suffix)
    for suffix in ('','-wal','-shm'):
        item=Path(str(path)+suffix)
        if item.exists():os.replace(item,str(destination)+suffix)
    return destination


def open_database(path):
    path=Path(path)
    notice=None
    pending=Path(str(path)+'.restore.pending')
    if pending.exists():
        try:
            validate_database(pending)
        except (ValueError, sqlite3.Error):
            # A crash while copying a backup can leave an incomplete candidate.
            # Keep both it and the active database; never retry it on every boot.
            quarantine(pending,'invalid-restore')
            notice='上次备份恢复准备未完成，已隔离无效候选并保留原数据。请重新选择备份；云端发送和校园守护已关闭。'
        else:
            # Materialize committed WAL pages before renaming the database.
            # A process can die after commit but before closing the candidate.
            candidate=sqlite3.connect(pending)
            try:
                if candidate.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
                    raise sqlite3.OperationalError('Restore candidate is still busy')
            finally:candidate.close()
            quarantine(path,'before-restore')
            os.replace(pending,path)
            notice='已恢复所选备份。校园网络绑定需要重新验证；云端发送已关闭。原数据保留为恢复前副本。'
    connection=sqlite3.connect(path,check_same_thread=False)
    try:
        if connection.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise sqlite3.DatabaseError('Integrity check failed')
    except sqlite3.DatabaseError:
        connection.close()
        backup=Path(str(path)+'.backup')
        usable=False
        try:validate_database(backup);usable=True
        except (OSError,ValueError,sqlite3.Error):pass
        quarantine(path,'corrupt')
        if usable:shutil.copy2(backup,path)
        notice='数据文件损坏，已保留原件并'+('恢复最近有效备份。' if usable else '创建空数据文件；可从设置恢复已有备份。')
        connection=sqlite3.connect(path,check_same_thread=False)
    return connection,notice


def prepare_restore(service,source):
    if service.store.path is None:raise ValueError('Persistent database required')
    source=Path(source);validate_database(source)
    pending=Path(str(service.store.path)+'.restore.pending')
    if pending.exists():pending.unlink()
    descriptor=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(descriptor)
    original=sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)
    staged=sqlite3.connect(pending)
    try:
        original.backup(staged)
        from contract.mock import validate
        from backend.settings import profile_url
        import re
        allowed={'id','name','school','campus','ssid','gateway','username','auth_url','official_url','selfservice_url','login_type','allow_http','validated'}
        for identifier,value in staged.execute('SELECT id,value FROM profiles').fetchall():
            if not re.fullmatch(r"[a-f0-9]{24}",identifier):raise ValueError("Invalid profile identifier")
            profile=json.loads(value);profile={key:item for key,item in profile.items() if key in allowed}
            for field in ("auth_url","official_url","selfservice_url"):
                if field in profile:profile[field]=profile_url(profile[field],optional=field!="auth_url")
            profile.update(id=identifier,validated=False)
            validate('ProfileWrite',profile)
            staged.execute('UPDATE profiles SET value=? WHERE id=?',(json.dumps(profile,ensure_ascii=False),identifier))
        staged.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',[
            ('guard_wanted','false'),('cloud_consent','false'),('legacy_migrated','true'),('staged_update','null')])
        staged.commit()
    except Exception:
        staged.close();pending.unlink(missing_ok=True);raise
    finally:
        original.close();staged.close()
    return {'prepared':True,'message':'备份已验证；重启后恢复。校园绑定会重新验证，云端同意关闭。'}
