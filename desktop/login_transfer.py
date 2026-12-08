"""Windows-only, user-initiated encrypted transfer. Never returns login values to JS."""
from __future__ import annotations
import base64
import contextlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, fields
from pathlib import Path
from desktop import transfer_crypto as crypto

GROUPS = ('bot','wy','qq','bili','cloud')
FILES = {'wy':('cookie.txt','cookie.json'),'qq':('qq_cookie.txt','qq_credential.json'),'bili':('bili_cookie.txt',)}


def categories(value):
    if not isinstance(value,list) or not value or len(value)>5 or any(not isinstance(v,str) or v not in GROUPS for v in value) or len(set(value))!=len(value):
        raise ValueError('请至少选择一种登录信息，且不能重复')
    return value


def _read(path, limit=512*1024):
    if path.is_symlink() or path.is_junction(): raise ValueError('登录信息文件不能是链接')
    with path.open('rb') as handle: data=handle.read(limit+1)
    if len(data)>limit: raise ValueError('登录信息文件超过大小限制')
    return data


def _write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.is_symlink() or path.is_junction(): raise ValueError('登录信息文件不能是链接')
    temporary=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as handle: handle.write(data);handle.flush();os.fsync(handle.fileno())
        os.replace(temporary,path)
    finally:
        if temporary.exists(): temporary.unlink()


def validate_archive(value):
    from edge.local_settings import validate_bot_token
    from edge.config_store import EdgeConfigStore, EdgeRelayConfig
    from urllib.parse import urlsplit
    if not isinstance(value,dict) or set(value)!={'version','source_bot_id','items'} or type(value['version']) is not int or value['version']!=1:
        raise ValueError('登录备份内容或版本无效')
    bot_id=value['source_bot_id']
    if not isinstance(bot_id,str) or (bot_id and not re.fullmatch(r'[0-9]{1,32}',bot_id)): raise ValueError('备份机器人身份无效')
    items=value['items']
    if not isinstance(items,dict): raise ValueError('登录备份类别无效')
    categories(list(items))
    if any(name in FILES for name in items) and not bot_id: raise ValueError('平台登录信息缺少所属机器人身份')
    result={}
    for name,item in items.items():
        if name=='bot':
            if not isinstance(item,dict) or set(item)!={'token'}: raise ValueError('Bot 登录信息无效')
            result[name]={'token':validate_bot_token(item['token'])}
        elif name in FILES:
            if not isinstance(item,dict) or not item or set(item)-set(FILES[name]): raise ValueError('平台登录文件无效')
            result[name]={}
            for filename,encoded in item.items():
                if not isinstance(encoded,str) or len(encoded)>710000: raise ValueError('平台登录文件过大')
                try: raw=base64.b64decode(encoded,validate=True);text=raw.decode('utf-8')
                except (ValueError,UnicodeError): raise ValueError('平台登录文件编码无效') from None
                if not raw or len(raw)>512*1024 or '\0' in text: raise ValueError('平台登录文件内容无效')
                if filename.endswith('.json'):
                    try: parsed=json.loads(text)
                    except (ValueError,RecursionError): raise ValueError('平台登录文件格式无效') from None
                    if not isinstance(parsed,(dict,list)): raise ValueError('平台登录文件格式无效')
                result[name][filename]=encoded
        else:
            if not isinstance(item,dict) or set(item)!={'config','agent_token'}: raise ValueError('Cloud 连接信息无效')
            config=item['config'];allowed={f.name for f in fields(EdgeRelayConfig)}
            if not isinstance(config,dict) or set(config)!=allowed: raise ValueError('Cloud 连接配置无效')
            if any(type(config[k]) is not bool for k in ('enabled','tls_verify')) or any(type(config[k]) is not int for k in ('port_start','port_end')):
                raise ValueError('Cloud 连接配置类型无效')
            if not isinstance(config['agent_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',config['agent_id']): raise ValueError('Cloud 客户端身份无效')
            validated=EdgeConfigStore._validated(**config)
            origin=urlsplit(validated.cloud_origin)
            if (not validated.tls_verify or validated.path!='/edge/v2/connect' or origin.scheme!='https' or not origin.hostname or origin.hostname!=validated.host or origin.username or origin.password or origin.query or origin.fragment or origin.path not in ('','/')):
                raise ValueError('Cloud 连接需为启用证书校验的 HTTPS / Relay v2 配置')
            token=item['agent_token']
            if not isinstance(token,str) or not 32<=len(token)<=512 or any(c.isspace() for c in token): raise ValueError('Cloud 连接凭据无效')
            result[name]={'config':asdict(validated),'agent_token':token}
    return {'version':1,'source_bot_id':bot_id,'items':result}


class LoginAdapter:
    def __init__(self,root,identity):
        self.root=Path(root).resolve();self.identity=identity

    def settings(self):
        from edge.local_settings import LocalSettingsStore
        return LocalSettingsStore(self.root)

    def _cloud(self):
        from edge.config_store import EdgeConfigStore,EdgeRelayConfig
        path=self.root/'edge_config.db'
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row;row=db.execute('SELECT * FROM edge_settings WHERE id=1').fetchone()
            if not row: raise ValueError('尚未配置 Cloud 连接')
            return asdict(EdgeConfigStore._validated(**{f.name:row[f.name] for f in fields(EdgeRelayConfig)}))

    def snapshot(self,selected):
        from edge.local_settings import _dpapi
        public=self.identity();bot_id=public.get('bot_id','') if public.get('verified') else ''
        result={}
        for name in selected:
            if name=='bot':
                token=self.settings()._read().get('BOT_TOKEN','')
                if not token: raise ValueError('尚未配置 Bot Token')
                result[name]={'token':token}
            elif name in FILES:
                if not bot_id: raise ValueError('导出平台登录信息前，请启动服务并确认机器人身份')
                folder=self.root/'profiles'/bot_id/'Cookie'
                result[name]={filename:base64.b64encode(_read(folder/filename)).decode('ascii') for filename in FILES[name] if (folder/filename).is_file()}
                if not result[name]: raise ValueError('所选音乐平台尚无登录信息')
            else:
                result[name]={'config':self._cloud(),'agent_token':_dpapi(_read(self.root/'edge-agent.dpapi'),protect=False).decode('utf-8').strip()}
        if 'bot' in selected and len(selected)>1 and bot_id:
            from edge.identity import probe_bot_identity
            verified=probe_bot_identity(result['bot']['token'])
            if not verified.get('verified') or verified['bot_id']!=bot_id:
                raise ValueError('机器人配置与运行身份不一致，请重启服务后再导出登录信息')
        return validate_archive({'version':1,'source_bot_id':bot_id,'items':result})

    def _cloud_write(self,config):
        from edge.config_store import EdgeConfigStore
        store=EdgeConfigStore(self.root,database_path=self.root/'edge_config.db')
        store.update(config)

    def apply(self,archive,selected):
        from edge.local_settings import _dpapi
        from edge.identity import probe_bot_identity
        items=archive['items'];needs_profile=any(name in FILES for name in selected)
        target=''
        if needs_profile or ('cloud' in selected and archive['source_bot_id']):
            token=items['bot']['token'] if 'bot' in selected else self.settings()._read().get('BOT_TOKEN','')
            identity=probe_bot_identity(token)
            if not identity.get('verified'): raise ValueError('无法确认目标机器人身份，请检查 Bot Token 和 KOOK 连接')
            target=identity['bot_id']
            if archive['source_bot_id'] and archive['source_bot_id']!=target: raise ValueError('登录信息属于其他机器人，请同时选择导入对应的 Bot Token')
        writes={};old_cloud=None;cloud_written=False
        if 'bot' in selected:
            settings=self.settings();values=settings._read();values['BOT_TOKEN']=items['bot']['token']
            writes[settings.settings_path]=_dpapi(json.dumps(values,ensure_ascii=False).encode('utf-8'),protect=True)
        for name in selected:
            if name in FILES:
                for filename,encoded in items[name].items():
                    writes[self.root/'profiles'/target/'Cookie'/filename]=base64.b64decode(encoded,validate=True)
        if 'cloud' in selected:
            writes[self.root/'edge-agent.dpapi']=_dpapi(items['cloud']['agent_token'].encode('utf-8'),protect=True)
            if (self.root/'edge_config.db').is_file(): old_cloud=self._cloud()
        before={path:_read(path) if path.is_file() else None for path in writes}
        try:
            for path,raw in writes.items(): _write(path,raw)
            if 'cloud' in selected:
                self._cloud_write(items['cloud']['config']);cloud_written=True
        except Exception:
            for path,raw in before.items():
                if raw is None: path.unlink(missing_ok=True)
                else: _write(path,raw)
            if cloud_written and old_cloud is not None: self._cloud_write(old_cloud)
            raise
        return {'imported':selected,'service_restarted':True}


class LoginTransfer:
    def __init__(self,adapter,maintenance):
        self.adapter=adapter;self.maintenance=maintenance;self.pending=None;self.lock=threading.Lock();self.timer=None

    def _clear(self):
        if self.timer: self.timer.cancel();self.timer=None
        self.pending=None

    def _expire(self,handle):
        with self.lock:
            if self.pending and self.pending[0]==handle: self._clear()

    def invoke(self,action,payload,window):
        if os.name!='nt': return {'ok':False,'error':'登录信息导入导出仅支持 Windows 客户端'}
        if not self.lock.acquire(blocking=False): return {'ok':False,'error':'登录信息操作正在进行'}
        try:
            if not isinstance(payload,dict): raise ValueError('登录信息操作参数无效')
            if action in ('export','import.prepare'):
                allowed={'password','categories'} if action=='export' else {'password'}
                if set(payload)!=allowed: raise ValueError('登录信息操作参数无效')
                crypto.password_bytes(payload['password'])
                import webview
                if action=='export':
                    selected=categories(payload['categories'])
                    chosen=window.create_file_dialog(webview.SAVE_DIALOG,save_filename=time.strftime('KookMusic-登录信息-%Y%m%d.kmlogin'),file_types=('加密登录备份 (*.kmlogin)',))
                else:
                    self._clear()
                    chosen=window.create_file_dialog(webview.OPEN_DIALOG,allow_multiple=False,file_types=('加密登录备份 (*.kmlogin)',))
                if not chosen: return {'ok':True,'data':{'cancelled':True}}
                path=Path(chosen[0] if isinstance(chosen,(list,tuple)) else chosen).absolute()
                if path.suffix.lower()!='.kmlogin' or path.is_symlink() or path.is_junction(): raise ValueError('请选择普通 .kmlogin 加密备份文件')
                # Filesystem paths come only from the native dialog, never JS payloads.
                if action=='export':
                    archive=validate_archive(self.adapter.snapshot(selected))
                    if set(archive['items'])!=set(selected): raise ValueError('导出类别与选择不一致，已停止写入')
                    _write(path,crypto.encrypt(json.dumps(archive,ensure_ascii=False,separators=(',',':')).encode('utf-8'),payload['password']))
                    result={'exported':selected}
                else:
                    raw=crypto.decrypt(_read(path,crypto.LIMIT+52),payload['password'])
                    try: archive=validate_archive(json.loads(raw))
                    except (ValueError,RecursionError): raise ValueError('登录备份内容无效') from None
                    handle=uuid.uuid4().hex;self.pending=(handle,time.monotonic(),archive)
                    self.timer=threading.Timer(600,self._expire,args=(handle,));self.timer.daemon=True;self.timer.start()
                    result={'handle':handle,'categories':list(archive['items']),'source_bot_id':archive['source_bot_id']}
            elif action=='import.apply':
                if set(payload)!={'handle','categories','confirmed'} or payload['confirmed'] is not True: raise ValueError('请先确认导入与服务重启')
                selected=categories(payload['categories'])
                if not self.pending or payload['handle']!=self.pending[0] or time.monotonic()-self.pending[1]>600: raise ValueError('导入预览已失效，请重新选择文件')
                archive=self.pending[2]
                if set(selected)-set(archive['items']): raise ValueError('备份中没有所选类别，请调整选择')
                if self.maintenance is None: raise ValueError('当前服务不由此客户端管理，不能安全导入登录信息')
                self._clear()
                result=self.maintenance(lambda:self.adapter.apply(archive,selected))
            elif action=='cancel': self._clear();result={'cancelled':True}
            else: raise ValueError('不支持的登录信息操作')
            return {'ok':True,'data':result}
        except ValueError as exc: return {'ok':False,'error':str(exc)}
        except Exception: return {'ok':False,'error':'登录信息操作失败，请检查备份文件、密码或存储权限'}
        finally: self.lock.release()
