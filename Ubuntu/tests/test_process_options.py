"""A windowed parent must not give its CLI helpers a new console."""
import ast
import asyncio
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


PLATFORM = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('background_options_fixture', PLATFORM / 'process_options.py')
options = importlib.util.module_from_spec(spec)
spec.loader.exec_module(options)


def source_function(path, name, namespace):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    function = next(node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
    exec(compile(ast.Module(body=[function], type_ignores=[]), 'background-process-fixture', 'exec'), namespace)
    return namespace[name]


class BackgroundProcessTests(unittest.TestCase):
    def test_windows_flags_hide_console_without_detaching_process_ownership(self):
        with mock.patch.object(options.sys, 'platform', 'win32'):
            flags = options.background_process_options(new_process_group=True)['creationflags']
        self.assertEqual(0x08000200, flags)
        self.assertFalse(flags & (0x00000008 | 0x00000010 | 0x01000000))

    def test_ubuntu_gets_no_windows_creation_flags(self):
        with mock.patch.object(options.sys, 'platform', 'linux'):
            self.assertEqual({}, options.background_process_options(new_process_group=True))

    def test_node_version_and_npm_global_root_probes_are_hidden_but_keep_output(self):
        process = mock.Mock()
        namespace = {'NODE_EXECUTABLE': 'system-node', 'NPM_EXECUTABLE': 'system-npm',
                     '_system_node_modules_cache': None, 'os': os, 'subprocess': process,
                     '_path_is_within': lambda *args: False, 'PROJECT_ROOT': str(PLATFORM),
                     'logger': mock.Mock(), 'background_process_options': options.background_process_options}
        version = source_function(PLATFORM / 'run.py', '_system_node_version', namespace)
        root = source_function(PLATFORM / 'run.py', '_system_node_modules', namespace)
        process.run.side_effect = [SimpleNamespace(stdout='v22.1.0\n'), SimpleNamespace(stdout='C:/shared/npm\n')]
        with mock.patch.object(options.sys, 'platform', 'win32'):
            self.assertEqual(('22.1.0', 22), version())
            self.assertEqual(os.path.realpath('C:/shared/npm'), root())
        self.assertEqual(2, process.run.call_count)
        for call in process.run.call_args_list:
            self.assertEqual(0x08000000, call.kwargs['creationflags'])
            self.assertTrue(call.kwargs['capture_output'])
            self.assertTrue(call.kwargs['check'])
            self.assertNotIn('shell', call.kwargs)

    def test_media_launcher_hides_process_and_preserves_its_streams(self):
        create = mock.AsyncMock(return_value='synthetic-process')
        namespace = {'asyncio': SimpleNamespace(create_subprocess_exec=create),
                     'background_process_options': options.background_process_options}
        launch = source_function(PLATFORM / 'kookvoice' / 'kookvoice.py', '_create_media_subprocess', namespace)
        with mock.patch.object(options.sys, 'platform', 'win32'):
            self.assertEqual('synthetic-process', asyncio.run(launch('ffmpeg', '-i', '-', stdin=-1, stdout=-1, stderr=-1)))
        create.assert_awaited_once_with('ffmpeg', '-i', '-', stdin=-1, stdout=-1, stderr=-1, creationflags=0x08000000)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows console integration')
    def test_real_console_executable_has_no_console_handle(self):
        result = subprocess.run(
            [sys.executable, '-c', 'import ctypes; print(int(bool(ctypes.windll.kernel32.GetConsoleWindow())))'],
            capture_output=True, text=True, timeout=10, check=True,
            **options.background_process_options(),
        )
        self.assertEqual('0', result.stdout.strip())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows asynchronous console integration')
    def test_real_async_media_style_process_has_no_console_handle(self):
        namespace = {'asyncio': asyncio, 'background_process_options': options.background_process_options}
        launch = source_function(PLATFORM / 'kookvoice' / 'kookvoice.py', '_create_media_subprocess', namespace)
        async def probe():
            process = await launch(sys.executable, '-c', 'import ctypes; print(int(bool(ctypes.windll.kernel32.GetConsoleWindow())))',
                                   stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10)
            self.assertEqual(0, process.returncode, stderr.decode(errors='replace'))
            self.assertEqual(b'0', stdout.strip())
        asyncio.run(probe())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows batch integration')
    def test_batch_wrapper_does_not_give_its_child_a_console(self):
        # This models npm.cmd invoking node.exe, without loading any npm config.
        with tempfile.TemporaryDirectory(prefix='kookmusic-console-') as folder:
            script = Path(folder) / 'probe.cmd'
            command = subprocess.list2cmdline([sys.executable, '-c', 'import ctypes; print(int(bool(ctypes.windll.kernel32.GetConsoleWindow())))'])
            script.write_text('@echo off\n' + command + '\n', encoding='ascii')
            result = subprocess.run([str(script)], capture_output=True, text=True, timeout=10, check=True,
                                    **options.background_process_options())
        self.assertEqual('0', result.stdout.strip())
