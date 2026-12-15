import os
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
    def test_unflagged_utf8_macos_app_name_is_read_consistently(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'unicode.zip'
            filename='一网通.app/Contents/Info.plist'
            placeholder='q'*len(filename.encode('utf-8'))
            with ZipFile(path,'w') as archive:archive.writestr(placeholder,b'fixture')
            path.write_bytes(path.read_bytes().replace(placeholder.encode(),filename.encode('utf-8')))
            self.assertEqual(archive_members(path)[0].filename,filename)
    def test_new_archive_is_compatible_with_old_reader_and_keeps_executable_mode(self):
        from scripts.archive_network_macos import archive_app
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);app=root/'一网通.app';binary=app/'Contents/MacOS/network-desk'
            binary.parent.mkdir(parents=True);binary.write_bytes(b'fixture');binary.chmod(0o755)
            archive=root/'app.zip';archive_app(app,archive)
            with ZipFile(archive) as reader:
                entry=reader.getinfo('一网通.app/Contents/MacOS/network-desk')
                self.assertTrue(entry.flag_bits & 0x800)
                if os.name != 'nt':
                    self.assertEqual((entry.external_attr>>16)&0o777,0o755)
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
