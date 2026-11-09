import unittest
from unittest.mock import patch
from proxy_subscription import parse_subscription, SubscriptionError
from backend.service import NetworkService
from backend.deepseek import chat


class ClashImportTests(unittest.TestCase):
    def test_import_preview_accepts_text_or_https_with_empty_other_field(self):
        from contract.mock import validate
        for params in ({"text":"proxies: []","url":""},{"text":"","url":"https://example.com/sub"},{"text":"proxies: []"},{"url":"https://example.com/sub"}):
            validate("PreviewRequest",{"action":"subscription_import","target":"local","params":params,"sceneRevision":0})

    def test_yaml_nodes_only_and_names_unique(self):
        raw='''mixed-port: 9999
external-controller: 0.0.0.0:9999
rules: [MATCH,DIRECT]
proxies:
  - {name: sample, type: ss, server: example.com, port: 443, cipher: aes-128-gcm, password: private-fixture}
  - {name: sample, type: trojan, server: example.net, port: 443, password: private-fixture}
  - {name: unsupported, type: unknown, server: example.net, port: 443}
'''
        nodes,rejected=parse_subscription(raw)
        self.assertEqual(rejected,1)
        self.assertEqual([n['name'] for n in nodes],['sample','sample (2)'])
        self.assertNotIn('external-controller',str(nodes))
        self.assertNotIn('rules',str(nodes))

    def test_unsafe_invalid_and_unbounded_configs_rejected(self):
        samples=['proxies: !!python/object/apply:os.system [echo fixture]',
                 'proxies: &x [*x]', 'proxies: []',
                 'proxies: [{type: ss, server: a, port: true, cipher: c, password: p}]',
                 'proxies: [{type: trojan, server: a, port: 443}]',
                 'proxies: '+('['*30)+'0'+(']'*30),
                 'proxies: [{type: socks5, server: a, port: 65536}]']
        for raw in samples:
            with self.subTest(raw=raw),self.assertRaises(SubscriptionError):parse_subscription(raw)

    def test_direct_chat_proxy_material_never_calls_provider(self):
        service=NetworkService()
        self.addCleanup(service.store.close)
        with patch('backend.deepseek.model_completion',side_effect=AssertionError('credential sent to model')):
            for prompt in ['导入订阅 https://example.com/sub?token=private-fixture',
                           'trojan://private-fixture@example.com:443', 'proxies:\n- password: private-fixture']:
                result=chat(service,prompt,key='test-key',scene_revision=service.revision)
                self.assertEqual(result['source'],'local')
                self.assertNotIn('private-fixture',str(result))

    def test_activity_is_shared_and_revision_scoped(self):
        service=NetworkService()
        self.addCleanup(service.store.close)
        with service.condition:
            task=service.create_task('speed')
        activity=service.route('GET','/v1/activity',None)[2]
        self.assertEqual(activity['task']['taskId'],task['taskId'])
        service.revision+=1
        self.assertIsNone(service.route('GET','/v1/activity',None)[2]['task'])

    def test_import_keeps_transport_lists_in_generated_yaml(self):
        import yaml
        from proxy_subscription import build_mihomo_config
        nodes,_=parse_subscription('''proxies:
  - {name: v, type: vless, server: example.com, port: 443, uuid: fixture-uuid, alpn: [h2, http/1.1], network: ws, ws-opts: {path: /websocket, headers: {Host: example.com}}}
''')
        generated=yaml.safe_load(build_mihomo_config(nodes)[0])
        self.assertEqual(generated['proxies'][0]['alpn'],['h2','http/1.1'])
        self.assertEqual(generated['proxies'][0]['ws-opts']['headers']['Host'],'example.com')

    def test_failed_import_preserves_existing_secret_reference(self):
        service=NetworkService()
        self.addCleanup(service.store.close)
        service.store.set_many({'proxy_node_secret':'existing-fixture','subscription_summary':{'nodes':[{'name':'old','type':'ss'}]}})
        with patch.object(service.secrets,'set') as write:
            with self.assertRaises(SubscriptionError):service.proxy.perform('subscription_import',{'text':'proxies: []'})
            write.assert_not_called()
        self.assertEqual(service.store.get('proxy_node_secret'),'existing-fixture')
        self.assertEqual(service.store.get('subscription_summary')['nodes'][0]['name'],'old')
