import ast
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


class BundledMediaTests(unittest.TestCase):
    def resolver(self, present):
        path = Path(__file__).resolve().parents[2] / 'windows' / 'config.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_resolve_media_tool')
        which = mock.Mock(return_value='system-ffmpeg.exe')
        namespace = {'sys': SimpleNamespace(platform='win32', frozen=True),
                     'os': SimpleNamespace(environ={'FFMPEG_PATH': 'legacy-custom.exe'},
                                           path=SimpleNamespace(join=os.path.join, isfile=lambda _: present)),
                     'shutil': SimpleNamespace(which=which), '_resolve_project_path': lambda value: 'app/' + value}
        exec(compile(ast.Module(body=[function], type_ignores=[]), 'bundled-media-fixture', 'exec'), namespace)
        return namespace['_resolve_media_tool'], which

    def test_portable_uses_bundled_tools_before_legacy_settings_or_system_path(self):
        resolve, which = self.resolver(True)
        self.assertEqual('app/' + os.path.join('ffmpeg', 'bin', 'ffmpeg.exe'), resolve('FFMPEG_PATH', 'ffmpeg.exe', 'ffmpeg'))
        which.assert_not_called()

    def test_missing_bundled_tool_does_not_silently_use_a_different_system_version(self):
        resolve, which = self.resolver(False)
        with self.assertRaises(FileNotFoundError):
            resolve('FFMPEG_PATH', 'ffmpeg.exe', 'ffmpeg')
        which.assert_not_called()
