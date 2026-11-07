import hashlib
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock
from zipfile import ZipFile
from backend.update_worker import apply
from backend.updates import archive_members

class UpdateTests(unittest.TestCase):
    def test_archive_traversal_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'unsafe.zip'
            with ZipFile(path,'w') as archive:archive.writestr('../outside.exe','unsafe')
            with self.assertRaises(ValueError):archive_members(path)
            self.assertFalse(Path(directory).parent.joinpath('outside.exe').exists())
    def transaction(self, healthy):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);target=root/'installed';candidate=root/'candidate'
            target.mkdir();candidate.mkdir()
            names=['NetworkDesk.exe','network-sidecar.exe','networkdesk-version.json']
            for name in names:
                target.joinpath(name).write_text('old');candidate.joinpath(name).write_text('new')
            state={'target':str(target),'candidate':str(candidate),'id':'test','health':str(root/'health'),
                   'nonce':'test-only-nonce','platform':'windows','version':'1.2.0'}
            launches=[]
            def start(path,env):
                launches.append(path)
                process=Mock();process.poll.return_value=None if healthy else 1
                if healthy:Path(env['CNM_UPDATE_HEALTH']).write_text(env['CNM_UPDATE_NONCE'])
                return process
            if healthy:self.assertTrue(apply(state,wait=False,starter=start))
            else:
                with self.assertRaises(RuntimeError):apply(state,wait=False,starter=start)
            for name in names:self.assertEqual(target.joinpath(name).read_text(),'new' if healthy else 'old')
            self.assertEqual(len(launches),1 if healthy else 2)
            self.assertEqual(__import__('json').loads(root.joinpath('result.json').read_text())['installed'],healthy)
    def test_healthy_candidate_preserves_previous_backup(self):self.transaction(True)
    def test_failed_startup_restores_all_previous_files(self):self.transaction(False)

if __name__=='__main__':unittest.main()
