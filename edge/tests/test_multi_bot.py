from __future__ import annotations

import asyncio
import collections
import json
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from edge import agent, identity, run
from edge.management import register_edge_management
from flask import Flask
from cloud.relay import AgentConnection, RelayHub
from shared.relay_protocol import new_envelope


class FakeSocket:
    closed = False

    def __init__(self):
        self.messages = []

    async def send_str(self, text):
        self.messages.append(json.loads(text))

    async def close(self, **kwargs):
        self.closed = True


def supervisor():
    value = object.__new__(agent.EdgeAgentSupervisor)
    value._identity = {"verified": True, "bot_id": "1234", "service_generation": "generation-a", "service_ready": True}
    value._connection_epoch = "connection-a"
    value._handshake_ready = True
    value._command_epoch = 1
    value._result_cache = collections.OrderedDict()
    value._result_times = {}
    value._command_fingerprints = {}
    value._command_tasks = {}
    value._background_tasks = set()
    value._target_locks = {}
    value._state_lock = threading.RLock()
    value._status = {}
    value.local = mock.Mock()
    return value


def command(command_id="command-a", **extra):
    return new_envelope("command", v=2, id=command_id, action="playback.pause", bot_id="1234",
                        service_generation="generation-a", connection_epoch="connection-a",
                        deadline=time.time() + 10,
                        payload={"query": {}, "json": {"guild_id": "guild-a", "channel_id": "channel-a"}}, **extra)


class EdgeCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_other_robot_or_generation_cannot_execute(self):
        value, ws = supervisor(), FakeSocket()
        message = command()
        message["bot_id"] = "5678"
        await value._handle_command(ws, message)
        value.local.invoke.assert_not_called()
        self.assertEqual("TARGET_MISMATCH", ws.messages[0]["error"]["code"])

    async def test_concurrent_duplicate_command_executes_only_once(self):
        value, ws = supervisor(), FakeSocket()
        calls = []

        def invoke(action, payload):
            if action == "runtime.identity":
                return {"status": 200, "json": dict(value._identity)}
            calls.append(action)
            time.sleep(.03)
            return {"status": 200, "json": {"success": True}}

        value.local.invoke.side_effect = invoke
        message = command()
        await asyncio.gather(value._handle_command(ws, message), value._handle_command(ws, message))
        self.assertEqual(["playback.pause"], calls)
        self.assertEqual(2, len(ws.messages))
        self.assertTrue(all(item["ok"] for item in ws.messages))

    async def test_deadline_is_checked_after_waiting_for_channel_lock(self):
        value, ws = supervisor(), FakeSocket()
        lock = value._target_locks["1234:channel-a"] = asyncio.Lock()
        await lock.acquire()
        message = command()
        message["deadline"] = time.time() + .02
        task = asyncio.create_task(value._handle_command(ws, message))
        await asyncio.sleep(.04)
        lock.release()
        await task
        value.local.invoke.assert_not_called()
        self.assertEqual("DEADLINE_EXCEEDED", ws.messages[0]["error"]["code"])

    async def test_disconnect_invalidates_waiting_writes(self):
        value, ws = supervisor(), FakeSocket()
        lock = value._target_locks["1234:channel-a"] = asyncio.Lock()
        await lock.acquire()
        task = asyncio.create_task(value._handle_command(ws, command()))
        await asyncio.sleep(.01)
        value._command_epoch += 1
        lock.release()
        await task
        value.local.invoke.assert_not_called()
        self.assertEqual("DEADLINE_EXCEEDED", ws.messages[0]["error"]["code"])

    async def test_command_before_ack_closes_connection(self):
        value, ws = supervisor(), FakeSocket()
        value._handshake_ready = False
        await value._handle_message(ws, json.dumps(command()), mock.Mock())
        self.assertTrue(ws.closed)
        value.local.invoke.assert_not_called()


class IdentityTests(unittest.TestCase):
    def test_user_identity_does_not_accept_non_bot(self):
        self.assertFalse(identity.normalize_identity({"id": "1234", "bot": False})["verified"])
        result = identity.normalize_identity({"id": "1234", "bot": True, "username": "Test Bot", "avatar": "javascript:bad"})
        self.assertTrue(result["verified"])
        self.assertEqual("", result["avatar"])

    def test_runtime_data_is_partitioned_by_verified_bot_without_token_hash(self):
        with mock.patch.dict(os.environ, {"BOT_TOKEN": "synthetic-token-only"}, clear=True), \
                mock.patch("edge.identity.probe_bot_identity", return_value={"verified": True, "bot_id": "1234", "name": "Test"}), \
                mock.patch.object(Path, "mkdir"):
            run._prepare_v3_runtime(Path("C:/synthetic-data-root"))
            self.assertIn("profiles", os.environ["NETEASE_COOKIE_PATH"])
            self.assertIn("1234", os.environ["NETEASE_COOKIE_PATH"])
            self.assertNotIn("synthetic-token-only", os.environ["KOOK_MUSIC_BOT_PUBLIC_IDENTITY"])
            self.assertEqual("1234", json.loads(os.environ["KOOK_MUSIC_BOT_PUBLIC_IDENTITY"])["bot_id"])


class PairingTests(unittest.TestCase):
    def test_pairing_saves_agent_credential_but_never_echoes_it(self):
        app = Flask(__name__)
        edge = mock.Mock()
        edge._invoke_json.return_value = {"verified": True, "bot_id": "1234", "name": "Test Bot", "avatar": ""}
        config = mock.Mock()
        config.get.return_value.agent_id = "edge-synthetic-install"
        config.get.return_value.agent_name = "Synthetic device"
        secret = mock.Mock()
        register_edge_management(app, edge, config, secret, Path("edge"))
        response = mock.Mock(status_code=200, ok=True, content=b"synthetic response")
        response.json.return_value = {"success": True, "bot_id": "1234", "agent_id": "edge-synthetic-install",
                                      "agent_token": "synthetic-agent-credential-for-test", "approved": False,
                                      "binding_status": "pending"}
        with mock.patch("edge.management.requests.Session") as session:
            session.return_value.__enter__.return_value.post.return_value = response
            result = app.test_client().post("/api/admin/edge/pair", json={
                "cloud_url": "https://example.test:28443", "code": "synthetic-code",
            })
        self.assertEqual(200, result.status_code)
        self.assertFalse(result.get_json()["approved"])
        self.assertNotIn("synthetic-agent-credential-for-test", result.get_data(as_text=True))
        secret.write.assert_called_once_with("synthetic-agent-credential-for-test")
        config.update.assert_called_once()
        edge.reload.assert_called_once()

    def test_unverified_bot_cannot_pair(self):
        app = Flask(__name__)
        edge, config, secret = mock.Mock(), mock.Mock(), mock.Mock()
        edge._invoke_json.return_value = {"verified": False}
        register_edge_management(app, edge, config, secret, Path("edge"))
        with mock.patch("edge.management.requests.Session") as session:
            result = app.test_client().post("/api/admin/edge/pair", json={
                "cloud_url": "https://example.test:28443", "code": "synthetic-code",
            })
        self.assertEqual(409, result.status_code)
        session.assert_not_called()
        secret.write.assert_not_called()

    def test_repair_only_sends_existing_credential_to_same_cloud_origin(self):
        for previous_origin, expect_header in (("https://example.test:28443", True), ("https://other.test:28443", False)):
            with self.subTest(previous_origin=previous_origin):
                app = Flask(__name__)
                edge, config, secret = mock.Mock(), mock.Mock(), mock.Mock()
                edge._invoke_json.return_value = {"verified": True, "bot_id": "1234"}
                config.get.return_value = mock.Mock(agent_id="edge-test", agent_name="Test", cloud_origin=previous_origin)
                secret.configured.return_value = True
                secret.read.return_value = "synthetic-existing-device-credential"
                register_edge_management(app, edge, config, secret, Path("edge"))
                response = mock.Mock(status_code=200, ok=True, content=b"synthetic")
                response.json.return_value = {"success": True, "agent_id": "edge-test", "bot_id": "1234",
                                              "agent_token": "synthetic-new-device-credential", "approved": True}
                with mock.patch("edge.management.requests.Session") as session:
                    post = session.return_value.__enter__.return_value.post
                    post.return_value = response
                    result = app.test_client().post("/api/admin/edge/pair", json={
                        "cloud_url": "https://example.test:28443", "code": "synthetic-pairing-code",
                    })
                self.assertEqual(200, result.status_code)
                self.assertEqual(expect_header, "Authorization" in post.call_args.kwargs["headers"])
                self.assertNotIn("synthetic-existing-device-credential", result.get_data(as_text=True))


class RelayIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_real_protocol_handlers_keep_same_channel_bots_isolated(self):
        """Exercise both handlers and their actual v2 envelopes, without I/O."""
        hub = RelayHub()
        executions = []
        clients = []

        async def connect(bot_id, agent_id):
            value = supervisor()
            value._identity["bot_id"] = bot_id
            value._identity["bot_gateway_ready"] = True
            value._handshake_ready = False
            value._connection_epoch = None
            value._seq = 0
            cfg = mock.Mock(agent_id=agent_id)
            cloud_socket, edge_socket = FakeSocket(), FakeSocket()
            connection = AgentConnection(agent_id=agent_id, ws=cloud_socket, protocol_version=2)

            async def to_edge(text):
                cloud_socket.messages.append(json.loads(text))
                await value._handle_message(edge_socket, text, cfg)

            async def to_cloud(text):
                edge_socket.messages.append(json.loads(text))
                await hub._handle_message(connection, text)

            def invoke(action, payload):
                if action == "runtime.identity":
                    return {"status": 200, "json": dict(value._identity)}
                executions.append((bot_id, action))
                return {"status": 200, "json": {"success": True, "bot_id": bot_id}}

            value.local.invoke.side_effect = invoke
            cloud_socket.send_str, edge_socket.send_str = to_edge, to_cloud
            hello = new_envelope("hello", v=2, payload={
                "agent_id": agent_id, "bot_id": bot_id, "bot": {"id": bot_id, "name": "Test Bot"},
                "instance_id": agent_id + "-run", "service_generation": "generation-a",
                "service_ready": True, "bot_identity_ready": True, "bot_gateway_ready": True,
            })
            await hub._handle_message(connection, json.dumps(hello))
            self.assertTrue(value._handshake_ready)
            await value._emit(edge_socket, "state.full", {
                "service_ready": True, "bot_identity_ready": True, "bot_gateway_ready": True,
                "guilds": [{"id": "guild-a"}], "channels": {"guild-a": [{"id": "channel-a"}]},
                "runtime": {"playlists": {"channel-a": {"marker": bot_id}}},
            })
            clients.append(value)

        with mock.patch("cloud.relay.bot_registry.approved_identity", return_value=True), \
                mock.patch("cloud.relay.bot_registry.update_identity"), \
                mock.patch("cloud.relay.bot_registry.sync_topology"), \
                mock.patch("cloud.relay.agent_registry.mark_connected"), \
                mock.patch("cloud.relay.agent_registry.mark_seen"):
            await connect("1234", "agent-a")
            await connect("5678", "agent-b")
            payload = {"query": {}, "json": {"guild_id": "guild-a", "channel_id": "channel-a"}}
            first, second = await asyncio.gather(
                hub._call_async("agent-a", "playback.pause", payload, 2),
                hub._call_async("agent-b", "playback.pause", payload, 2),
            )
            self.assertEqual("1234", first["payload"]["json"]["bot_id"])
            self.assertEqual("5678", second["payload"]["json"]["bot_id"])
            self.assertCountEqual([("1234", "playback.pause"), ("5678", "playback.pause")], executions)
            self.assertEqual("1234", hub.state_snapshot("agent-a")["runtime"]["playlists"]["channel-a"]["marker"])
            self.assertEqual("5678", hub.state_snapshot("agent-b")["runtime"]["playlists"]["channel-a"]["marker"])
            await asyncio.gather(*(task for value in clients for task in list(value._background_tasks)))


if __name__ == "__main__":
    unittest.main()
