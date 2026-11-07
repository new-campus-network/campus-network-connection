import unittest
from unittest.mock import patch
from backend import repairs

class RepairTests(unittest.TestCase):
    def test_network_change_blocks_all_commands(self):
        with patch('backend.repairs.inspect',return_value={'interface':'new','gateway':'new'}),patch('backend.repairs.command') as execute:
            with self.assertRaises(ValueError):repairs.apply('dns_auto',{'interface':'old','gateway':'old'})
            execute.assert_not_called()
    def test_unknown_operation_cannot_become_command(self):
        state={'interface':'iface','gateway':'gateway'}
        with patch('backend.repairs.inspect',return_value=state),patch('backend.repairs.command') as execute:
            with self.assertRaises(ValueError):repairs.apply('arbitrary_shell',state)
            execute.assert_not_called()

if __name__=='__main__':unittest.main()
