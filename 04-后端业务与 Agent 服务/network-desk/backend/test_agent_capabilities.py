import json,unittest
from unittest.mock import Mock,patch
from jsonschema import ValidationError
from backend.agent_tools import AgentTurn,AGENT_ACTIONS
from backend.service import NetworkService
from backend.deepseek import chat
from contract.mock import ContractError,validate

class AgentCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.service=NetworkService(confirmation_key=b'x'*32);self.addCleanup(self.service.store.close)
    def test_cancel_guard_inside_dispatch_prevents_a_late_authorized_probe(self):
        turn=AgentTurn(self.service,diagnosis_requested=True,cancelled=lambda:True)
        with patch.object(self.service,'start_diagnosis') as start:
            with self.assertRaises(InterruptedError):turn.call('start_light_diagnosis',{'sceneRevision':self.service.revision,'params':{'symptom':'no_internet'}})
            start.assert_not_called()
    def test_setup_routes_collect_credentials_in_ui_not_model(self):
        turn=AgentTurn(self.service)
        result=turn.call('request_user_setup',{'destination':'subscription'})
        self.assertFalse(result['credentialsSharedWithModel'])
        self.assertEqual(turn.navigation_requests[0]['page'],'proxy')
        with self.assertRaises(ValidationError):turn.call('request_user_setup',{'destination':'https://attacker.invalid'})
        with self.assertRaises(ValidationError):turn.call('request_user_setup',{'destination':'model','password':'synthetic'})
    def test_campus_read_excludes_credentials_urls_and_account_names(self):
        self.service.scene='campus'
        self.service.store.save_profile({'id':'a'*24,'username':'private-user','password':'synthetic-password','auth_url':'https://private.example','name':'private-label','validated':True})
        result=AgentTurn(self.service).call('read_campus',{})
        encoded=json.dumps(result)
        for value in ('private-user','synthetic-password','private.example','private-label'):self.assertNotIn(value,encoded)
        self.assertEqual(result['profiles'][0]['id'],'a'*24)
    def test_running_or_other_scene_repairs_cannot_be_proposed_for_retest(self):
        identifier='a'*16
        self.service.repair_journeys[identifier]={'id':identifier,'scene':'campus','actionState':'succeeded'}
        args={'operationId':identifier,'sceneRevision':self.service.revision}
        turn=AgentTurn(self.service)
        with self.assertRaises(ContractError):turn.call('propose_repair_retest',args)
        self.service.repair_journeys[identifier].update(scene='home',actionState='running')
        with self.assertRaises(ContractError):turn.call('propose_repair_retest',args)
        self.service.repair_journeys[identifier]['actionState']='succeeded'
        with patch.object(self.service,'start_diagnosis') as start:
            result=turn.call('propose_repair_retest',args)
            start.assert_not_called();self.assertFalse(result['started'])
    def test_advertised_action_schema_matches_permissions_and_navigation_contract(self):
        provider=Mock(return_value={'content':'尚无当前证据。'})
        with patch('backend.deepseek.model_completion',provider):result=chat(self.service,'状态',key='synthetic')
        tools=provider.call_args.args[2]
        proposal=next(t['function']['parameters'] for t in tools if t['function']['name']=='prepare_action')
        advertised=set()
        for branch in proposal['oneOf']:
            action=branch['properties']['action'];advertised.update(action.get('enum',[action.get('const')]))
        self.assertEqual(advertised,AGENT_ACTIONS)
        validate('ChatResponse',{'requestId':'fixture','data':result})
