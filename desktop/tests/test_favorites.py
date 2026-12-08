import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from desktop.favorites import DesktopFavorites, selected_json


class DesktopFavoritesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='kook-native-favorites-',dir=os.environ.get('KOOK_FAVORITES_TEST_TEMP'))
        self.root=Path(self.temp.name);self.controller=DesktopFavorites(self.root/'favorites.sqlite3')
        self.window=mock.Mock()
        self.webview=mock.patch.dict('sys.modules',{'webview':types.SimpleNamespace(OPEN_DIALOG=1,SAVE_DIALOG=2)})
        self.webview.start()

    def tearDown(self): self.webview.stop();self.temp.cleanup()

    def test_cancelled_dialog_and_invalid_path_never_import(self):
        self.window.create_file_dialog.return_value=None
        self.assertTrue(self.controller.invoke('import',{},self.window)['data']['cancelled'])
        self.assertFalse(self.controller.invoke('import',{'path':'anything'},self.window)['ok'])
        for name in ['appsecret.json','token.json','.env','key.json']:
            with self.assertRaises(ValueError): selected_json(self.root/name)

    def test_preview_confirmation_is_one_use_and_never_rereads_changed_file(self):
        path=self.root/'collection.json'
        path.write_text(json.dumps({'format':'kookmusic-favorites','schema_version':1,'items':[{'platform':'wy','source_id':'123','name':'测试'}]}),encoding='utf-8')
        self.window.create_file_dialog.return_value=[str(path)]
        preview=self.controller.invoke('import',{},self.window)['data']
        self.assertEqual(0,self.controller.store.list(0)['total'])
        path.write_text('{}',encoding='utf-8')
        self.assertEqual(1,self.controller.invoke('import.confirm',{'handle':preview['handle']},self.window)['data']['added'])
        self.assertFalse(self.controller.invoke('import.confirm',{'handle':preview['handle']},self.window)['ok'])

    def test_export_is_complete_and_roundtrips_without_credentials(self):
        self.controller.store.add(0,{'platform':'bili','source_id':'BV1ob411377C','page':2,'name':'视频'})
        path=self.root/'collection.json';self.window.create_file_dialog.return_value=str(path)
        result=self.controller.invoke('export',{},self.window)
        self.assertTrue(result['data']['exported'])
        self.assertEqual(1,self.controller.store.preview(1,path.read_bytes())['added'])
        self.assertEqual({'platform','source_id','page','name','artist'},set(json.loads(path.read_bytes())['items'][0]))
