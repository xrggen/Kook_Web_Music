from __future__ import annotations

import asyncio
import copy
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from aiohttp import WSMsgType, web

from shared.relay_protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    ProtocolError,
    action_spec,
    decode_message,
    encode_message,
    new_envelope,
    validate_rpc_payload,
)

from . import agent_registry, bot_registry

LOGGER = logging.getLogger(__name__)


class EdgeOfflineError(RuntimeError):
    pass


class EdgeCommandTimeout(RuntimeError):
    pass


@dataclass
class AgentConnection:
    agent_id: str
    ws: web.WebSocketResponse
    boot_id: str = ""
    version: str = ""
    connected_at: float = field(default_factory=time.time)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    protocol_version: int = 1
    ready: bool = False
    bot_id: str = ""
    instance_id: str = ""
    service_generation: str = ""
    connection_epoch: str = ""
    service_ready: bool = False
    bot_identity_ready: bool = False
    bot_gateway_ready: bool = False
    member_events_ready: bool = False


class RelayHub:
    def __init__(self, host: str = "127.0.0.1", port: int = 18476):
        self.host = host
        self.port = int(port)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._connections: dict[str, AgentConnection] = {}
        self._state: dict[str, dict[str, Any]] = {}
        self._state_lock = threading.RLock()
        self._runner: web.AppRunner | None = None
        from .member_events import MemberSockets
        self.member_sockets = MemberSockets(self)

    def start(self, timeout: float = 10.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        agent_registry.init_registry()
        self._thread = threading.Thread(target=self._thread_main, name="cloud-edge-relay", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("edge relay failed to start")

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
            self._ready.set()
            loop.run_forever()
        except Exception:
            LOGGER.exception("Edge relay stopped unexpectedly")
            self._ready.set()
        finally:
            if self._runner is not None:
                try:
                    loop.run_until_complete(self._runner.cleanup())
                except Exception:
                    LOGGER.exception("Edge relay cleanup failed")
            loop.close()

    async def _serve(self) -> None:
        app = web.Application(client_max_size=MAX_MESSAGE_BYTES)
        app.router.add_get("/edge/v1/connect", self._websocket_handler)
        app.router.add_get("/edge/v2/connect", self._websocket_handler)
        app.router.add_get('/client/v1/member-events', self.member_sockets.handler)
        app.router.add_get("/healthz", self._relay_health)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()
        LOGGER.info("Edge relay listening on ws://%s:%d/edge/v1/connect", self.host, self.port)

    async def _relay_health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "protocol": 2, "supported_protocols": [1,2]})

    @staticmethod
    def _bearer_token(request: web.Request) -> str:
        value = request.headers.get("Authorization", "")
        return value[7:].strip() if value.startswith("Bearer ") else ""

    async def _websocket_handler(self, request: web.Request) -> web.StreamResponse:
        agent_id = request.headers.get("X-Agent-ID", "").strip()
        token = self._bearer_token(request)
        if not agent_registry.authenticate(agent_id, token):
            LOGGER.warning("Rejected edge relay authentication for agent_id=%r", agent_id[:128])
            raise web.HTTPUnauthorized(text="unauthorized")

        ws = web.WebSocketResponse(heartbeat=20.0, receive_timeout=60.0, max_msg_size=MAX_MESSAGE_BYTES, autoping=True)
        await ws.prepare(request)

        connection = AgentConnection(agent_id=agent_id, ws=ws,
            protocol_version=2 if request.path=="/edge/v2/connect" else 1)
        try:
            # An authenticated device is not a ready execution node until its
            # identity and approved Bot binding have completed the handshake.
            first = await asyncio.wait_for(ws.receive(), timeout=15)
            if first.type not in {WSMsgType.TEXT,WSMsgType.BINARY}:
                await ws.close(code=4002,message=b"hello required")
                return ws
            await self._handle_message(connection,first.data)
            if not connection.ready:
                return ws
            async for message in ws:
                if message.type in {WSMsgType.TEXT, WSMsgType.BINARY}:
                    await self._handle_message(connection, message.data)
                elif message.type in {WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR}:
                    break
        except asyncio.TimeoutError:
            await ws.close(code=4002,message=b"relay handshake or receive timeout")
        finally:
            is_current = self._connections.get(agent_id) is connection
            if is_current:
                self._connections.pop(agent_id, None)
                agent_registry.mark_disconnected(agent_id)
                self.member_sockets.publish(connection.bot_id,{'type':'unavailable'})
            for future in list(connection.pending.values()):
                if not future.done():
                    future.set_exception(EdgeOfflineError("edge disconnected"))
            connection.pending.clear()
            LOGGER.info("Edge disconnected: %s", agent_id)
        return ws

    async def _handle_message(self, connection: AgentConnection, raw: str | bytes) -> None:
        try:
            message = decode_message(raw)
        except ProtocolError:
            await connection.ws.close(code=4002, message=b"protocol error")
            return
        if message.get("v") != connection.protocol_version:
            await connection.ws.close(code=4002,message=b"version mismatch")
            return
        message_type = message["type"]

        if message_type == "hello":
            hello_payload = message.get('payload')
            capabilities = hello_payload.get('capabilities') if isinstance(hello_payload,dict) else None
            connection.member_events_ready = isinstance(capabilities,list) and 'member-events-v1' in capabilities
            payload = message.get("payload") or {}
            if not isinstance(payload, dict) or str(payload.get("agent_id", "")) != connection.agent_id:
                await connection.ws.close(code=4003, message=b"agent mismatch")
                return
            if connection.ready:
                await connection.ws.close(code=4002,message=b"duplicate hello")
                return
            if connection.protocol_version==2:
                bot_id=str(payload.get("bot_id", ""))
                bot=payload.get("bot")
                generation=str(payload.get("service_generation", ""))
                instance=str(payload.get("instance_id", ""))
                if (not isinstance(bot,dict) or bot.get("id")!=bot_id or not generation or len(generation)>128
                        or not instance or len(instance)>128 or not payload.get("bot_identity_ready")
                        or not bot_registry.approved_identity(connection.agent_id,bot_id)):
                    await connection.ws.close(code=4003,message=b"binding not approved")
                    return
                connection.bot_id=bot_id
                connection.instance_id=instance
                connection.service_generation=generation
                connection.connection_epoch=secrets.token_urlsafe(18)
                connection.service_ready=payload.get("service_ready") is True
                connection.bot_identity_ready=True
                connection.bot_gateway_ready=payload.get("bot_gateway_ready") is True
                bot_registry.update_identity(bot_id,bot)
            else:
                legacy_id=os.environ.get("CLOUD_LEGACY_BOT_ID", "").strip()
                allowed=(os.environ.get("CLOUD_ALLOW_LEGACY_SINGLE_BOT", "").lower()=="true"
                    and legacy_id and os.environ.get("CLOUD_LEGACY_AGENT_ID", "edge-main")==connection.agent_id
                    and len(bot_registry.list_bots({"role":"admin"}))==1
                    and bot_registry.approved_identity(connection.agent_id,legacy_id))
                if not allowed:
                    await connection.ws.close(code=4003,message=b"legacy migration required")
                    return
                connection.bot_id=legacy_id
                connection.instance_id=str(payload.get("boot_id", ""))[:128]
                connection.service_ready=True
                connection.bot_identity_ready=True
            old=self._connections.get(connection.agent_id)
            if old and not old.ws.closed:
                if old.instance_id!=connection.instance_id:
                    await connection.ws.close(code=4009,message=b"installation already running")
                    return
                await old.ws.close(code=4001,message=b"superseded")
            self._connections[connection.agent_id]=connection
            connection.ready=True
            connection.boot_id = str(payload.get("boot_id", ""))[:128]
            connection.version = str(payload.get("version", ""))[:128]
            with self._state_lock:
                self._state[connection.agent_id] = {
                        "agent_id": connection.agent_id,
                        "bot_id": connection.bot_id,
                        "connection_epoch": connection.connection_epoch,
                        "service_generation": connection.service_generation,
                        "full": {},
                        "runtime": {},
                        "last_event_at": 0,
                        "seq": 0,
                    }
            agent_registry.mark_connected(connection.agent_id,version=connection.version,protocol_version=connection.protocol_version)
            await connection.ws.send_str(encode_message(new_envelope("hello_ack",v=connection.protocol_version,
                payload={"agent_id":connection.agent_id,"bot_id":connection.bot_id,
                    "service_generation":connection.service_generation,"connection_epoch":connection.connection_epoch,
                    "approved":True,"protocol_version":connection.protocol_version,"server_time":time.time()})))
            return

        if (not connection.ready or self._connections.get(connection.agent_id) is not connection
                or not bot_registry.approved_identity(connection.agent_id,connection.bot_id)):
            await connection.ws.close(code=4003,message=b"inactive binding")
            return
        if connection.protocol_version==2 and any(message.get(key)!=getattr(connection,key)
                for key in ("bot_id","service_generation","connection_epoch")):
            await connection.ws.close(code=4003,message=b"stale identity context")
            return
        agent_registry.mark_seen(connection.agent_id)

        if message_type == "heartbeat":
            await connection.ws.send_str(encode_message(new_envelope("heartbeat_ack",v=connection.protocol_version,
                id=message.get("id"),bot_id=connection.bot_id,service_generation=connection.service_generation,
                connection_epoch=connection.connection_epoch,payload={"server_time":time.time()})))
            return

        if message_type == "result":
            command_id = str(message.get("id", ""))
            future = connection.pending.get(command_id)
            if future and not future.done():
                future.set_result(message)
            return

        if message_type == "event":
            event_name = str(message.get("event", ""))
            payload = message.get("payload")
            if isinstance(payload, dict):
                seq=message.get("seq",0)
                if isinstance(seq,bool) or not isinstance(seq,int) or not 0<=seq<=2**53:
                    await connection.ws.close(code=4002,message=b"invalid sequence")
                    return
                if event_name not in {"state.full","state.runtime","state.account","members.changed"}:
                    await connection.ws.close(code=4002,message=b"unsupported event")
                    return
                if event_name=="state.full":
                    guilds=payload.get("guilds",[]);channels=payload.get("channels",{})
                    if (not isinstance(guilds,list) or len(guilds)>1000 or not isinstance(channels,dict)
                            or len(channels)>1000 or any(not isinstance(rows,list) or len(rows)>2000 for rows in channels.values())
                            or not isinstance(payload.get("runtime",{}),dict)):
                        await connection.ws.close(code=4002,message=b"invalid topology")
                        return
                previous_ready = (connection.service_ready,connection.bot_gateway_ready)
                for key in ("service_ready","bot_identity_ready","bot_gateway_ready"):
                    if key in payload:
                        setattr(connection,key,payload[key] is True)
                if event_name == 'members.changed':
                    from .member_events import ID
                    channel = payload.get('channel_id')
                    revision = payload.get('revision')
                    if (set(payload)-{'channel_id','revision'} or seq < 1 or
                            (channel is not None and (not isinstance(channel,str) or not ID.fullmatch(channel))) or
                            type(revision) is not int or not 0<=revision<=2**53):
                        await connection.ws.close(code=4002,message=b'invalid member event'); return
                    if self._apply_event(connection.agent_id,event_name,{},message):
                        self.member_sockets.publish(connection.bot_id,{'type':'changed' if channel else 'resync','channel_id':channel,'revision':revision})
                else:
                    if self._apply_event(connection.agent_id, event_name, payload, message) and previous_ready != (connection.service_ready,connection.bot_gateway_ready):
                        self.member_sockets.publish(connection.bot_id,{'type':'resync'})

    def _apply_event(self, agent_id: str, event_name: str, payload: dict[str, Any], envelope: dict[str, Any]) -> None:
        now = time.time()
        with self._state_lock:
            state = self._state.setdefault(agent_id, {"agent_id": agent_id, "full": {}, "runtime": {}, "last_event_at": now, "seq": 0})
            seq = int(envelope.get("seq") or 0)
            if seq and seq <= int(state.get("seq") or 0):
                return False
            if seq:
                state["seq"] = seq
            state["last_event_at"] = now
            if event_name == "state.full":
                state["full_at"] = now
                state["runtime_at"] = now
                state["full"] = copy.deepcopy(payload)
                state["runtime"] = copy.deepcopy(payload.get("runtime") or {})
                guilds = payload.get("guilds") or []
                if isinstance(guilds, list):
                    bot_registry.sync_topology(state.get("bot_id", ""),guilds,payload.get("channels") or {})
            elif event_name == "state.runtime":
                state["runtime_at"] = now
                state["runtime"] = copy.deepcopy(payload)
            elif event_name == "state.account":
                state["accounts"] = copy.deepcopy(payload)
            return True

    async def _call_async(self, agent_id: str, action: str, payload: dict[str, Any] | None, timeout: float | None, command_id: str | None = None, expected_context: dict | None = None) -> dict[str, Any]:
        import secrets
        spec = action_spec(action)
        connection = self._connections.get(agent_id)
        if connection is None or connection.ws.closed or not connection.ready:
            raise EdgeOfflineError(f"edge {agent_id} is offline")
        cleaned = validate_rpc_payload(payload)
        if not bot_registry.approved_identity(agent_id,connection.bot_id):
            raise EdgeOfflineError("Bot binding was revoked")
        if expected_context and any(expected_context.get(key)!=getattr(connection,key)
                for key in expected_context):
            raise EdgeOfflineError("Bot execution context changed before dispatch")
        if not connection.service_ready or not connection.bot_identity_ready:
            raise EdgeOfflineError("Bot service is not ready")
        if connection.protocol_version==2 and not self.state_snapshot(agent_id).get("full_at"):
            raise EdgeOfflineError("Bot snapshot is not ready")
        if len(connection.pending)>=64:
            raise EdgeOfflineError("Bot command capacity exhausted")
        command_id = command_id or secrets.token_urlsafe(18)
        if command_id in connection.pending:
            raise EdgeOfflineError("duplicate in-flight command")
        effective_timeout = float(timeout if timeout is not None else spec.timeout)
        future = asyncio.get_running_loop().create_future()
        connection.pending[command_id] = future
        try:
            await connection.ws.send_str(encode_message(new_envelope("command",v=connection.protocol_version,
                id=command_id,action=action,deadline=time.time()+effective_timeout,payload=cleaned,
                **({"bot_id":connection.bot_id,"service_generation":connection.service_generation,
                    "connection_epoch":connection.connection_epoch} if connection.protocol_version==2 else {}))))
            try:
                return await asyncio.wait_for(future, timeout=effective_timeout)
            except asyncio.TimeoutError as exc:
                raise EdgeCommandTimeout(f"edge command timed out: {action}") from exc
        finally:
            connection.pending.pop(command_id, None)

    def call(self, agent_id: str, action: str, payload: dict[str, Any] | None = None, timeout: float | None = None, command_id: str | None = None, expected_context: dict | None = None) -> dict[str, Any]:
        if self._loop is None or not self._ready.is_set():
            raise EdgeOfflineError("relay is not ready")
        spec = action_spec(action)
        future = asyncio.run_coroutine_threadsafe(self._call_async(agent_id, action, payload, timeout,command_id,expected_context),self._loop)
        try:
            return future.result(timeout=float(timeout if timeout is not None else spec.timeout) + 2.0)
        except TimeoutError as exc:
            future.cancel()
            raise EdgeCommandTimeout(f"edge command timed out: {action}") from exc

    def is_connected(self, agent_id: str) -> bool:
        connection = self._connections.get(agent_id)
        return bool(connection and connection.ready and not connection.ws.closed)

    def bot_status(self,bot_id: str) -> dict:
        binding=bot_registry.binding(bot_id)
        connection=self._connections.get(binding["agent_id"]) if binding else None
        current=bool(connection and connection.ready and connection.bot_id==bot_id and not connection.ws.closed)
        state=self.state_snapshot(binding["agent_id"]) if binding else {}
        fresh=bool(current and state.get("runtime_at") and time.time()-state["runtime_at"]<=20)
        return {"connected":current,"relay_connected":current,
            "service_ready":bool(current and connection.service_ready),
            "bot_identity_ready":bool(current and connection.bot_identity_ready),
            "bot_gateway_ready":bool(current and connection.bot_gateway_ready),
            "member_events_ready":bool(current and connection.member_events_ready),
            "snapshot_fresh":fresh,"snapshot_at":state.get("runtime_at"),
            "service_generation":connection.service_generation if current else None,
            "connection_epoch":connection.connection_epoch if current else None}

    def disconnect_bot(self,bot_id: str) -> None:
        if self._loop is None:return
        async def close():
            for conn in list(self._connections.values()):
                if conn.bot_id==bot_id: await conn.ws.close(code=4003,message=b"binding revoked")
        asyncio.run_coroutine_threadsafe(close(),self._loop)

    def state_snapshot(self, agent_id: str) -> dict[str, Any]:
        with self._state_lock:
            return copy.deepcopy(self._state.get(agent_id, {}))

    def all_state(self) -> dict[str, Any]:
        with self._state_lock:
            return copy.deepcopy(self._state)

    def status(self) -> list[dict[str, Any]]:
        rows = agent_registry.list_agents()
        for row in rows:
            row["connected"] = self.is_connected(str(row["agent_id"]))
            snapshot = self.state_snapshot(str(row["agent_id"]))
            row["last_event_at"] = snapshot.get("last_event_at")
            row["state_seq"] = snapshot.get("seq", 0)
        return rows

    def agent_for_guild(self, guild_id: str) -> str | None:
        return agent_registry.agent_for_guild(guild_id)
