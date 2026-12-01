from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from flask import jsonify, request

from shared.relay_protocol import HTTP_ROUTE_ACTIONS, action_spec
from .relay import EdgeCommandTimeout, EdgeOfflineError
from . import bot_registry


@dataclass
class Operation:
    signature: str
    created: float = field(default_factory=time.monotonic)
    ready: threading.Event = field(default_factory=threading.Event)
    response: tuple | None = None


class RuntimeProxy:
    def __init__(self, hub, auth_module):
        self.hub = hub
        self.auth = auth_module
        self.cache_max_age = max(2.0, float(os.environ.get("CLOUD_STATE_CACHE_MAX_AGE", "20")))
        self._operations = {}
        self._operations_lock = threading.Lock()

    def _legacy_bot(self):
        bot_id = os.environ.get("CLOUD_LEGACY_BOT_ID", "").strip()
        if os.environ.get("CLOUD_ALLOW_LEGACY_SINGLE_BOT", "").lower() != "true" or not bot_id:
            return None
        rows = bot_registry.list_bots({"role": "admin"})
        if len(rows) != 1 or rows[0]["bot_id"] != bot_id:
            return None
        return bot_id

    @staticmethod
    def _query_payload():
        result = {}
        for key in request.args:
            values = request.args.getlist(key)
            result[key] = values if len(values) > 1 else values[0]
        return result

    @staticmethod
    def _json_payload():
        if request.method in {"GET", "HEAD"}:
            return {}
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else {}

    @staticmethod
    def _error(code, message, status):
        return {"success": False, "code": code, "error": message}, status

    def _filtered(self, bot_id, action, body):
        user = self.auth.current_user()
        result = dict(body)
        if action == "guild.list" and isinstance(result.get("guilds"), list):
            result["guilds"] = [v for v in result["guilds"] if isinstance(v, dict)
                and bot_registry.visible_guild(user, bot_id, str(v.get("id", "")))]
        guild = str(request.args.get("guild_id") or "")
        if action in {"channel.list", "channel.active"}:
            if isinstance(result.get("channels"), list):
                result["channels"] = [v for v in result["channels"] if isinstance(v, dict)
                    and bot_registry.scope_allows(user, bot_id, guild, str(v.get("id", "")))]
            if isinstance(result.get("active"), dict):
                result["active"] = {cid: v for cid, v in result["active"].items()
                    if bot_registry.scope_allows(user, bot_id, guild, cid)}
        return result

    def _cache_response(self, agent_id, action):
        connected = self.hub.is_connected(agent_id)
        # Playback reads must reflect a completed write immediately. A periodic
        # snapshot can still contain the empty queue from before an add/join.
        if action in {"channel.active", "playlist.current"} and connected:
            return None
        state = self.hub.state_snapshot(agent_id)
        if not state:
            return None
        stamp = state.get("runtime_at") if action in {"channel.active", "playlist.current"} else state.get("full_at")
        if not stamp:
            return None
        age = time.time() - stamp
        if age > self.cache_max_age and connected:
            return None
        full = state.get("full") or {}
        runtime = state.get("runtime") or {}
        value = None
        if action == "guild.list" and isinstance(full.get("guilds"), list):
            value = {"guilds": full["guilds"]}
        elif action == "channel.list":
            items = (full.get("channels") or {}).get(str(request.args.get("guild_id", "")))
            if isinstance(items, list): value = {"channels": items}
        elif action == "channel.active":
            items = (runtime.get("active") or {}).get(str(request.args.get("guild_id", "")))
            if isinstance(items, dict): value = {"active": items}
        elif action == "playlist.current":
            items = (runtime.get("playlists") or {}).get(str(request.args.get("channel_id", "")))
            if isinstance(items, dict): value = dict(items)
        if value is not None:
            return {**value, "success": True, "edge_stale": not connected or age > self.cache_max_age, "snapshot_at": stamp}
        return None

    def _live(self, bot_id, agent_id, action, payload, command_id=None, state=None):
        if not self.hub.is_connected(agent_id):
            return self._error("EDGE_OFFLINE", "所选机器人执行节点离线", 503)
        spec = action_spec(action)
        try:
            context={"bot_id":bot_id}
            if state is not None:
                context.update({"service_generation":state["service_generation"],"connection_epoch":state["connection_epoch"]})
            result = self.hub.call(agent_id, action, payload, timeout=spec.timeout, command_id=command_id,expected_context=context)
        except EdgeOfflineError:
            return self._error("EDGE_OFFLINE", "所选机器人服务不可用", 503)
        except EdgeCommandTimeout:
            return self._error("EDGE_TIMEOUT", "操作结果待确认，请刷新原机器人状态，避免重复提交", 504)
        if not result.get("ok"):
            error = result.get("error") or {}
            return self._error(str(error.get("code") or "EDGE_ERROR"), str(error.get("message") or "机器人执行失败"), 502)
        edge = result.get("payload") or {}
        status = int(edge.get("status") or 502)
        body = edge.get("json")
        if not isinstance(body, dict):
            return self._error("EDGE_INVALID_RESPONSE", "机器人返回无效响应", 502)
        return body, status

    def invoke(self, action, bot_id=None):
        bot_id = bot_id or self._legacy_bot()
        if not bot_id:
            body, status = self._error("BOT_SELECTION_REQUIRED", "请选择机器人后执行此操作", 409)
            return jsonify(body), status
        binding = bot_registry.binding(bot_id)
        if not binding:
            body, status = self._error("BOT_UNBOUND", "所选机器人尚未绑定获准客户端", 503)
            return jsonify(body), status
        spec = action_spec(action)
        agent_id = binding["agent_id"]
        payload = {"query": self._query_payload(), "json": self._json_payload()}
        if spec.method == "GET":
            cached = self._cache_response(agent_id, action)
            body, status = (cached, 200) if cached is not None else self._live(bot_id, agent_id, action, payload)
            return jsonify(self._filtered(bot_id, action, body)), status

        state = self.hub.bot_status(bot_id)
        if (request.headers.get("X-Kook-Service-Generation") != state.get("service_generation")
                or request.headers.get("X-Kook-Connection-Epoch") != state.get("connection_epoch")
                or not state.get("connected")):
            body, status = self._error("BOT_CONTEXT_CHANGED", "机器人连接已变化，请刷新状态后重新操作", 409)
            return jsonify(body), status
        key = request.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key):
            body, status = self._error("IDEMPOTENCY_KEY_REQUIRED", "写操作缺少有效请求标识", 400)
            return jsonify(body), status
        actor = self.auth.current_user()["id"]
        operation_key = (actor, bot_id, state["connection_epoch"], state["service_generation"], key)
        signature = hashlib.sha256(json.dumps([action, payload], sort_keys=True,
            separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        owner = False
        with self._operations_lock:
            now = time.monotonic()
            self._operations = {k: v for k, v in self._operations.items()
                if not v.ready.is_set() or now-v.created < 600}
            operation = self._operations.get(operation_key)
            if operation and operation.signature != signature:
                body, status = self._error("IDEMPOTENCY_CONFLICT", "请求标识已用于另一操作", 409)
                return jsonify(body), status
            if operation is None:
                if len(self._operations) >= 4096 or sum(1 for k, v in self._operations.items()
                        if k[1] == bot_id and not v.ready.is_set()) >= 64:
                    body, status = self._error("BOT_BUSY", "机器人操作队列已满，请稍后再试", 429)
                    return jsonify(body), status
                operation = Operation(signature)
                self._operations[operation_key] = operation
                owner = True
        if owner:
            try:
                operation.response = self._live(bot_id, agent_id, action, payload, command_id=secrets.token_urlsafe(24),state=state)
            except Exception:
                operation.response = self._error("OUTCOME_UNKNOWN", "操作结果待确认，请刷新状态", 502)
            finally:
                operation.ready.set()
        elif not operation.ready.wait(spec.timeout+2):
            body, status = self._error("OUTCOME_UNKNOWN", "操作尚在执行，请刷新原机器人状态", 504)
            return jsonify(body), status
        body, status = operation.response
        return jsonify(body), status


def register_runtime_proxy_routes(app, proxy):
    for (method, path), action in HTTP_ROUTE_ACTIONS.items():
        def handler(bot_id=None, _action=action):
            return proxy.invoke(_action, bot_id)
        app.add_url_rule(path, "edge_proxy_"+action.replace(".", "_"), handler, methods=[method])
        app.add_url_rule("/api/bots/<bot_id>"+path[4:], "bot_proxy_"+action.replace(".", "_"), handler, methods=[method])

    @app.get("/api/edge/status")
    def edge_status():
        return jsonify(success=True, agents=proxy.hub.status())

    @app.get("/api/edge/state")
    def edge_state():
        return jsonify(success=True, agents=proxy.hub.all_state())
