"""Typed HTTPS Cloud client. Cookies and CSRF never cross the renderer bridge."""
from __future__ import annotations
import json
import re
import threading
import uuid
from urllib.parse import urlsplit
import requests
from shared.relay_protocol import action_spec, validate_rpc_payload

DEFAULT_ORIGIN = 'https://music.12306.gd.cn:28443'
ID = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
ALLOWED = frozenset({'guild.list','channel.list','channel.active','channel.members','music.search',
    'playlist.current','playlist.add','playlist.import','playlist.clear','playlist.remove','playlist.promote',
    'playlist.repeat','playlist.single_repeat','playback.join','playback.leave','playback.pause',
    'playback.resume','playback.skip','playback.stop','playback.seek',
    'netease.account.status','netease.account.playlists','qq.account.status','qq.account.playlists',
    'bili.account.status','bili.account.playlists'})
ERRORS = {401: ('SESSION_EXPIRED','登录已失效，请重新登录'),403: ('FORBIDDEN','没有操作此资源的权限'),
    428: ('PASSWORD_CHANGE_REQUIRED','请先修改初始密码'),429: ('RATE_LIMITED','请求较多，请稍后重试'),
    409: ('CONTEXT_CHANGED','机器人连接已变化，请刷新后重新操作'),
    503: ('BOT_UNAVAILABLE','机器人执行节点暂不可用')}


def origin_url(value):
    if not isinstance(value, str) or len(value)>512 or any(ord(c)<32 or c==' ' for c in value.strip()): raise ValueError('Cloud 地址无效')
    parsed = urlsplit(value.strip())
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or
            parsed.path not in ('','/') or parsed.query or parsed.fragment or '%' in parsed.netloc or '\\' in value):
        raise ValueError('请输入完整 HTTPS Cloud 地址，不含路径或登录信息')
    port = parsed.port
    host = parsed.hostname.encode('idna').decode('ascii').lower()
    if ':' in host: host = '['+host+']'
    return 'https://'+host+(':'+str(port) if port and port!=443 else '')


def fail(code, error, status=0):
    return {'ok':False,'code':code,'error':error,'status':status}


class CloudClient:
    def __init__(self, vault, session_factory=requests.Session):
        self.vault, self.factory = vault, session_factory
        self.lock = threading.RLock()
        self.auth_lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(6)
        self.origin = DEFAULT_ORIGIN
        self.cookies = {}
        self.user = None
        self.remember = False
        self.revision = 0

    def snapshot(self):
        with self.lock:
            return {'origin':self.origin,'user':dict(self.user) if self.user else None,
                    'remember':self.remember,'revision':self.revision}

    def clear(self):
        with self.lock:
            self.revision += 1; self.cookies = {}; self.user = None; self.remember = False
            self.vault.clear()

    def _http(self, method, path, *, body=None, query=None, headers=None, timeout=25,
              snapshot=None, origin=None, cookies=None):
        with self.lock:
            version = self.revision if snapshot is None else snapshot
            site, jar = origin or self.origin, dict(self.cookies if cookies is None else cookies)
        if not self.slots.acquire(timeout=1): return fail('BUSY','正在处理其他请求，请稍后再试'), {}, version
        try:
            with self.factory() as session:
                session.trust_env = False
                session.cookies.update(jar)
                supplied = {'Accept':'application/json','Content-Type':'application/json',
                            'X-CSRF-Token':jar.get('kook_csrf',''), **(headers or {})}
                with session.request(method,site+path,json=body,params=query,headers=supplied,
                                     timeout=(5,timeout),allow_redirects=False,stream=True) as response:
                    raw = bytearray()
                    for chunk in response.iter_content(65536):
                        raw.extend(chunk)
                        if len(raw)>4*1024*1024: raise ValueError('Oversized response')
                    if response.is_redirect: return fail('PROTOCOL_ERROR','Cloud 返回了重定向，请检查地址'), {}, version
                    try: data = json.loads(raw)
                    except (ValueError,UnicodeError): return fail('PROTOCOL_ERROR','Cloud 响应格式不兼容，请检查地址和服务版本'), {}, version
                    if not isinstance(data,dict): raise ValueError('Invalid response')
                    if not response.ok or data.get('success') is False:
                        code,message = ERRORS.get(response.status_code,('REQUEST_FAILED','操作未完成，请检查输入后重试'))
                        # Do not forward arbitrary upstream errors/HTML/URLs to the renderer.
                        if response.status_code==400: message='输入无效，请检查歌曲、频道或表单'
                        return fail(code,message,response.status_code), {}, version
                    received = {k:v for k,v in session.cookies.get_dict().items() if k in {'kook_session','kook_csrf'}}
                    return {'ok':True,'data':data}, received, version
        except requests.exceptions.SSLError:
            return fail('TLS_ERROR','Cloud 证书校验失败，请检查地址或联系管理员'), {}, version
        except requests.Timeout:
            return fail('TIMEOUT','请求超时；写操作可能已执行，请刷新状态确认后再操作'), {}, version
        except (requests.RequestException,ValueError,TypeError,RecursionError):
            return fail('CLOUD_UNREACHABLE','无法连接 Cloud，请检查网络和 HTTPS 地址'), {}, version
        finally: self.slots.release()

    def _call(self, method,path,**kwargs):
        result,_,revision = self._http(method,path,**kwargs)
        with self.lock:
            if revision != self.revision: return fail('STALE_SESSION','账号已切换，请重新操作')
            if result.get('status')==401:
                self.clear()
        return result

    def login(self, payload):
        if not isinstance(payload,dict): return fail('BAD_REQUEST','登录参数无效')
        try:
            site = origin_url(payload.get('origin',''))
            username,password = payload.get('username'),payload.get('password')
            if not isinstance(username,str) or not 1<=len(username)<=128 or not isinstance(password,str) or not 1<=len(password)<=1024:
                raise ValueError('请填写账号与密码')
            if type(payload.get('remember',False)) is not bool: raise ValueError('登录参数无效')
        except ValueError as exc: return fail('BAD_REQUEST',str(exc))
        with self.auth_lock:
            self.clear()
            with self.lock: self.origin=site; revision=self.revision
            result,jar,_ = self._http('POST','/login',body={'username':username,'password':password},origin=site,cookies={})
            if not result['ok']:
                if result.get('status') in (400,401,403): return fail('LOGIN_FAILED','账号或密码错误，或账号已停用',result['status'])
                return result
            data=result['data']; user=data.get('user')
            if not isinstance(user,dict) or not user.get('id') or not jar.get('kook_session') or not jar.get('kook_csrf'):
                return fail('PROTOCOL_ERROR','Cloud 登录协议不兼容')
            with self.lock:
                if self.revision!=revision: return fail('STALE_SESSION','登录已取消')
                self.cookies=jar; self.user=self._user(user); self.remember=payload.get('remember',False)
                if self.remember:
                    try: self.vault.save(site,jar)
                    except (OSError,ValueError):
                        self.remember=False
                        return {'ok':True,'data':{**self.snapshot(),'notice':'登录成功，但无法保存登录状态'}}
                return {'ok':True,'data':self.snapshot()}

    @staticmethod
    def _user(user):
        return {key:user.get(key) for key in ('id','username','role','must_change_password')}

    def restore(self):
        try: saved=self.vault.load()
        except (OSError,ValueError,KeyError): return {'ok':True,'data':self.snapshot()}
        if saved:
            try:
                site=origin_url(saved['origin']); jar=saved['cookies']
                if not isinstance(jar,dict) or set(jar)!={'kook_session','kook_csrf'} or not all(isinstance(v,str) and 0<len(v)<4096 for v in jar.values()): raise ValueError()
                with self.lock: self.origin=site; self.cookies=jar; self.remember=True
                result=self.session()
                if not result['ok'] and result.get('status')!=401:
                    return {**result,'data':self.snapshot()}
            except (ValueError,KeyError): self.clear()
        return {'ok':True,'data':self.snapshot()}

    def session(self):
        revision=self.revision
        result=self._call('GET','/api/auth/session')
        if result['ok']:
            with self.lock:
                if revision!=self.revision:return fail('STALE_SESSION','账号已变化')
                self.user=self._user(result['data'].get('user',{}))
            return {'ok':True,'data':self.snapshot()}
        return result

    def logout(self):
        with self.auth_lock:
            result=self._call('POST','/logout',body={}) if self.cookies else {'ok':True}
            self.clear()
            return {'ok':True,'data':{'revoked':bool(result['ok']),'notice':'' if result['ok'] else '本机已退出；Cloud 会话未能即时撤销，将按服务端策略过期'}}

    def change_password(self,payload):
        if not isinstance(payload,dict) or set(payload)!={'current_password','new_password','confirm_password'} or not all(isinstance(v,str) and 1<=len(v)<=1024 for v in payload.values()):
            return fail('BAD_REQUEST','密码表单无效')
        with self.auth_lock:
            result,jar,revision=self._http('POST','/change-password',body=payload)
            with self.lock:
                if revision!=self.revision:return fail('STALE_SESSION','账号已变化')
                if result['ok']:
                    if not jar.get('kook_session'): return fail('PROTOCOL_ERROR','密码修改响应不兼容')
                    self.cookies=jar; self.user=self._user(result['data'].get('user',{}));self.revision+=1
                    if self.remember:
                        try:self.vault.save(self.origin,jar)
                        except (OSError,ValueError):
                            self.remember=False
                            return {'ok':True,'data':{**self.snapshot(),'notice':'密码已修改，但无法保存登录状态'}}
                    return {'ok':True,'data':self.snapshot()}
            return result

    def invoke(self,action,payload=None):
        payload={} if payload is None else payload
        if not isinstance(payload,dict):return fail('BAD_REQUEST','操作参数无效')
        if action=='bots.list': return self._call('GET','/api/bots')
        bot=payload.get('bot_id')
        if not isinstance(bot,str) or not ID.fullmatch(bot):return fail('BAD_TARGET','请先选择机器人')
        if action=='bot.status':return self._call('GET',f'/api/bots/{bot}/status')
        if action not in ALLOWED:return fail('UNKNOWN_ACTION','纯云控客户端不支持此操作')
        try:
            cleaned=validate_rpc_payload(payload)
            spec=action_spec(action)
            headers={}
            if spec.method!='GET':
                ctx=payload.get('context')
                if not isinstance(ctx,dict) or not all(isinstance(ctx.get(k),str) and 0<len(ctx[k])<=128 for k in ('service_generation','connection_epoch')):
                    return fail('CONTEXT_CHANGED','请先刷新机器人连接状态')
                headers={'X-Kook-Service-Generation':ctx['service_generation'],
                         'X-Kook-Connection-Epoch':ctx['connection_epoch'],'Idempotency-Key':uuid.uuid4().hex}
            result=self._call(spec.method,f'/api/bots/{bot}'+spec.path[4:],query=cleaned['query'],
                              body=cleaned['json'] if spec.method!='GET' else None,headers=headers,timeout=spec.timeout+5)
            if result['ok'] and action.endswith('account.status'):
                d=result['data']
                if action.startswith('netease'):
                    profile=(d.get('data') or {}).get('profile') or {}
                    result['data']={'data':{'profile':{k:profile[k] for k in ('userId','nickname') if k in profile}}}
                else: result['data']={k:d[k] for k in ('logged_in','uin','uid','uname') if k in d}
            return result
        except (ValueError,TypeError):return fail('BAD_REQUEST','操作参数无效')

    def subscribe(self,bot,guild,channel):
        if not all(isinstance(v,str) and ID.fullmatch(v) for v in (bot,guild,channel)):
            return fail('BAD_TARGET','成员目标无效')
        return self._call('POST',f'/api/bots/{bot}/channels/members/subscribe',body={'guild_id':guild,'channel_id':channel})
