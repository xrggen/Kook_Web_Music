"""Cloud member notices over one authenticated socket, never member polling."""
import asyncio
import json
import ssl
import threading
import aiohttp
from .transport import CLOUD_ORIGIN, ID


class MemberWatch:
    def __init__(self, client, notify):
        self.client,self.notify=client,notify
        self.loop=asyncio.new_event_loop()
        self.thread=threading.Thread(target=self.loop.run_forever,name='client-member-events',daemon=True)
        self.thread.start()
        self.active=None
        self.task=None

    def start(self,bot,guild,channel,watch_id):
        if not all(isinstance(v,str) and ID.fullmatch(v) for v in (bot,guild,channel,watch_id)):
            return {'ok':False,'error':'成员订阅目标无效'}
        self.active=watch_id
        self.loop.call_soon_threadsafe(self._replace,bot,guild,channel,watch_id)
        return {'ok':True}

    def _replace(self,*args):
        if self.active!=args[-1]:return
        if self.task:self.task.cancel()
        self.task=self.loop.create_task(self._watch(*args))

    def stop(self,watch_id=None):
        if watch_id is not None and watch_id!=self.active:return
        self.active=None
        if self.task:self.loop.call_soon_threadsafe(self.task.cancel)

    def close(self):
        self.stop()
        async def drain():
            if self.task:
                self.task.cancel()
                await asyncio.gather(self.task,return_exceptions=True)
        try:asyncio.run_coroutine_threadsafe(drain(),self.loop).result(timeout=3)
        except (TimeoutError,RuntimeError):pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=2)

    async def _watch(self,bot,guild,channel,watch_id):
        snapshot=self.client.snapshot()
        def emit(kind,**data):
            if self.active==watch_id and self.client.revision==snapshot['revision']:
                self.notify({**data,'type':kind,'watch_id':watch_id,'bot_id':bot,'guild_id':guild,'channel_id':channel})
        attempt=0
        while self.active==watch_id and self.client.revision==snapshot['revision']:
            try:
                result=await asyncio.to_thread(self.client.subscribe,bot,guild,channel)
                if not result['ok']:emit('error');return
                data=result['data']
                if data.get('protocol')!='kook-members-v1' or data.get('path')!='/client/v1/member-events':
                    emit('error');return
                url='wss://'+CLOUD_ORIGIN.removeprefix('https://')+data['path']
                timeout=aiohttp.ClientTimeout(total=None,sock_connect=5)
                async with aiohttp.ClientSession(timeout=timeout,trust_env=False) as session:
                    async with session.ws_connect(url,ssl=ssl.create_default_context(),heartbeat=15,max_msg_size=4096) as ws:
                        await ws.send_json({'protocol':'kook-members-v1','type':'subscribe','ticket':data['ticket']})
                        async for raw in ws:
                            if raw.type!=aiohttp.WSMsgType.TEXT:continue
                            notice=json.loads(raw.data)
                            if (not isinstance(notice,dict) or any(notice.get(k)!=v for k,v in
                                (('protocol','kook-members-v1'),('bot_id',bot),('guild_id',guild),('channel_id',channel)))
                                or notice.get('type') not in {'ready','changed','resync','unavailable'}):
                                raise ValueError('Invalid member notice')
                            kind=notice.pop('type');emit(kind,**notice);attempt=0
                        if ws.close_code==4003:emit('error');return
            except asyncio.CancelledError:return
            except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,KeyError):pass
            emit('unavailable')
            await asyncio.sleep(min(15,2**min(attempt,4)));attempt+=1
