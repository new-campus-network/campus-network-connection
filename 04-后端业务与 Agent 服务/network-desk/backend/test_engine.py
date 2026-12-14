import copy
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from backend.engine import Engine
from backend.tun_helper import configuration

class EngineTests(unittest.TestCase):
    def test_tun_helper_rejects_arbitrary_configuration(self):
        request={'archive':'/tmp/archive','nodes':[],'controller':19090,'port':17890,'secret':'x'*32,'lease':'/tmp/lease','stop':'/tmp/stop'}
        config=configuration(request)
        self.assertTrue(config['tun']['auto-route'])
        self.assertEqual(config['bind-address'],'127.0.0.1')
        invalid=copy.deepcopy(request);invalid['nodes']=[{'type':'vless','name':'a','server':'host','provider':'/root/file'}]
        with self.assertRaises(ValueError):configuration(invalid)
        with self.assertRaises(ValueError):configuration(dict(request, command='whoami'))
    def test_failed_node_check_restores_previous_node(self):
        engine=Engine(Path(tempfile.gettempdir())/'unused-engine-test')
        engine.request=Mock(side_effect=[{'proxies':{'group':{'all':['old','new'],'now':'old'}}},{},{}])
        with patch('backend.process.run_worker',side_effect=OSError('failed')):
            with self.assertRaises(OSError):engine.switch('group','new')
        self.assertEqual(engine.request.call_args.args,('PUT','/proxies/group',{'name':'old'}))
    def test_bad_archive_leaves_existing_install_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            engine=Engine(directory)
            engine.binary.write_bytes(b'old')
            response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
            response.read=Mock(side_effect=[b'wrong',b''])
            with patch.object(engine.client,'open',return_value=response):
                with self.assertRaises(ValueError):engine.install()
            self.assertEqual(engine.binary.read_bytes(),b'old')

if __name__=='__main__':unittest.main()
