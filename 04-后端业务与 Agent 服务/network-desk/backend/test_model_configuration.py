import io,json,unittest
from unittest.mock import patch
from backend.deepseek import complete,chat,test_connection
from backend.service import NetworkService
from contract.mock import validate

class ModelConfigurationTests(unittest.TestCase):
    def test_saved_model_reaches_worker_and_rejects_unknown_model(self):
        service=NetworkService();self.addCleanup(service.store.close)
        validate('SettingsWrite',{'model':'deepseek-v4-pro'})
        service.route('PUT','/v1/settings',{'model':'deepseek-v4-pro'})
        with patch('backend.deepseek.model_completion',return_value={'content':'没有检测证据。'}) as provider:
            result=chat(service,'状态',key='synthetic-key')
            self.assertEqual(result['source'],'deepseek')
            self.assertEqual(provider.call_args.kwargs['model'],'deepseek-v4-pro')
        with self.assertRaises(ValueError):complete('synthetic',[],[],'arbitrary-model')
    def test_model_is_captured_for_the_whole_turn_and_bad_restore_never_calls_provider(self):
        service=NetworkService();self.addCleanup(service.store.close)
        service.store.set_many({'model':'deepseek-v4-pro'})
        calls=[]
        def provider(key,messages,tools,cancelled,timeout,model):
            calls.append(model);service.store.set_many({'model':'deepseek-flash'})
            return {'tool_calls':[{'id':'fixture','function':{'name':'read_status','arguments':'{}'}}]} if len(calls)==1 else {'content':'没有检测证据。'}
        with patch('backend.deepseek.model_completion',provider):chat(service,'状态',key='synthetic-key')
        self.assertEqual(calls,['deepseek-v4-pro','deepseek-v4-pro'])
        service.store.set_many({'model':'unsupported-from-backup'})
        with patch('backend.deepseek.model_completion') as remote:
            value=chat(service,'状态',key='synthetic-key');remote.assert_not_called()
            self.assertIn('不受支持',value['text'])
    def test_provider_payload_and_connection_test_use_selected_model(self):
        response=io.BytesIO(json.dumps({'choices':[{'message':{'content':'ok'}}]}).encode())
        with patch('backend.deepseek.build_opener') as opener:
            opener.return_value.open.return_value=response
            complete('synthetic-key',[],[],'deepseek-v4-pro')
            payload=json.loads(opener.return_value.open.call_args.args[0].data)
            self.assertEqual(payload['model'],'deepseek-v4-pro')
        response=io.BytesIO(b'{"data":[{"id":"deepseek-v4-pro"}]}')
        with patch('backend.deepseek.build_opener') as opener:
            opener.return_value.open.return_value=response
            self.assertTrue(test_connection('synthetic-key','deepseek-v4-pro')['modelAvailable'])
