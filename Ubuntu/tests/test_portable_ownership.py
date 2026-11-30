"""Portable startup must never kill a shared npm component owned by another app."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


class PortableOwnershipTests(unittest.TestCase):
    def load_port_cleanup(self, busy):
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'run.py').read_text(encoding='utf-8'))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_kill_port')
        sockets = mock.MagicMock()
        if busy:
            sockets.socket.return_value.__enter__.return_value.bind.side_effect = OSError('synthetic port conflict')
        processes = mock.MagicMock()
        namespace = {
            'os': SimpleNamespace(environ={'KOOK_MUSIC_PORTABLE_GUARDIAN': '1'}),
            'socket': sockets, 'subprocess': processes,
        }
        exec(compile(ast.Module(body=[function], type_ignores=[]), 'portable-cleanup-fixture', 'exec'), namespace)
        return namespace['_kill_port'], processes

    def test_foreign_api_port_is_rejected_without_process_cleanup(self):
        cleanup, processes = self.load_port_cleanup(True)
        with self.assertRaisesRegex(ValueError, '18484'):
            cleanup(18484, 'same-shared-npm-directory')
        processes.check_output.assert_not_called()
        processes.run.assert_not_called()

    def test_free_api_port_needs_no_process_enumeration(self):
        cleanup, processes = self.load_port_cleanup(False)
        cleanup(18484, 'shared-npm-directory')
        processes.check_output.assert_not_called()
        processes.run.assert_not_called()
