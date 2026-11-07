import json
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend import diagnostics
from backend.privacy import redact


class ProbeTests(unittest.TestCase):
    def test_resolver_timeout_is_unknown_and_child_is_bounded(self):
        import subprocess
        with patch('backend.diagnostics.subprocess.run', side_effect=subprocess.TimeoutExpired('resolver', 5)):
            self.assertEqual(diagnostics.dns_probe()['result'], 'unknown')

    def test_target_rejects_private_resolved_addresses_and_credentials(self):
        for target in ['http://127.0.0.1', 'http://user:secret@example.com', 'file:///etc/passwd']:
            with self.subTest(target=target), patch('backend.diagnostics.dns_probe', return_value={
                'result': 'normal', 'addresses': [[2, '127.0.0.1']],
            }):
                with self.assertRaises(ValueError):
                    diagnostics.public_target(target)

    def test_dns_family_result_does_not_require_internet(self):
        with patch('backend.diagnostics.subprocess.run', return_value=SimpleNamespace(
            returncode=0, stdout=json.dumps([[int(socket.AF_INET), '192.0.2.1'], [int(socket.AF_INET6), '2001:db8::1']]).encode(),
        )):
            result = diagnostics.dns_probe('example.com')
            self.assertTrue(result['ipv4'])
            self.assertTrue(result['ipv6'])

    def test_cloud_boundary_redacts_secrets_and_malformed_url(self):
        result = redact('token=private-value https://u:p@example.com/path?key=secret 192.0.2.1 https://[bad')
        self.assertNotIn('private-value', result)
        self.assertNotIn('u:p@', result)
        self.assertNotIn('key=secret', result)
        self.assertNotIn('192.0.2.1', result)
