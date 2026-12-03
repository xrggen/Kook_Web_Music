"""Cancellable local SSE listener, outside the desktop command request slots."""
import asyncio
import json
import re
import threading
from urllib.parse import urlencode

import aiohttp

ID = re.compile(r'^[A-Za-z0-9_-]{1,128}$')


class MemberWatch:
    def __init__(self, base_url, notify):
        self.base_url, self.notify = base_url, notify
        self.loop = None
        self.thread = None
        self.active = None
        self.task = None
        self.lock = threading.Lock()

    def start(self,guild,channel,watch_id):
        if not all(isinstance(v,str) and ID.fullmatch(v) for v in (guild,channel,watch_id)):
            return {'ok':False,'error':'成员订阅目标无效'}
        with self.lock:
            if self.loop is None:
                self.loop = asyncio.new_event_loop()
                self.thread = threading.Thread(target=self.loop.run_forever,name='desktop-member-events',daemon=True)
                self.thread.start()
            self.active = watch_id
            self.loop.call_soon_threadsafe(self._replace,guild,channel,watch_id)
        return {'ok':True}

    def _replace(self,guild,channel,watch_id):
        if self.task: self.task.cancel()
        self.task = self.loop.create_task(self._watch(guild,channel,watch_id)) if self.active==watch_id else None

    def stop(self,watch_id=None):
        with self.lock:
            if watch_id is not None and watch_id != self.active: return
            self.active = None
            if self.loop and self.task: self.loop.call_soon_threadsafe(self.task.cancel)

    def close(self):
        self.stop()

    async def _watch(self,guild,channel,watch_id):
        attempt = 0
        def emit(kind,**data):
            if self.active==watch_id:
                self.notify({**data,'type':kind,'watch_id':watch_id,'guild_id':guild,'channel_id':channel})
        while self.active==watch_id:
            try:
                timeout = aiohttp.ClientTimeout(total=None,sock_connect=2,sock_read=35)
                async with aiohttp.ClientSession(timeout=timeout,trust_env=False) as session:
                    async with session.get(self.base_url+'/api/channels/members/events?'+urlencode({'guild_id':guild,'channel_id':channel}),allow_redirects=False) as response:
                        if response.status!=200:
                            emit('error');return
                        async for raw in response.content:
                            if len(raw)>4096: raise ValueError('oversized member event')
                            if not raw.startswith(b'data:'): continue
                            data = json.loads(raw[5:])
                            if not isinstance(data,dict) or data.get('guild_id')!=guild or data.get('channel_id')!=channel or data.get('type') not in {'ready','changed','resync'}:
                                raise ValueError('invalid member event')
                            attempt=0
                            emit(data.pop('type'),**data)
            except asyncio.CancelledError: raise
            except (aiohttp.ClientError,asyncio.TimeoutError,ValueError): pass
            emit('unavailable')
            await asyncio.sleep(min(15,2**min(attempt,4)));attempt+=1
