import copy
import importlib.util
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location('members_under_test', Path(__file__).resolve().parents[1] / 'channel_members.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
MemberDirectory, MembersError = module.MemberDirectory, module.MembersError


class MembersTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.directory = MemberDirectory('synthetic-not-a-real-bot-token', clock=lambda:self.now)
        self.detail = {'id':'voice', 'guild_id':'guild', 'type':2}
        self.users = [{'id':'user', 'username':'Account', 'nickname':'Visible name', 'bot':False,
                       'avatar':'https://img.kookapp.cn/avatars/test.png', 'email':'never-returned', 'roles':[99]}]
        self.api = mock.patch.object(self.directory, '_api', side_effect=lambda path,_: copy.deepcopy(self.detail if path=='channel/view' else self.users))
        self.request = self.api.start(); self.addCleanup(self.api.stop)

    def test_members_are_minimal_and_cache_expires_or_invalidates(self):
        first = self.directory.get('guild','voice')
        self.assertEqual({'id','name','avatar','bot'}, set(first['members'][0]))
        first['members'].clear()
        self.assertEqual(1, self.directory.get('guild','voice')['count'])
        self.assertEqual(2,self.request.call_count)
        self.directory.invalidate('voice'); self.directory.get('guild','voice')
        self.assertEqual(4,self.request.call_count)
        self.now += 5; self.directory.get('guild','voice')
        self.assertEqual(6,self.request.call_count)

    def test_foreign_guild_or_text_channel_never_returns_members(self):
        for detail in [{'guild_id':'foreign','type':2},{'guild_id':'guild','type':1}]:
            self.detail = detail
            with self.assertRaises(MembersError) as raised:self.directory.get('guild','voice')
            self.assertEqual(403,raised.exception.status)
        self.assertTrue(all(call.args[0]=='channel/view' for call in self.request.call_args_list))

    def test_missing_target_and_malformed_results_do_not_become_empty(self):
        for guild,channel in [(None,'voice'),('guild',''),('guild','../path')]:
            with self.assertRaises(MembersError) as raised:self.directory.get(guild,channel)
            self.assertEqual(400,raised.exception.status)
        self.users=[{'id':''}]
        with self.assertRaises(MembersError):self.directory.get('guild','voice')
        self.assertFalse(self.directory._cache)

    def test_avatar_origins_are_restricted_and_markup_stays_plain_text(self):
        self.users=[{'id':'u','nickname':'<img onerror=bad()>','avatar':'https://127.0.0.1/a'},
                    {'id':'b','username':'Bot','avatar':'https://img.kookapp.cn.evil.invalid/a','bot':True}]
        result=self.directory.get('guild','voice')
        self.assertEqual('',result['members'][0]['avatar'])
        self.assertEqual('',result['members'][1]['avatar'])
        self.assertEqual('<img onerror=bad()>',result['members'][0]['name'])
        self.assertTrue(result['members'][1]['bot'])

    def test_concurrent_reads_share_one_fetch(self):
        entered,release=threading.Event(),threading.Event(); results=[]
        original=self.directory._fetch
        def fetch(*args):entered.set();release.wait(3);return original(*args)
        with mock.patch.object(self.directory,'_fetch',side_effect=fetch) as run:
            first=threading.Thread(target=lambda:results.append(self.directory.get('guild','voice')))
            second=threading.Thread(target=lambda:results.append(self.directory.get('guild','voice')))
            first.start();self.assertTrue(entered.wait(3));second.start();release.set()
            first.join(3);second.join(3)
            self.assertEqual(1,run.call_count);self.assertEqual(2,len(results))

    def test_failed_fetch_is_not_cached_as_an_empty_room(self):
        self.request.side_effect=MembersError('MEMBERS_FORBIDDEN','No access',403)
        with self.assertRaises(MembersError):self.directory.get('guild','voice')
        self.assertFalse(self.directory._cache)

    def test_http_adapter_uses_fixed_origin_no_redirects_and_bounded_body(self):
        self.api.stop()
        with mock.patch.object(module.requests,'Session') as factory:
            session=factory.return_value.__enter__.return_value
            response=session.get.return_value.__enter__.return_value
            response.status_code=200
            response.iter_content.return_value=[json.dumps({'code':0,'data':[]}).encode()]
            self.assertEqual([],self.directory._api('channel/user-list',{'channel_id':'voice'}))
            self.assertFalse(session.trust_env)
            self.assertFalse(session.get.call_args.kwargs['allow_redirects'])
            self.assertEqual('https://www.kookapp.cn/api/v3/channel/user-list',session.get.call_args.args[0])
            response.iter_content.return_value=[b'x'*(1024*1024+1)]
            with self.assertRaises(MembersError):self.directory._api('channel/user-list',{})


if __name__=='__main__':unittest.main()
