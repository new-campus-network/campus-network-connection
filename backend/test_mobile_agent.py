import json,unittest
from unittest.mock import Mock
from mobile.agent_runtime import run_turn


def call(name,args=None):
    return {'id':'fixture-call','type':'function','function':{'name':name,'arguments':json.dumps(args or {})}}

class MobileAgentTests(unittest.TestCase):
    def turn(self,replies,**kwargs):
        provider=Mock(side_effect=replies)
        result=run_turn('解释证据，password=synthetic-secret','home',[],key='synthetic-key',consent=True,provider=provider,**kwargs)
        return result,provider
    def test_unapproved_probe_and_arbitrary_tools_never_execute(self):
        probe=Mock()
        result,provider=self.turn([{'tool_calls':[call('start_light_diagnosis'),call('run_shell',{'command':'delete data'})]}, {'content':'没有检测授权。'}],diagnose=probe)
        probe.assert_not_called();self.assertEqual(result['records'],[])
        tool_messages=provider.call_args_list[-1].args[0]
        self.assertIn('PERMISSION_REQUIRED',str(tool_messages));self.assertIn('NOT_ALLOWED',str(tool_messages))
        self.assertNotIn('synthetic-secret',str(tool_messages))
    def test_authorized_probe_runs_once_and_proposals_wait_for_user(self):
        probe=Mock(return_value={'kind':'diagnose','results':[{'result':'unknown'}]})
        result,_=self.turn([{'tool_calls':[call('start_light_diagnosis'),call('start_light_diagnosis'),call('prepare_action',{'action':'speed'})]}, {'content':'检查证据不足，测速需要确认。'}],diagnose=probe,diagnosis_requested=True)
        probe.assert_called_once();self.assertEqual(len(result['records']),1)
        self.assertEqual(result['proposals'][0]['action'],'speed')
        self.assertEqual(result['records'][0]['scene'],'home')
    def test_cancelled_turn_does_not_call_provider_or_probe(self):
        probe=Mock();provider=Mock()
        result=run_turn('检查','home',[],key='synthetic-key',consent=True,provider=provider,diagnose=probe,diagnosis_requested=True,cancelled=lambda:True)
        self.assertTrue(result['cancelled']);probe.assert_not_called();provider.assert_not_called()
    def test_offline_and_cloud_failure_preserve_authorized_local_diagnosis(self):
        for consent,provider in [(False,Mock()),(True,Mock(side_effect=OSError('network')))]:
            probe=Mock(return_value={'kind':'diagnose','results':[]})
            result=run_turn('检查','home',[],key='synthetic-key',consent=consent,provider=provider,diagnose=probe,diagnosis_requested=True)
            probe.assert_called_once();self.assertEqual(result['source'],'local');self.assertEqual(len(result['records']),1)
    def test_cross_scene_evidence_is_not_sent(self):
        provider=Mock(side_effect=[{'tool_calls':[call('read_evidence')]},{'content':'仅使用家庭证据。'}])
        run_turn('状态','home',[{'scene':'campus','summary':'campus-only-evidence'}],key='synthetic-key',consent=True,provider=provider)
        self.assertNotIn('campus-only-evidence',str(provider.call_args.args[0]))
