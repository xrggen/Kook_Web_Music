from __future__ import annotations

import time
import unittest
from unittest import mock

from flask import Flask

from cloud.runtime_proxy import RuntimeProxy, register_runtime_proxy_routes
from cloud.tests.test_multi_bot import RegistryFixture, ADMIN


class FakeHub:
    def __init__(self, connected: bool):
        self.connected = connected
        self.calls = []

    def agent_for_guild(self, _guild_id: str):
        return None

    def is_connected(self, _agent_id: str) -> bool:
        return self.connected

    def state_snapshot(self, _agent_id: str):
        return {
            "last_event_at": time.time(),
            "runtime_at": time.time(),
            "full": {},
            "runtime": {"active": {"guild-1": {}}, "playlists": {"channel-1": {"playlist": []}}},
        }

    def call(self, agent_id: str, action: str, payload: dict, timeout: float, command_id=None, expected_context=None):
        self.calls.append((agent_id, action, payload, timeout))
        return {
            "ok": True,
            "payload": {
                "status": 200,
                "json": {
                    "success": True,
                    "active": {"channel-1": "connected"},
                },
            },
        }

    def bot_status(self, _bot_id):
        return {"connected":self.connected,"service_generation":"gen","connection_epoch":"epoch"}


class FakeAuth:
    @staticmethod
    def current_user(): return ADMIN


def invoke_channel_active(hub: FakeHub):
    app = Flask(__name__)
    proxy = RuntimeProxy(hub, FakeAuth())
    with app.test_request_context("/api/channels/active?guild_id=guild-1"):
        return proxy.invoke("channel.active", "bot-a")


class RuntimeProxyTests(RegistryFixture):
    def setUp(self):
        super().setUp()
        self.enroll()

    def test_single_repeat_route_forwards_channel_context_to_edge(self):
        hub = FakeHub(connected=True)
        app = Flask(__name__)
        register_runtime_proxy_routes(app, RuntimeProxy(hub, FakeAuth()))

        response = app.test_client().post(
            "/api/bots/bot-a/playlist/single-repeat",
            json={"guild_id": "guild-1", "channel_id": "channel-1"},
            headers={"Idempotency-Key":"synthetic-operation-001","X-Kook-Service-Generation":"gen","X-Kook-Connection-Epoch":"epoch"},
        )

        assert response.status_code == 200
        assert response.get_json()["success"] is True
        assert hub.calls[0][1] == "playlist.single_repeat"
        assert hub.calls[0][2]["json"] == {"guild_id": "guild-1", "channel_id": "channel-1"}

    def test_connected_channel_active_bypasses_periodic_snapshot(self):
        hub = FakeHub(connected=True)

        response, status = invoke_channel_active(hub)

        assert status == 200
        assert response.get_json()["active"] == {"channel-1": "connected"}
        assert len(hub.calls) == 1
        assert hub.calls[0][1] == "channel.active"

    def test_connected_playlist_reads_live_even_when_an_empty_snapshot_is_fresh(self):
        hub = FakeHub(connected=True)
        hub.call = mock.Mock(return_value={"ok": True, "payload": {"status": 200, "json": {
            "success": True, "playlist": [{"name": "Actual song", "playing": True}]}}})
        app = Flask(__name__)
        with app.test_request_context('/api/playlist/current?guild_id=guild-1&channel_id=channel-1'):
            response, status = RuntimeProxy(hub, FakeAuth()).invoke('playlist.current', 'bot-a')
        self.assertEqual(200, status)
        self.assertEqual('Actual song', response.get_json()['playlist'][0]['name'])
        self.assertEqual('playlist.current', hub.call.call_args.args[1])

    def test_disconnected_playlist_retains_an_explicitly_stale_snapshot(self):
        hub = FakeHub(connected=False)
        app = Flask(__name__)
        with app.test_request_context('/api/playlist/current?guild_id=guild-1&channel_id=channel-1'):
            response, status = RuntimeProxy(hub, FakeAuth()).invoke('playlist.current', 'bot-a')
        self.assertEqual(200, status)
        self.assertEqual([], response.get_json()['playlist'])
        self.assertTrue(response.get_json()['edge_stale'])
        self.assertEqual([], hub.calls)


    def test_disconnected_channel_active_keeps_cached_offline_fallback(self):
        hub = FakeHub(connected=False)

        response, status = invoke_channel_active(hub)

        assert status == 200
        body=response.get_json()
        assert {key:body[key] for key in ("success","active","edge_stale")} == {
            "success": True,
            "active": {},
            "edge_stale": True,
        }
        assert hub.calls == []
