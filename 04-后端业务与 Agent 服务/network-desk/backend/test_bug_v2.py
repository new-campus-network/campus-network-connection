import unittest
from unittest.mock import patch,Mock
from backend.service import NetworkService
from backend import settings
from backend.update_feed import select,ORIGIN,UpdateFeed
from contract.mock import ContractError,validate

class BugV2Tests(unittest.TestCase):
    def service(self):
        s=NetworkService();self.addCleanup(s.store.close);return s
    def test_key_read_is_explicit_and_never_in_settings_snapshot(self):
        s=self.service();s.store.set_many({'model_key_configured':True})
        with patch.object(s.secrets,'get',return_value='synthetic-key'):
            self.assertEqual(settings.routes(s,'POST','/v1/model/key',{})['model_key'],'synthetic-key')
            self.assertNotIn('synthetic-key',str(settings.snapshot(s)))
    def test_draft_connection_tests_selected_key_without_persisting_or_enabling_cloud(self):
        s=self.service()
        with patch('backend.deepseek.test_connection',return_value={'connected':True}) as call,patch.object(s.secrets,'set') as save:
            settings.routes(s,'POST','/v1/model/test',{'model_key':'synthetic-key','model':'deepseek-v4-pro'})
            call.assert_called_once_with('synthetic-key','deepseek-v4-pro');save.assert_not_called()
            self.assertFalse(s.store.get('cloud_consent',False))
            self.assertFalse(s.store.get('model_key_configured',False))
        with self.assertRaises(ContractError):settings.routes(s,'POST','/v1/model/test',{})
    def test_model_test_contract_rejects_arbitrary_model_and_empty_key(self):
        for body in [{'model_key':''},{'model':'unexpected'}]:
            with self.assertRaises(Exception):validate('ModelTest',body)
    def feed(self):
        return {'format':'networkdesk-updates-v1','platforms':{'macos-arm64':{'version':'1.4.0','sha256':'a'*64,'bytes':100,'url':ORIGIN+'/downloads/new.zip'}}}
    def test_update_compares_numeric_versions_and_platform(self):
        self.assertEqual(select(self.feed(),'1.3.0','macos-arm64')['state'],'available')
        self.assertEqual(select(self.feed(),'1.4.0','macos-arm64')['state'],'current')
        self.assertEqual(select(self.feed(),'1.10.0','macos-arm64')['state'],'current')
        self.assertEqual(select(self.feed(),'1.3.0','windows-x64')['state'],'unavailable')
    def test_update_rejects_wrong_origin_hash_or_size(self):
        for change in [{'url':'https://example.com/new.zip'},{'sha256':'bad'},{'bytes':-1}]:
            feed=self.feed();feed['platforms']['macos-arm64'].update(change)
            with self.assertRaises(ValueError):select(feed,'1.3.0','macos-arm64')
    def test_update_failure_is_never_reported_as_latest(self):
        s=self.service();feed=UpdateFeed(s)
        with patch('backend.update_feed.open_url',side_effect=OSError()):
            self.assertEqual(feed.check()['state'],'failed')
        with self.assertRaises(ContractError):feed.download()

    def test_download_checks_hash_before_staging_and_reports_progress(self):
        import io,tempfile,time,hashlib
        from pathlib import Path
        for valid in [True,False]:
            s=self.service();feed=UpdateFeed(s);raw=b'x'*100;row=self.feed()['platforms']['macos-arm64'];row['sha256']=hashlib.sha256(raw).hexdigest() if valid else 'a'*64
            feed.value={'state':'available','artifact':row}
            with tempfile.TemporaryDirectory() as directory,patch('backend.update_feed.user_directory',return_value=Path(directory)),patch('backend.update_feed.open_url',return_value=io.BytesIO(raw)),patch('backend.update_feed.stage',return_value={'version':'1.4.0'}) as stage:
                feed.download()
                for _ in range(200):
                    if feed.snapshot()['state']!='downloading':break
                    time.sleep(.01)
                self.assertEqual(feed.snapshot()['state'],'downloaded' if valid else 'failed')
                self.assertEqual(stage.call_count,1 if valid else 0)
    def test_saved_key_roundtrip_and_delete_keep_secrets_out_of_snapshots(self):
        s=self.service();memory={}
        with patch.object(s.secrets,'set',side_effect=lambda k,v:memory.update({k:v})),patch.object(s.secrets,'get',side_effect=lambda k:memory.get(k,'')):
            result=settings.routes(s,'PUT','/v1/settings',{'model_key':'synthetic-roundtrip-key'})
            self.assertTrue(result['model_key_configured']);self.assertNotIn('synthetic-roundtrip-key',str(result))
            self.assertEqual(settings.routes(s,'POST','/v1/model/key',{})['model_key'],'synthetic-roundtrip-key')
            result=settings.routes(s,'PUT','/v1/settings',{'model_key':''})
            self.assertFalse(result['model_key_configured']);self.assertEqual(settings.routes(s,'POST','/v1/model/key',{})['model_key'],'')
