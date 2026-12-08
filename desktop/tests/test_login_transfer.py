import base64
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from desktop import transfer_crypto as crypto
from desktop.login_transfer import LoginAdapter, LoginTransfer, validate_archive


def fixture():
    return {'version':1,'source_bot_id':'123','items':{
        'bot':{'token':'synthetic-bot-fixture-only'},
        'wy':{'cookie.txt':base64.b64encode(b'synthetic-cookie-fixture-only').decode()}}}


def all_categories_fixture():
    value=fixture()
    value['items'].update(qq={'qq_cookie.txt':base64.b64encode(b'synthetic-qq-fixture').decode()},
        bili={'bili_cookie.txt':base64.b64encode(b'synthetic-bili-fixture').decode()},
        cloud={'config':{'enabled':True,'host':'music.12306.gd.cn','port_start':28470,'port_end':28479,
               'path':'/edge/v2/connect','tls_verify':True,'agent_id':'synthetic-agent','agent_name':'Synthetic Agent',
               'preferred_port':None,'cloud_origin':'https://music.12306.gd.cn:28443'},
               'agent_token':'synthetic-agent-fixture-not-a-real-credential'})
    return value


@unittest.skipUnless(os.name=='nt','Windows CNG is required')
class TransferCryptoTests(unittest.TestCase):
    def test_standard_aes256_gcm_known_answer(self):
        cipher,tag=crypto._gcm(bytes(32),bytes(12),bytes(16))
        self.assertEqual('cea7403d4d606b6e074ec5d3baf39d18',cipher.hex())
        self.assertEqual('d0d1c8a799996bf0265b98b5d48ab919',tag.hex())
        self.assertEqual(bytes(16),crypto._gcm(bytes(32),bytes(12),cipher,tag=tag)[0])

    def test_randomized_authenticated_roundtrip_wrong_password_and_tampering(self):
        payload=json.dumps(fixture()).encode();password='synthetic-password-for-tests'
        a=crypto.encrypt(payload,password);b=crypto.encrypt(payload,password)
        self.assertNotEqual(a,b);self.assertNotIn(b'synthetic-bot',a)
        self.assertEqual(payload,crypto.decrypt(a,password))
        for raw,pw in [(a,'wrong-synthetic-password'),(a[:-1]+bytes([a[-1]^1]),password),(a[:24]+bytes([a[24]^1])+a[25:],password)]:
            with self.assertRaises(ValueError): crypto.decrypt(raw,pw)
        with self.assertRaises(ValueError): crypto.encrypt(payload,'short')
        with self.assertRaises(ValueError): crypto.decrypt(b'bad-format',password)


@unittest.skipUnless(os.name=='nt','Native Windows controller')
class LoginTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='kook-transfer-fixture-',dir=os.environ.get('KOOK_FAVORITES_TEST_TEMP'))
        self.path=Path(self.temp.name)/'fixture.kmlogin'
        self.adapter=mock.Mock();self.adapter.snapshot.side_effect=lambda selected:{**fixture(),'items':{name:fixture()['items'][name] for name in selected}}
        self.adapter.apply.return_value={'imported':['wy'],'service_restarted':True}
        self.maintenance=mock.Mock(side_effect=lambda operation:operation())
        self.controller=LoginTransfer(self.adapter,self.maintenance)
        self.window=mock.Mock();self.window.create_file_dialog.return_value=[str(self.path)]
        self.modules=mock.patch.dict('sys.modules',{'webview':types.SimpleNamespace(OPEN_DIALOG=1,SAVE_DIALOG=2)});self.modules.start()
        self.password='synthetic-password-for-tests'

    def tearDown(self): self.modules.stop();self.temp.cleanup()

    def prepare(self):
        self.path.write_bytes(crypto.encrypt(json.dumps(fixture()).encode(),self.password))
        return self.controller.invoke('import.prepare',{'password':self.password},self.window)['data']

    def test_export_only_selected_categories_no_login_values_returned(self):
        result=self.controller.invoke('export',{'categories':['wy'],'password':self.password},self.window)
        self.assertTrue(result['ok']);self.adapter.snapshot.assert_called_once_with(['wy'])
        self.assertEqual({'exported':['wy']},result['data'])
        self.assertNotIn('synthetic-bot',json.dumps(result))
        self.assertNotIn(b'synthetic-cookie',self.path.read_bytes())
        self.assertEqual(['wy'],list(json.loads(crypto.decrypt(self.path.read_bytes(),self.password))['items']))

    def test_preview_has_no_side_effect_and_apply_is_explicit_one_use_subset(self):
        prepared=self.prepare();self.maintenance.assert_not_called();self.adapter.apply.assert_not_called()
        self.assertEqual({'handle','categories','source_bot_id'},set(prepared))
        denied=self.controller.invoke('import.apply',{'handle':prepared['handle'],'categories':['wy'],'confirmed':False},self.window)
        self.assertFalse(denied['ok']);self.maintenance.assert_not_called()
        result=self.controller.invoke('import.apply',{'handle':prepared['handle'],'categories':['wy'],'confirmed':True},self.window)
        self.assertTrue(result['ok']);self.assertEqual(['wy'],self.adapter.apply.call_args.args[1])
        self.assertFalse(self.controller.invoke('import.apply',{'handle':prepared['handle'],'categories':['wy'],'confirmed':True},self.window)['ok'])

    def test_cancel_wrong_password_and_foreign_path_payload_never_write(self):
        self.prepare()
        self.controller.invoke('cancel',{},self.window)
        result=self.controller.invoke('import.prepare',{'password':'incorrect-test-password'},self.window)
        self.assertFalse(result['ok']);self.adapter.apply.assert_not_called()
        result=self.controller.invoke('export',{'password':self.password,'categories':['bot'],'path':'arbitrary'},self.window)
        self.assertFalse(result['ok'])

    def test_mismatched_bot_or_archive_paths_are_rejected(self):
        bad=fixture();bad['items']['wy']={'../../other':base64.b64encode(b'synthetic').decode()}
        with self.assertRaises(ValueError): validate_archive(bad)
        adapter=LoginAdapter(Path(self.temp.name),lambda:{})
        with mock.patch.object(adapter,'settings') as settings,mock.patch('edge.identity.probe_bot_identity',return_value={'verified':True,'bot_id':'456'}),mock.patch('desktop.login_transfer._write') as write:
            settings.return_value._read.return_value={'BOT_TOKEN':'synthetic-current-token'}
            with self.assertRaisesRegex(ValueError,'其他机器人'): adapter.apply(fixture(),['wy'])
            write.assert_not_called()

    def test_adapter_exports_all_five_categories_from_fixed_sources_only(self):
        archive=all_categories_fixture();adapter=LoginAdapter(Path(self.temp.name),lambda:{'verified':True,'bot_id':'123'})
        values={'cookie.txt':b'synthetic-wy-fixture','cookie.json':b'[]','qq_cookie.txt':b'synthetic-qq-fixture',
                'qq_credential.json':b'{"fixture":true}','bili_cookie.txt':b'synthetic-bili-fixture','edge-agent.dpapi':b'synthetic-encrypted-fixture'}
        with mock.patch.object(adapter,'settings') as settings,mock.patch.object(adapter,'_cloud',return_value=archive['items']['cloud']['config']),mock.patch('pathlib.Path.is_file',return_value=True),mock.patch('desktop.login_transfer._read',side_effect=lambda path:values[path.name]) as read,mock.patch('edge.local_settings._dpapi',return_value=archive['items']['cloud']['agent_token'].encode()),mock.patch('edge.identity.probe_bot_identity',return_value={'verified':True,'bot_id':'123'}):
            settings.return_value._read.return_value={'BOT_TOKEN':archive['items']['bot']['token']}
            result=adapter.snapshot(['bot','wy','qq','bili','cloud'])
            self.assertEqual({'bot','wy','qq','bili','cloud'},set(result['items']))
            self.assertEqual(set(values),{call.args[0].name for call in read.call_args_list})

    def test_adapter_selective_import_reprotects_bot_and_cloud_without_exposing_values(self):
        archive=validate_archive(all_categories_fixture());adapter=LoginAdapter(Path(self.temp.name),lambda:{})
        with mock.patch.object(adapter,'settings') as settings,mock.patch.object(adapter,'_cloud_write') as cloud_write,mock.patch('edge.identity.probe_bot_identity',return_value={'verified':True,'bot_id':'123'}),mock.patch('edge.local_settings._dpapi',return_value=b'synthetic-protected-data') as protect,mock.patch('pathlib.Path.is_file',return_value=False),mock.patch('desktop.login_transfer._write') as write:
            settings.return_value._read.return_value={}
            settings.return_value.settings_path=Path(self.temp.name)/'synthetic-local-settings.data'
            result=adapter.apply(archive,['bot','wy','qq','bili','cloud'])
            self.assertEqual(['bot','wy','qq','bili','cloud'],result['imported'])
            self.assertEqual(2,protect.call_count);cloud_write.assert_called_once()
            self.assertEqual(5,write.call_count)
            self.assertTrue(all(call.args[0].is_relative_to(Path(self.temp.name)) for call in write.call_args_list))
            write.reset_mock();protect.reset_mock();cloud_write.reset_mock()
            adapter.apply(archive,['bot'])
            self.assertEqual(1,write.call_count);self.assertEqual(1,protect.call_count);cloud_write.assert_not_called()
