import json
from pathlib import Path
import unittest
from unittest.mock import Mock
import requests
from client_edge.transport import CLOUD_AUTH_PROTOCOL, CLOUD_ORIGIN, CloudClient, origin_url


class Jar:
    def __init__(self):self.data={}
    def update(self,data):self.data.update(data)
    def get_dict(self):return self.data


class Response:
    def __init__(self,data,status=200):
        self.data=data;self.status_code=status;self.ok=status<400;self.is_redirect=300<=status<400
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def iter_content(self,_):yield json.dumps(self.data).encode()


class Wire:
    def __init__(self):self.calls=[];self.handler=None;self.jar=Jar()
    def factory(self):
        wire=self
        class Session:
            def __init__(self):self.cookies=Jar()
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def request(self,method,url,**kwargs):
                wire.calls.append((method,url,kwargs,dict(self.cookies.data)))
                result=wire.handler(method,url,kwargs) if wire.handler else Response({'success':True})
                if url.endswith('/login') and result.ok:self.cookies.update({'kook_session':'synthetic-session','kook_csrf':'synthetic-csrf'})
                return result
        return Session()


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.vault=Mock();self.vault.load.return_value=None
        self.wire=Wire();self.client=CloudClient(self.vault,self.wire.factory)
        self.client.cookies={'kook_session':'synthetic-session','kook_csrf':'synthetic-csrf'}
        self.client.user={'id':1,'username':'synthetic','role':'user'}

    def test_origin_boundary(self):
        self.assertEqual(origin_url(CLOUD_ORIGIN),CLOUD_ORIGIN)
        # Synthetic userinfo is constructed to avoid resembling a shipped credential.
        userinfo='https://'+'test-user'+':'+ 'test-pass'+'@'+'cloud.test'
        for bad in ['https://cloud.test',CLOUD_ORIGIN+'/',CLOUD_ORIGIN+':443','http://cloud.test',userinfo,'https://cloud.test/a','https://cloud.test?q=x','file:///x','https://cloud.test/#x','https://cloud.test\\evil']:
            with self.subTest(bad=bad),self.assertRaises(ValueError):origin_url(bad)

    def test_fixed_actions_explicit_bot_no_hosting(self):
        for forbidden in ['settings.save','cloud.pair','local.playlist.current','runtime.logs','netease.account.cookie','../logout']:
            self.assertEqual(self.client.invoke(forbidden,{'bot_id':'bot-1'})['code'],'UNKNOWN_ACTION')
        self.assertFalse(self.wire.calls)
        result=self.client.invoke('channel.list',{'bot_id':'bot-1','query':{'guild_id':'123'}})
        self.assertTrue(result['ok']);self.assertEqual(self.wire.calls[-1][1],CLOUD_ORIGIN+'/api/bots/bot-1/channels')
        self.assertEqual(self.client.invoke('music.search',{'bot_id':'../x'})['code'],'BAD_TARGET')

    def test_writes_have_csrf_fencing_and_unique_operation(self):
        payload={'bot_id':'bot-1','json':{'guild_id':'123','channel_id':'456'},'context':{'service_generation':'g1','connection_epoch':'e1'}}
        self.assertTrue(self.client.invoke('playback.pause',payload)['ok'])
        self.assertTrue(self.client.invoke('playback.pause',payload)['ok'])
        first,second=self.wire.calls[-2:]
        h=first[2]['headers'];self.assertEqual(h['X-CSRF-Token'],'synthetic-csrf')
        self.assertEqual(h['X-Kook-Service-Generation'],'g1');self.assertEqual(h['X-Kook-Connection-Epoch'],'e1')
        self.assertNotEqual(h['Idempotency-Key'],second[2]['headers']['Idempotency-Key'])
        self.assertFalse(first[2]['allow_redirects']);self.assertTrue(first[2]['stream'])
        self.assertEqual(self.client.invoke('playback.pause',{'bot_id':'bot-1'})['code'],'CONTEXT_CHANGED')

    def test_error_separation_no_raw_upstream(self):
        for status,code in [(403,'FORBIDDEN'),(428,'PASSWORD_CHANGE_REQUIRED'),(429,'RATE_LIMITED'),(409,'CONTEXT_CHANGED'),(503,'BOT_UNAVAILABLE')]:
            self.wire.handler=lambda *_,s=status:Response({'success':False,'error':'private-upstream-detail'},s)
            result=self.client.invoke('bot.status',{'bot_id':'b'})
            self.assertEqual(result['code'],code);self.assertNotIn('private-upstream',str(result));self.assertIsNotNone(self.client.user)

    def test_logout_revokes_and_forgets_without_audio_command(self):
        result=self.client.logout();self.assertTrue(result['ok']);self.assertTrue(result['data']['revoked'])
        self.assertEqual([r[1].removeprefix(CLOUD_ORIGIN) for r in self.wire.calls],['/logout'])
        self.assertFalse(self.client.cookies);self.vault.clear.assert_called()

    def test_expiration_clears_session_but_permission_failure_does_not(self):
        self.wire.handler=lambda *_:Response({'success':False},401)
        result=self.client.invoke('bots.list');self.assertEqual(result['code'],'SESSION_EXPIRED');self.assertIsNone(self.client.user)

    def test_login_private_cookie_and_no_password_persistence(self):
        self.wire.handler=lambda *_:Response({'success':True,'clientProtocol':CLOUD_AUTH_PROTOCOL,'user':{'id':2,'username':'test','role':'user','must_change_password':False},'csrfToken':'synthetic-csrf'})
        result=self.client.login({'username':'test','password':'synthetic-password','remember':True})
        self.assertTrue(result['ok']);self.assertNotIn('synthetic-session',str(result));self.assertNotIn('synthetic-csrf',str(result))
        self.vault.save.assert_called_once();self.assertNotIn('synthetic-password',str(self.vault.save.call_args))
        self.assertEqual(self.wire.calls[0][1],CLOUD_ORIGIN+'/login')

    def test_login_cannot_supply_origin_or_auth_provider(self):
        for extra in [{'origin':CLOUD_ORIGIN},{'origin':'https://cloud.test'},{'provider':'other'}]:
            result=self.client.login({'username':'test','password':'synthetic-password',**extra})
            self.assertEqual(result['code'],'BAD_REQUEST')
        self.assertFalse(self.wire.calls)
        with self.assertRaises(AttributeError):self.client.origin='https://cloud.test'

    def test_saved_foreign_origin_never_receives_credentials(self):
        self.vault.load.return_value={'origin':'https://cloud.test','cookies':{'kook_session':'synthetic','kook_csrf':'synthetic'}}
        result=self.client.restore()
        self.assertTrue(result['ok']);self.assertIsNone(result['data']['user']);self.assertFalse(self.wire.calls)
        self.assertEqual(result['data']['origin'],CLOUD_ORIGIN);self.vault.clear.assert_called_once()

    def test_saved_builtin_session_still_restores(self):
        self.vault.load.return_value={'origin':CLOUD_ORIGIN,'cookies':{'kook_session':'synthetic','kook_csrf':'synthetic'}}
        self.wire.handler=lambda *_:Response({'success':True,'user':{'id':2,'username':'test','role':'user','must_change_password':False}})
        result=self.client.restore()
        self.assertEqual(result['data']['user']['id'],2)
        self.assertEqual(self.wire.calls[0][1],CLOUD_ORIGIN+'/api/auth/session')

    def test_login_rejects_incompatible_authentication_protocol(self):
        self.wire.handler=lambda *_:Response({'success':True,'clientProtocol':'other','user':{'id':2}})
        result=self.client.login({'username':'test','password':'synthetic-password'})
        self.assertEqual(result['code'],'PROTOCOL_ERROR');self.assertIsNone(self.client.user)
        self.vault.save.assert_not_called()

    def test_late_response_rejected_after_account_change(self):
        def handler(*_):
            self.client.clear();return Response({'success':True,'bots':[{'bot_id':'old'}]})
        self.wire.handler=handler
        self.assertEqual(self.client.invoke('bots.list')['code'],'STALE_SESSION')

    def test_timeout_no_write_retry(self):
        self.wire.handler=Mock(side_effect=requests.Timeout())
        payload={'bot_id':'b','json':{'channel_id':'c','guild_id':'g'},'context':{'service_generation':'s','connection_epoch':'e'}}
        result=self.client.invoke('playlist.add',payload);self.assertEqual(result['code'],'TIMEOUT');self.assertEqual(len(self.wire.calls),1)

    def test_account_status_cannot_return_cookies(self):
        self.wire.handler=lambda *_:Response({'logged_in':True,'uin':'1','cookie':'synthetic-cookie'})
        result=self.client.invoke('qq.account.status',{'bot_id':'b'});self.assertEqual(result['data'],{'logged_in':True,'uin':'1'})

    def test_member_ticket_requires_full_context(self):
        self.assertFalse(self.client.subscribe('bot','', 'channel')['ok'])
        self.assertTrue(self.client.subscribe('bot','guild','channel')['ok'])
        call=self.wire.calls[-1];self.assertTrue(call[1].endswith('/api/bots/bot/channels/members/subscribe'))
        self.assertEqual(call[2]['json'],{'guild_id':'guild','channel_id':'channel'})


if __name__=='__main__':unittest.main()
