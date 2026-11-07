import unittest
from unittest.mock import patch, Mock
from backend.service import NetworkService
from backend.campus import sign_confirmation
from contract.mock import ContractError, validate

class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.service = NetworkService(confirmation_key=b'x'*32)
        self.proxy = self.service.proxy
        self.proxy.engine = Mock(running=False)
    def request(self, action, params):
        body = dict(action=action, params=params, target='local', sceneRevision=self.service.revision)
        validate('PreviewRequest', body)
        preview = self.proxy.preview(body)
        return dict(previewId=preview['previewId'], confirmation=sign_confirmation(b'x'*32, preview['previewId']), idempotencyKey='a'*32)
    def test_confirmation_replay_and_idempotency(self):
        request = self.request('engine_stop', {})
        result = self.proxy.execute(request)
        self.assertEqual(result, self.proxy.execute(request))
        self.proxy.engine.stop.assert_called_once()
        with self.assertRaises(ContractError):
            self.proxy.execute(dict(request, idempotencyKey='b'*32))
    def test_scene_change_invalidates_preview(self):
        request = self.request('engine_start', {})
        self.service.revision += 1
        with self.assertRaises(ContractError): self.proxy.execute(request)
        self.proxy.engine.start.assert_not_called()
    def test_invalid_signature_has_no_side_effect(self):
        request = self.request('engine_stop', {})
        request['confirmation'] = '0'*64
        with self.assertRaises(ContractError): self.proxy.execute(request)
        self.proxy.engine.stop.assert_not_called()
    def test_failed_import_keeps_previous_nodes(self):
        self.service.store.set_many({'subscription_summary': {'nodes': ['old']}})
        with patch.object(self.service.secrets, 'set') as save:
            with self.assertRaises(ValueError): self.proxy.perform('subscription_import', {'text':'bad'})
            save.assert_not_called()
        self.assertEqual(self.service.store.get('subscription_summary')['nodes'], ['old'])
    def test_lan_approval_rejects_public_and_loopback(self):
        for ip in ('8.8.8.8', '127.0.0.1'):
            with self.assertRaises(ContractError): self.request('sharing_approve', {'ip':ip})

if __name__ == '__main__': unittest.main()
