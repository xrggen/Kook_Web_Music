import asyncio
import queue
import unittest
from unittest import mock
from types import SimpleNamespace

from aiohttp import web,WSMsgType
from aiohttp.test_utils import TestClient,TestServer
from flask import Flask

from shared.member_events import NoticeBus
from cloud.member_events import MemberSockets,PROTOCOL,PATH


class NoticeTests(unittest.TestCase):
    def test_no_subscribers_never_queries_and_unrelated_channels_do_not_notify(self):
        bus=NoticeBus();bus.publish('other',channel_id='other')
        sub=bus.subscribe('voice');self.assertEqual('ready',sub.get(0)['type'])
        bus.publish('other',channel_id='other')
        with self.assertRaises(queue.Empty):sub.get(0)
        bus.publish('voice',channel_id='voice');self.assertEqual('changed',sub.get(0)['type'])
        sub.close();self.assertEqual(0,len(bus.subscribers));self.assertIsNone(sub.get(0))

    def test_bursts_are_bounded_and_cross_channel_overflow_requests_resync(self):
        bus=NoticeBus(capacity=1);sub=bus.subscribe();sub.get(0)
        with self.assertRaises(ValueError):bus.subscribe()
        for i in range(1000):bus.publish(str(i),channel_id=str(i))
        notice=sub.get(0);self.assertEqual('resync',notice['type']);self.assertIsNone(notice['channel_id'])
        self.assertEqual(1000,notice['revision']);self.assertEqual(0,sub.queue.qsize());sub.close()


class MemberSocketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.allowed=True
        self.hub=SimpleNamespace(bot_status=lambda _:{'connected':True,'service_ready':True,'bot_gateway_ready':True,'member_events_ready':True,'service_generation':'service','connection_epoch':'epoch'})
        self.manager=MemberSockets(self.hub)
        auth=SimpleNamespace(_load_session=lambda _ : ({'id':1,'role':'user'} if self.allowed else None,{}))
        self.manager.configure(Flask(__name__),auth)
        self.patches=[mock.patch('cloud.member_events.bots.'+name,return_value=True) for name in ('member_role','resource_exists','scope_allows')]
        for patch in self.patches:patch.start()
        app=web.Application();app.router.add_get(PATH,self.manager.handler)
        self.client=TestClient(TestServer(app));await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close();self.manager.auth_pool.shutdown(wait=True)
        for patch in self.patches:patch.stop()

    def ticket(self,bot='bot',channel='channel'):
        return self.manager.issue({'id':1},'synthetic-session',bot,'guild',channel)

    async def open(self,ticket):
        socket=await self.client.ws_connect(PATH)
        await socket.send_json({'type':'subscribe','protocol':PROTOCOL,'ticket':ticket})
        return socket

    async def test_ticket_is_single_use_and_events_are_target_scoped(self):
        ticket=self.ticket();socket=await self.open(ticket)
        ready=await socket.receive_json(timeout=2);self.assertEqual('ready',ready['type']);self.assertEqual('channel',ready['channel_id'])
        self.manager.publish('other',{'type':'changed','channel_id':'channel','revision':1})
        self.manager.publish('bot',{'type':'changed','channel_id':'other','revision':2})
        self.manager.publish('bot',{'type':'changed','channel_id':'channel','revision':3})
        change=await socket.receive_json(timeout=2);self.assertEqual(3,change['revision']);self.assertEqual('changed',change['type'])
        second=await self.open(ticket);await second.receive(timeout=2);self.assertEqual(4003,second.close_code)
        await socket.close()

    async def test_revocation_closes_before_a_change_is_delivered(self):
        socket=await self.open(self.ticket());await socket.receive_json(timeout=2)
        self.allowed=False;self.manager.publish('bot',{'type':'changed','channel_id':'channel','revision':1})
        message=await socket.receive(timeout=2);self.assertEqual(WSMsgType.CLOSE,message.type);self.assertEqual(4003,message.data)

    async def test_credentials_in_query_are_rejected_and_tickets_expire(self):
        response=await self.client.get(PATH+'?ticket=synthetic');self.assertEqual(400,response.status)
        ticket=self.ticket();self.manager.tickets[ticket]['expires']=0
        self.assertIsNone(self.manager.consume(ticket))
        for value in ('../bad','bad?query',''):
            with self.assertRaises(ValueError):self.ticket(channel=value)

