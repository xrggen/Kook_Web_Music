"""One-use authenticated member-event sockets; no member lists or polling."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import re
import secrets
import threading
import time

from aiohttp import WSMsgType, web
from flask import jsonify, request
from . import bot_registry as bots

PROTOCOL = 'kook-members-v1'
PATH = '/client/v1/member-events'
ID = re.compile(r'^[A-Za-z0-9_-]{1,128}$')


class MemberSockets:
    def __init__(self, hub):
        self.hub = hub
        self.app = self.auth = None
        self.lock = threading.Lock()
        self.tickets = {}
        self.listeners = {}
        self.connections = 0
        self.auth_pool = ThreadPoolExecutor(max_workers=2,thread_name_prefix='members-auth')

    def configure(self, app, auth):
        self.app, self.auth = app, auth

    def issue(self, user, sid, bot, guild, channel):
        if not sid or not all(isinstance(v,str) and ID.fullmatch(v) for v in (bot,guild,channel)):
            raise ValueError('invalid member target')
        now = time.monotonic()
        with self.lock:
            self.tickets = {key:value for key,value in self.tickets.items() if value['expires'] > now}
            if len(self.tickets) >= 128 or sum(v['actor']==user['id'] for v in self.tickets.values()) >= 4:
                raise ValueError('member ticket capacity reached')
            ticket = secrets.token_urlsafe(32)
            self.tickets[ticket] = {'actor':user['id'],'sid':sid,'bot_id':bot,'guild_id':guild,'channel_id':channel,'expires':now+30}
        return ticket

    def consume(self, ticket):
        with self.lock: target = self.tickets.pop(ticket,None) if isinstance(ticket,str) else None
        return target if target and target['expires'] > time.monotonic() else None

    def authorized(self, target):
        with self.app.app_context():
            user, _ = self.auth._load_session(target['sid'])
            bot,guild,channel = (target[key] for key in ('bot_id','guild_id','channel_id'))
            return bool(user and user['id']==target['actor'] and not user.get('must_change_password')
                        and bots.member_role(user,bot) and bots.resource_exists(bot,guild,channel)
                        and bots.scope_allows(user,bot,guild,channel))

    def publish(self, bot_id, notice):
        # Called on the Relay event loop. Coalesce, never wait for a viewer.
        channel = notice.get('channel_id')
        for queue,target in tuple(self.listeners.values()):
            if target['bot_id'] != bot_id or channel is not None and target['channel_id'] != channel: continue
            if queue.full():
                try: queue.get_nowait()
                except asyncio.QueueEmpty: pass
            queue.put_nowait(notice)

    async def handler(self, request):
        if self.app is None or self.connections>=32:
            return web.Response(status=503)
        # No credentials in URL, cookies or access logs on this socket endpoint.
        if request.query_string: return web.Response(status=400)
        ws = web.WebSocketResponse(max_msg_size=4096,heartbeat=15)
        self.connections += 1
        key = secrets.token_hex(12)
        try:
            await ws.prepare(request)
            raw = await ws.receive(timeout=5)
            message = json.loads(raw.data) if raw.type==WSMsgType.TEXT else {}
            target = self.consume(message.get('ticket')) if isinstance(message,dict) and message.get('type')=='subscribe' and message.get('protocol')==PROTOCOL else None
            if not target or sum(item[1]['actor']==target['actor'] for item in self.listeners.values())>=2:
                await ws.close(code=4003,message=b'member authorization required'); return ws
            loop = asyncio.get_running_loop()
            if not await loop.run_in_executor(self.auth_pool,self.authorized,target):
                await ws.close(code=4003,message=b'member access denied'); return ws
            if sum(item[1]['actor']==target['actor'] for item in self.listeners.values())>=2:
                await ws.close(code=4003,message=b'member connection capacity reached'); return ws
            queue = asyncio.Queue(maxsize=1)
            self.listeners[key] = (queue,target)
            await ws.send_json(self.frame(target,{'type':'ready'}))

            async def changes():
                try:
                    while not ws.closed:
                        try: notice = await asyncio.wait_for(queue.get(),15)
                        except asyncio.TimeoutError: notice = None
                        if not await loop.run_in_executor(self.auth_pool,self.authorized,target):
                            await ws.close(code=4003,message=b'member access revoked'); return
                        if notice is not None: await ws.send_json(self.frame(target,notice))
                except Exception: await ws.close(code=1011,message=b'member event unavailable')
            task = asyncio.create_task(changes())
            try:
                async for _ in ws: pass
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
        except (ValueError,TypeError,asyncio.TimeoutError,ConnectionError):
            await ws.close(code=4002,message=b'invalid member subscription')
        finally:
            self.listeners.pop(key,None)
            self.connections -= 1
        return ws

    def frame(self,target,notice):
        status = self.hub.bot_status(target['bot_id'])
        ready = status.get('connected') and status.get('service_ready') and status.get('bot_gateway_ready') and status.get('member_events_ready')
        return {'protocol':PROTOCOL,'type':notice.get('type','changed') if ready else 'unavailable',
                **{k:target[k] for k in ('bot_id','guild_id','channel_id')},
                'service_generation':status.get('service_generation'), 'connection_epoch':status.get('connection_epoch'),
                'revision':notice.get('revision',0)}


def register_member_events(app,hub,auth):
    sockets = hub.member_sockets
    sockets.configure(app,auth)

    @app.post('/api/bots/<bot_id>/channels/members/subscribe')
    def subscribe(bot_id):
        guild,channel = auth._request_resource_ids()
        state = hub.bot_status(bot_id)
        if not state.get('connected') or not state.get('service_ready'):
            return jsonify(success=False,code='EDGE_OFFLINE',error='机器人执行节点离线'),503
        try: ticket = sockets.issue(auth.current_user(),request.cookies.get(auth.SESSION_COOKIE),bot_id,guild,channel)
        except ValueError: return jsonify(success=False,code='MEMBERS_BUSY',error='成员订阅繁忙，请稍后重试'),429
        return jsonify(success=True,protocol=PROTOCOL,ticket=ticket,path=PATH),200,{'Cache-Control':'no-store'}
