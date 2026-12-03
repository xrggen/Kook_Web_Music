from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import time
import unittest
from unittest import mock

from flask import Flask

from cloud import agent_registry as agents, bot_registry as bots
from cloud.management import register_management
from cloud.relay import AgentConnection, RelayHub
from cloud.runtime_proxy import RuntimeProxy, register_runtime_proxy_routes
from windows import auth


ADMIN = {"id": 1, "role": "admin", "must_change_password": False}
USER = {"id": 2, "role": "user", "must_change_password": False}


class FakeHub:
    def __init__(self):
        self.calls = []
        self.online = True
        self.snapshots = {}

    def bot_status(self, bot_id):
        return {"connected": self.online, "service_ready": self.online,
                "bot_identity_ready": True, "bot_gateway_ready": True,
                "service_generation": "generation-"+bot_id,
                "connection_epoch": "connection-"+bot_id}

    def is_connected(self, agent_id):
        return self.online

    def state_snapshot(self, agent_id):
        return self.snapshots.get(agent_id, {})

    def call(self, agent_id, action, payload, timeout, command_id=None, expected_context=None):
        self.calls.append((agent_id, action, payload, command_id))
        return {"ok": True, "payload": {"status": 200,
            "json": {"success": True, "source": agent_id, "active": {"channel": "connected"}}}}

    def disconnect_bot(self, _bot_id):
        pass

    def status(self): return []
    def all_state(self): return {}


class RegistryFixture(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.connection_patch = mock.patch.object(agents, "_connect", return_value=self.db)
        self.connection_patch.start()
        self.environment_patch = mock.patch.dict(os.environ, {}, clear=True)
        self.environment_patch.start()
        agents.init_registry()
        self.db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT)")
        self.db.executemany("INSERT INTO users VALUES(?,?)", [(1,"synthetic-admin"),(2,"synthetic-user")])
        self.db.commit()

    def tearDown(self):
        self.environment_patch.stop()
        self.connection_patch.stop()
        self.db.close()

    def enroll(self, bot_id="bot-a", agent_id="agent-a", approved=True):
        code=bots.create_pairing_code(1, bot_id if approved else "")["code"]
        return bots.redeem_pairing({"code":code,"agent_id":agent_id,
            "agent_name":agent_id,"bot":{"id":bot_id,"name":bot_id}})


class BotRegistryTests(RegistryFixture):
    def test_pairing_code_is_single_use_and_only_device_hash_is_persisted(self):
        code=bots.create_pairing_code(1,"bot-a")["code"]
        payload={"code":code,"agent_id":"agent-a","bot":{"id":"bot-a"}}
        result=bots.redeem_pairing(payload)
        self.assertTrue(result["approved"])
        self.assertTrue(agents.authenticate("agent-a",result["agent_token"]))
        self.assertNotEqual(result["agent_token"],self.db.execute("SELECT token_hash FROM edge_agents").fetchone()[0])
        with self.assertRaises(ValueError):bots.redeem_pairing(payload)

    def test_unknown_identity_waits_for_approval_and_cannot_steal_binding(self):
        self.enroll()
        pending=self.enroll("bot-a","agent-b",False)
        self.assertFalse(pending["approved"])
        with self.assertRaises(ValueError):bots.approve_binding("bot-a","agent-b")
        self.assertEqual("agent-a",bots.binding("bot-a")["agent_id"])

    def test_same_guild_and_channel_can_belong_to_two_bots(self):
        self.enroll();self.enroll("bot-b","agent-b")
        for bot_id in ("bot-a","bot-b"):
            bots.sync_topology(bot_id,[{"id":"guild"}],{"guild":[{"id":"channel"}]})
            self.assertTrue(bots.resource_exists(bot_id,"guild","channel"))
        self.assertEqual("agent-a",bots.binding("bot-a")["agent_id"])
        self.assertEqual("agent-b",bots.binding("bot-b")["agent_id"])

    def test_wrong_robot_does_not_consume_restricted_pairing_code(self):
        code=bots.create_pairing_code(1,"bot-a")["code"]
        with self.assertRaises(ValueError):
            bots.redeem_pairing({"code":code,"agent_id":"agent-a","bot":{"id":"bot-b"}})
        self.assertTrue(bots.redeem_pairing({"code":code,"agent_id":"agent-a","bot":{"id":"bot-a"}})["approved"])

    def test_same_installation_needs_existing_credential_and_revoked_binding_to_repair(self):
        first=self.enroll()
        code=bots.create_pairing_code(1,"bot-b")["code"]
        payload={"code":code,"agent_id":"agent-a","bot":{"id":"bot-b"}}
        with self.assertRaises(ValueError):bots.redeem_pairing(payload,first["agent_token"])
        bots.revoke_binding("bot-a")
        with self.assertRaises(ValueError):bots.redeem_pairing(payload,"synthetic-wrong-device-proof")
        result=bots.redeem_pairing(payload,first["agent_token"])
        self.assertTrue(result["approved"])
        self.assertIsNone(bots.binding("bot-a"))
        self.assertEqual("agent-a",bots.binding("bot-b")["agent_id"])
        self.assertFalse(agents.authenticate("agent-a",first["agent_token"]))
        self.assertTrue(agents.authenticate("agent-a",result["agent_token"]))

    def test_legacy_global_scope_is_pinned_to_old_bot_not_future_bots(self):
        self.enroll()
        self.db.executescript("""
            CREATE TABLE guilds(id INTEGER PRIMARY KEY,kook_guild_id TEXT);
            CREATE TABLE channels(id INTEGER PRIMARY KEY,kook_channel_id TEXT);
            CREATE TABLE user_scopes(user_id INTEGER,domain TEXT,guild_id INTEGER,channel_id INTEGER);
            INSERT INTO user_scopes VALUES(2,'playback',NULL,NULL);
        """)
        bots.migrate_legacy_scopes("bot-a")
        self.enroll("bot-b","agent-b")
        self.assertEqual(["bot-a"],[r["bot_id"] for r in bots.list_bots(USER)])
        self.assertTrue(bots.scope_allows(USER,"bot-a","anything"))
        self.assertIsNone(bots.member_role(USER,"bot-b"))


class CloudAuthorizationTests(RegistryFixture):
    def setUp(self):
        super().setUp()
        self.enroll();self.enroll("bot-b","agent-b")
        for bot_id in ("bot-a","bot-b"):
            bots.sync_topology(bot_id,[{"id":"guild"}],{"guild":[{"id":"channel"}]})
        bots.set_member("bot-a",{"user_id":2,"role":"operator","scopes":[{}]})
        self.hub=FakeHub();self.app=Flask(__name__);self.app.secret_key="synthetic-test-value"
        self.user=USER
        register_management(self.app,self.hub,auth)
        register_runtime_proxy_routes(self.app,RuntimeProxy(self.hub,auth))
        self.app.add_url_rule("/account","account",lambda:"account")
        with mock.patch.object(auth,"init_database"):
            auth.register_auth(self.app)
        self.session=mock.patch.object(auth,"_load_session",side_effect=lambda _:(self.user,{"id":1}))
        self.csrf=mock.patch.object(auth,"_csrf_valid",return_value=True)
        self.audit=mock.patch.object(auth,"audit")
        self.session.start();self.csrf.start();self.audit.start()
        self.client=self.app.test_client()

    def tearDown(self):
        self.audit.stop();self.csrf.stop();self.session.stop()
        super().tearDown()

    def headers(self,bot_id="bot-a",key="synthetic-idempotency-0001"):
        return {"Idempotency-Key":key,"X-Kook-Service-Generation":"generation-"+bot_id,
            "X-Kook-Connection-Epoch":"connection-"+bot_id}

    def test_member_subscription_tickets_require_target_scope_and_allow_read_only_viewers(self):
        from cloud.member_events import MemberSockets,register_member_events
        self.hub.member_sockets=MemberSockets(self.hub)
        register_member_events(self.app,self.hub,auth)
        import inspect
        if 'server_name' in inspect.signature(self.client.set_cookie).parameters:
            self.client.set_cookie('localhost',auth.SESSION_COOKIE,'synthetic-session')
        else: self.client.set_cookie(auth.SESSION_COOKIE,'synthetic-session')
        with mock.patch.object(self.hub,'bot_status',return_value={'connected':True,'service_ready':True}):
            url='/api/bots/bot-a/channels/members/subscribe'
            self.assertEqual(400,self.client.post(url,json={'guild_id':'guild'}).status_code)
            self.assertEqual(403,self.client.post('/api/bots/bot-b/channels/members/subscribe',json={'guild_id':'guild','channel_id':'channel'}).status_code)
            bots.set_member('bot-a',{'user_id':2,'role':'viewer','scopes':[{'guild_id':'guild','channel_id':'channel'}]})
            result=self.client.post(url,json={'guild_id':'guild','channel_id':'channel'})
            self.assertEqual(200,result.status_code);self.assertEqual('kook-members-v1',result.get_json()['protocol'])
            self.assertEqual([],self.hub.calls)
        self.hub.member_sockets.auth_pool.shutdown(wait=True)

    def test_user_only_lists_granted_bot_and_cannot_search_other_bot(self):
        rows=self.client.get("/api/bots").get_json()["bots"]
        self.assertEqual(["bot-a"],[r["bot_id"] for r in rows])
        self.assertEqual(403,self.client.get("/api/bots/bot-b/search?keyword=test").status_code)
        self.assertEqual(0,len(self.hub.calls))

    def test_missing_bot_never_uses_default_agent(self):
        self.assertEqual(409,self.client.get("/api/search?keyword=test").status_code)
        self.assertEqual([],self.hub.calls)

    def test_channel_members_require_full_authorized_context_before_dispatch(self):
        self.assertEqual(400,self.client.get('/api/bots/bot-a/channels/members?guild_id=guild').status_code)
        self.assertEqual(403,self.client.get('/api/bots/bot-b/channels/members?guild_id=guild&channel_id=channel').status_code)
        self.assertEqual(403,self.client.get('/api/bots/bot-a/channels/members?guild_id=guild&channel_id=foreign').status_code)
        self.assertEqual([],self.hub.calls)
        result=self.client.get('/api/bots/bot-a/channels/members?guild_id=guild&channel_id=channel')
        self.assertEqual(200,result.status_code)
        self.assertEqual(('agent-a','channel.members'),self.hub.calls[-1][:2])
        bots.set_member('bot-a',{'user_id':2,'role':'viewer','scopes':[{'guild_id':'guild','channel_id':'other'}]})
        self.assertEqual(403,self.client.get('/api/bots/bot-a/channels/members?guild_id=guild&channel_id=channel').status_code)

    def test_playlist_requires_complete_target_then_reads_the_selected_bot(self):
        missing=self.client.get('/api/bots/bot-a/playlist/current?channel_id=channel')
        self.assertEqual(400,missing.status_code)
        self.assertEqual([],self.hub.calls)
        result=self.client.get('/api/bots/bot-a/playlist/current?guild_id=guild&channel_id=channel')
        self.assertEqual(200,result.status_code)
        self.assertEqual('agent-a',self.hub.calls[-1][0])
        self.assertEqual('playlist.current',self.hub.calls[-1][1])
        self.assertEqual({'guild_id':'guild','channel_id':'channel'},self.hub.calls[-1][2]['query'])

    def test_same_resource_routes_to_selected_bot_and_repeat_write_is_deduplicated(self):
        body={"guild_id":"guild","channel_id":"channel"}
        for _ in range(2):
            response=self.client.post("/api/bots/bot-a/pause",json=body,headers=self.headers())
            self.assertEqual(200,response.status_code)
        self.assertEqual(1,len(self.hub.calls));self.assertEqual("agent-a",self.hub.calls[0][0])
        self.user=ADMIN
        response=self.client.post("/api/bots/bot-b/pause",json=body,headers=self.headers("bot-b"))
        self.assertEqual(200,response.status_code)
        self.assertEqual("agent-b",self.hub.calls[-1][0])

    def test_stale_context_and_cross_bot_channel_are_rejected(self):
        body={"guild_id":"guild","channel_id":"channel"}
        bad=self.headers();bad["X-Kook-Service-Generation"]="old-service"
        self.assertEqual(409,self.client.post("/api/bots/bot-a/pause",json=body,headers=bad).status_code)
        body["channel_id"]="foreign-channel"
        self.assertEqual(403,self.client.post("/api/bots/bot-a/pause",json=body,headers=self.headers()).status_code)
        self.assertEqual([],self.hub.calls)

    def test_idempotency_key_cannot_be_reused_for_another_action(self):
        body={"guild_id":"guild","channel_id":"channel"}
        self.client.post("/api/bots/bot-a/pause",json=body,headers=self.headers())
        self.assertEqual(409,self.client.post("/api/bots/bot-a/skip",json=body,headers=self.headers()).status_code)
        self.assertEqual(1,len(self.hub.calls))

    def test_channel_scoped_user_cannot_read_another_channel(self):
        bots.sync_topology("bot-a",[{"id":"guild"}],{"guild":[{"id":"channel"},{"id":"other"}]})
        bots.set_member("bot-a",{"user_id":2,"role":"viewer","scopes":[{"guild_id":"guild","channel_id":"channel"}]})
        self.assertEqual(403,self.client.get("/api/bots/bot-a/playlist/current?guild_id=guild&channel_id=other").status_code)
        self.assertEqual(403,self.client.post("/api/bots/bot-a/pause",json={"guild_id":"guild","channel_id":"channel"},headers=self.headers()).status_code)

    def test_manager_pages_and_admin_enrollment_are_separate(self):
        bots.set_member("bot-a",{"user_id":2,"role":"manager","scopes":[]})
        self.assertEqual(200,self.client.get("/account?bot=bot-a").status_code)
        self.assertEqual(403,self.client.get("/account?bot=bot-b").status_code)
        self.assertEqual(403,self.client.post("/api/admin/cloud/pairing-codes",json={}).status_code)

    def test_csrf_is_still_required_for_robot_writes(self):
        self.csrf.stop()
        with mock.patch.object(auth,"_csrf_valid",return_value=False):
            self.assertEqual(403,self.client.post("/api/bots/bot-a/pause",json={"guild_id":"guild","channel_id":"channel"},headers=self.headers()).status_code)

    def test_aggregate_state_remains_global_admin_only(self):
        self.assertEqual(403,self.client.get("/api/edge/state").status_code)
        self.assertEqual(403,self.client.get("/api/edge/status").status_code)
        self.user=ADMIN
        self.assertEqual(200,self.client.get("/api/edge/state").status_code)

    def test_pair_redeem_is_public_but_issuance_requires_authenticated_admin(self):
        code=bots.create_pairing_code(1,"bot-c")["code"]
        self.user=None
        response=self.client.post("/api/edge/pair",json={"code":code,"agent_id":"agent-c","bot":{"id":"bot-c"}})
        self.assertEqual(200,response.status_code)
        self.assertTrue(response.get_json()["approved"])
        self.assertEqual(401,self.client.post("/api/admin/cloud/pairing-codes",json={}).status_code)

    def test_duplicate_or_conflicting_target_parameters_fail_before_dispatch(self):
        self.assertEqual(400,self.client.get("/api/bots/bot-a/channels?guild_id=guild&guild_id=other").status_code)
        self.assertEqual(400,self.client.get("/api/bots/bot-a/search?bot_id=bot-b").status_code)
        self.assertEqual([],self.hub.calls)


class FakeSocket:
    def __init__(self):self.closed=False;self.sent=[];self.close_code=None
    async def close(self,code=1000,message=b""):
        self.closed=True;self.close_code=code
    async def send_str(self,value):self.sent.append(json.loads(value))


class RelayIdentityTests(RegistryFixture):
    def setUp(self):
        super().setUp();self.enroll();self.hub=RelayHub()

    def hello(self,instance="instance-a",generation="service-a"):
        return {"v":2,"type":"hello","payload":{"agent_id":"agent-a","bot_id":"bot-a",
            "bot":{"id":"bot-a","name":"A"},"instance_id":instance,"service_generation":generation,
            "bot_identity_ready":True,"service_ready":True,"bot_gateway_ready":True}}

    def test_hello_establishes_epoch_and_rejects_old_context_events(self):
        socket=FakeSocket();connection=AgentConnection("agent-a",socket,protocol_version=2)
        asyncio.run(self.hub._handle_message(connection,json.dumps(self.hello())))
        self.assertTrue(connection.ready)
        self.assertTrue(socket.sent[0]["payload"]["connection_epoch"])
        message={"v":2,"type":"event","event":"state.full","bot_id":"bot-a",
            "connection_epoch":"old-epoch","service_generation":"service-a","payload":{}}
        asyncio.run(self.hub._handle_message(connection,json.dumps(message)))
        self.assertEqual(4003,socket.close_code)
        self.assertFalse(self.hub.state_snapshot("agent-a").get("full_at"))

    def test_different_instance_cannot_evict_current_device(self):
        first=AgentConnection("agent-a",FakeSocket(),protocol_version=2)
        second=AgentConnection("agent-a",FakeSocket(),protocol_version=2)
        asyncio.run(self.hub._handle_message(first,json.dumps(self.hello())))
        asyncio.run(self.hub._handle_message(second,json.dumps(self.hello("instance-b"))))
        self.assertTrue(first.ready);self.assertFalse(first.ws.closed)
        self.assertFalse(second.ready);self.assertEqual(4009,second.ws.close_code)

    def test_events_before_handshake_and_account_refresh_do_not_fake_fresh_runtime(self):
        connection=AgentConnection("agent-a",FakeSocket(),protocol_version=2)
        asyncio.run(self.hub._handle_message(connection,json.dumps({"v":2,"type":"event","payload":{}})))
        self.assertEqual(4003,connection.ws.close_code)
        self.hub._state["agent-a"]={"bot_id":"bot-a","runtime_at":123,"full":{},"runtime":{}}
        self.hub._apply_event("agent-a","state.account",{}, {"seq":1})
        self.assertEqual(123,self.hub.state_snapshot("agent-a")["runtime_at"])

    def test_dispatch_rechecks_expected_service_context(self):
        conn=AgentConnection("agent-a",FakeSocket(),protocol_version=2)
        asyncio.run(self.hub._handle_message(conn,json.dumps(self.hello())))
        from cloud.relay import EdgeOfflineError
        with self.assertRaises(EdgeOfflineError):
            asyncio.run(self.hub._call_async("agent-a","music.search",{},1,expected_context={"bot_id":"bot-a","service_generation":"old"}))
        self.assertEqual(1,len(conn.ws.sent))  # only hello_ack, no command

    def test_member_events_are_context_bound_and_duplicate_sequences_are_ignored(self):
        conn=AgentConnection('agent-a',FakeSocket(),protocol_version=2)
        hello=self.hello();hello['payload']['capabilities']=['member-events-v1']
        asyncio.run(self.hub._handle_message(conn,json.dumps(hello)))
        notice={'v':2,'type':'event','event':'members.changed','seq':1,'bot_id':'bot-a',
                'connection_epoch':conn.connection_epoch,'service_generation':'service-a',
                'payload':{'channel_id':'channel','revision':2}}
        with mock.patch.object(self.hub.member_sockets,'publish') as publish:
            asyncio.run(self.hub._handle_message(conn,json.dumps(notice)))
            asyncio.run(self.hub._handle_message(conn,json.dumps(notice)))
            self.assertEqual(1,publish.call_count)
            self.assertEqual('bot-a',publish.call_args.args[0])
        self.assertTrue(self.hub.bot_status('bot-a')['member_events_ready'])


if __name__=="__main__":unittest.main()
