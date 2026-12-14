import unittest
from backend.service import NetworkService
from backend.reports import report
from backend.privacy import redact_value

class ReportTests(unittest.TestCase):
    def test_nested_redaction_preserves_json_structure(self):
        value={'url':'https://example.com/path?token=secret','password':'private','nested':['192.0.2.3','sk-example123456']}
        result=redact_value(value)
        self.assertNotIn('private',str(result));self.assertNotIn('192.0.2.3',str(result))
        self.assertEqual(result['url'],'https://example.com/path')
        self.assertIsInstance(result['nested'],list)
    def test_comparisons_do_not_mix_scenes_or_conditions(self):
        service=NetworkService();self.addCleanup(service.store.close)
        service.store.set_many({'history_enabled':True})
        for scene,location,speed in [('home','room',10),('home','room',20),('home','other',100),('campus','room',200)]:
            with service.condition:
                task=service.create_task('speed')
            task['conditions']={'node':'example.com','path':'current','location':location,'budget_bytes':1000000}
            task['evidence']=[{'targetLabel':'下载','measurement':speed,'unit':'Mbps'}]
            task['state']='succeeded';service.store.task(task,scene)
        value=report(service)
        self.assertEqual(len(value['comparisons']),1)
        self.assertEqual(value['comparisons'][0]['changes'][0]['delta'],10)
        self.assertEqual(len(value['tasks']),3)

if __name__=='__main__':unittest.main()
