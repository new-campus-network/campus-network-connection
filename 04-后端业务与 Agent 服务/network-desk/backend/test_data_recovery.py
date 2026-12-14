import tempfile
from pathlib import Path
import unittest
from backend.storage import Store
from backend.service import NetworkService
from backend.data_recovery import prepare_restore

class RecoveryTests(unittest.TestCase):
    def test_committed_restore_wal_survives_process_interruption(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'active.sqlite3'
            store=Store(path);store.set_many({'scene':'campus'});store.close()
            pending=Path(str(path)+'.restore.pending')
            code=("import os,sys;from backend.storage import Store;"
                  "s=Store(sys.argv[1]);s.set_many({'scene':'home','model':'deepseek-v4-pro'});os._exit(0)")
            subprocess.run([sys.executable,'-c',code,str(pending)],check=True,
                           cwd=Path(__file__).resolve().parents[1])
            self.assertTrue(Path(str(pending)+'-wal').exists())
            restored=Store(path)
            try:
                self.assertEqual(restored.get('scene'),'home')
                self.assertEqual(restored.get('model'),'deepseek-v4-pro')
                self.assertFalse(restored.get('cloud_consent'))
                self.assertTrue(list(Path(directory).glob('active.before-restore-*')))
            finally:restored.close()

    def test_interrupted_restore_copy_does_not_block_startup_or_replace_active_data(self):
        for candidate in (b'', b'partial sqlite copy'):
            with self.subTest(candidate=candidate), tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'active.sqlite3'
                store=Store(path)
                store.set_many({'scene':'home','cloud_consent':True,'guard_wanted':True})
                store.close()
                pending=Path(str(path)+'.restore.pending')
                pending.write_bytes(candidate)
                restored=Store(path)
                try:
                    self.assertEqual(restored.get('scene'),'home')
                    self.assertFalse(restored.get('cloud_consent'))
                    self.assertFalse(restored.get('guard_wanted'))
                    self.assertIn('准备未完成',restored.recovery_notice)
                    self.assertFalse(pending.exists())
                    quarantined=list(Path(directory).glob('*invalid-restore-*'))
                    self.assertEqual(len(quarantined),1)
                    self.assertEqual(quarantined[0].read_bytes(),candidate)
                finally:restored.close()
                reopened=Store(path)
                try:
                    self.assertEqual(reopened.get('scene'),'home')
                    self.assertIsNone(reopened.recovery_notice)
                finally:reopened.close()

    def test_corruption_restores_snapshot_without_discarding_original(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.sqlite3'
            store=Store(path);store.set_many({'scene':'home'});store.close()
            path.write_bytes(b'broken file')
            restored=Store(path)
            try:
                self.assertEqual(restored.get('scene'),'home')
                self.assertIn('恢复最近',restored.recovery_notice)
                self.assertTrue(list(Path(directory).glob('state.corrupt-*')))
                self.assertFalse(restored.get('guard_wanted'))
            finally:restored.close()
    def test_explicit_restore_disables_cloud_and_previous_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            original=Store(Path(directory)/'original.sqlite3')
            original.set_many({'scene':'campus','guard_wanted':True,'cloud_consent':True})
            original.save_profile({'id':'a'*24,'name':'fixture','username':'fixture','auth_url':'https://campus.example','login_type':'cmcc','validated':True})
            original.backup_now();source=Path(str(original.path)+'.backup');original.close()
            path=Path(directory)/'target.sqlite3'
            service=NetworkService(store=Store(path))
            prepare_restore(service,source);service.store.close()
            restored=Store(path)
            try:
                self.assertEqual(restored.get('scene'),'campus')
                self.assertFalse(restored.get('guard_wanted'));self.assertFalse(restored.get('cloud_consent'))
                self.assertFalse(restored.profiles()[0]['validated'])
                self.assertTrue(list(Path(directory).glob('target.before-restore-*')))
            finally:restored.close()
    def test_foreign_database_is_rejected_without_changing_active_data(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'foreign.db';db=sqlite3.connect(path);db.execute('CREATE TABLE unrelated(value)');db.close()
            service=NetworkService(store=Store(Path(directory)/'active.db'))
            try:
                service.store.set_many({'scene':'home'})
                with self.assertRaises(ValueError):prepare_restore(service,path)
                self.assertEqual(service.store.get('scene'),'home')
            finally:service.store.close()

if __name__=='__main__':unittest.main()
