import unittest
from unittest.mock import patch
from backend.service import NetworkService
from backend import repair_journeys as journeys
from backend.reports import report
from contract.mock import ContractError,validate

class RepairJourneyTests(unittest.TestCase):
    def setUp(self):
        self.service=NetworkService();self.addCleanup(self.service.store.close)
        self.bound={'platform':'macos','interface':'en0','gateway':'192.168.1.1','service':'Wi-Fi'}
        self.operation={'id':'a'*16,'action':'dns_auto','state':'running'}
        self.service.store.set_many({'history_enabled':True})
    def baseline(self,abnormal=True):
        with self.service.condition:
            task=self.service.create_task('diagnose')
            self.service.record(task,'外网连通探针','probe','abnormal' if abnormal else 'normal')
            self.service.transition(task,'succeeded')
            journeys.begin(self.service,self.operation,self.bound)
            self.operation['state']='succeeded';journeys.finish_action(self.service,self.operation)
        return task
    def finish(self,result='normal',gateway='192.168.1.1',state='succeeded'):
        with self.service.condition:
            task=self.service.create_task('diagnose')
            self.service.task_params[task['taskId']]={'repair_operation_id':self.operation['id']}
            task['conditions']={'connection':{'gateway':gateway,'interface':'en0'}}
            self.service.record(task,'外网连通探针','probe',result)
            self.service.transition(task,state)
        validate('Task',task)
        return task
    def test_linked_retest_is_required_before_resolved_and_is_reported(self):
        before=self.baseline()
        self.assertEqual(journeys.rows(self.service)[0]['assessment'],'awaiting_retest')
        after=self.finish()
        row=journeys.rows(self.service)[0]
        self.assertEqual(row['assessment'],'resolved')
        self.assertEqual(row['beforeTaskId'],before['taskId']);self.assertEqual(row['afterTaskId'],after['taskId'])
        self.assertEqual(report(self.service)['repairJourneys'][0]['assessment'],'resolved')
    def test_unknown_or_new_network_never_claims_resolved(self):
        self.baseline()
        for result,gateway in [('unknown','192.168.1.1'),('normal','192.168.2.1')]:
            self.finish(result,gateway)
            self.assertEqual(journeys.rows(self.service)[0]['assessment'],'inconclusive')
    def test_no_original_fault_and_cancelled_probe_have_explicit_conclusions(self):
        self.baseline(False);self.finish()
        self.assertEqual(journeys.rows(self.service)[0]['assessment'],'normal_without_baseline')
        self.finish(state='cancelled')
        self.assertEqual(journeys.rows(self.service)[0]['assessment'],'retest_cancelled')
    def test_running_action_and_network_change_block_retest(self):
        self.baseline()
        row=self.service.repair_journeys[self.operation['id']]
        body={'operationId':row['id'],'sceneRevision':self.service.revision}
        with patch('backend.service.run_worker',return_value=dict(self.bound,gateway='192.168.2.1')),patch('backend.service.internet_probe') as external:
            with self.service.condition:
                task=journeys.retest(self.service,body)
                self.service.condition.wait_for(lambda:task['state'] in {'succeeded','partial','failed'},timeout=2)
            self.assertEqual(task['state'],'partial');external.assert_not_called()
        row['actionState']='running'
        with self.assertRaises(ContractError):journeys.retest(self.service,body)

    def test_normal_after_failed_action_does_not_claim_a_successful_fix(self):
        self.baseline()
        self.service.repair_journeys[self.operation['id']]['actionState']='failed'
        self.finish()
        self.assertEqual(journeys.rows(self.service)[0]['assessment'],'normal_action_unconfirmed')

    def test_incomplete_operation_blocks_new_probe_and_old_optout_never_backfills(self):
        self.service.proxy.operation={'id':'b'*16,'state':'running'}
        with self.assertRaises(ContractError):self.service.start_diagnosis()
        self.service.proxy.operation=None
        self.service.store.set_many({'history_enabled':False})
        self.baseline()
        self.service.store.set_many({'history_enabled':True})
        self.finish()
        self.assertFalse(any(event['category']=='repair_journey' for event in self.service.store.timeline()))

    def test_malformed_history_is_ignored_and_interrupted_actions_are_not_resumed(self):
        self.baseline()
        row=dict(self.service.repair_journeys[self.operation['id']])
        damaged=dict(row,assessment={})
        interrupted=dict(row,actionState='running',assessment='awaiting_action')
        with patch.object(self.service.store,'timeline',return_value=[{'category':'repair_journey','details':damaged}]):
            self.assertEqual(journeys.load(self.service),{})
        with patch.object(self.service.store,'timeline',return_value=[{'category':'repair_journey','details':interrupted}]):
            restored=journeys.load(self.service)
            self.assertEqual(restored[row['id']]['actionState'],'failed')
            self.assertEqual(restored[row['id']]['assessment'],'action_failed')
