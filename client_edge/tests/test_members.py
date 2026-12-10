import asyncio
import unittest
from unittest.mock import Mock, patch, AsyncMock
from client_edge.member_watch import MemberWatch
from client_edge.transport import CLOUD_ORIGIN


class MemberTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        watch=MemberWatch.__new__(MemberWatch)
        watch.active='watch1';watch.notify=Mock();watch.task=None;watch.client=Mock()
        watch.client.revision=3
        watch.client.snapshot.return_value={'origin':'https://cloud.test:28443','revision':3}
        watch.client.subscribe.return_value={'ok':True,'data':{'protocol':'kook-members-v1','path':'/client/v1/member-events','ticket':'synthetic-one-use'}}
        return watch

    async def test_ticket_travels_only_in_first_socket_frame(self):
        watch=self.fixture();sent=[];urls=[]
        class Socket:
            close_code=0
            async def send_json(self,value):sent.append(value)
            def __aiter__(self):return self
            async def __anext__(self):
                watch.active=None
                raise StopAsyncIteration
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
        class Session:
            def __init__(self,**kwargs):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def ws_connect(self,url,**kwargs):urls.append(url);return Socket()
        with patch('client_edge.member_watch.aiohttp.ClientSession',Session),patch('client_edge.member_watch.asyncio.sleep',new_callable=AsyncMock),patch('client_edge.member_watch.ssl.create_default_context'):
            await watch._watch('bot1','guild1','channel1','watch1')
        self.assertEqual(urls,['wss://'+CLOUD_ORIGIN.removeprefix('https://')+'/client/v1/member-events'])
        self.assertEqual(sent,[{'protocol':'kook-members-v1','type':'subscribe','ticket':'synthetic-one-use'}])
        self.assertFalse(watch.notify.called)

    async def test_obsolete_replacement_cannot_cancel_new_subscription(self):
        watch=self.fixture();watch.active='new';watch.task=Mock();watch.loop=Mock()
        watch._replace('b','g','c','old')
        watch.task.cancel.assert_not_called();watch.loop.create_task.assert_not_called()

    async def test_failed_ticket_stops_without_list_polling_or_ticket_exposure(self):
        watch=self.fixture();watch.client.subscribe.return_value={'ok':False,'status':403}
        await watch._watch('bot1','guild1','channel1','watch1')
        watch.client.subscribe.assert_called_once()
        self.assertEqual(watch.notify.call_args.args[0]['type'],'error')
        self.assertNotIn('ticket',str(watch.notify.call_args))


if __name__=='__main__':unittest.main()
