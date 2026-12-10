"""Packaged native shell; no HTTP listener, hosted pages, Bot or Service imports."""
import json
import threading
from pathlib import Path
from desktop.window_controls import WindowControls
from desktop.update_state import UpdateStore
from .build_info import APP_VERSION, PROJECT_ID, PRODUCT_NAME
from .storage import Vault, atomic_write
from .transport import CloudClient
from .member_watch import MemberWatch


class Bridge(WindowControls):
    def __init__(self,root):
        super().__init__()
        self._root=Path(root)
        self._client=CloudClient(Vault(root))
        self._members=MemberWatch(self._client,self._notice)
        self._prefs=self._root/'preferences.json'
        self._update_store=UpdateStore(self._root/'updates',PROJECT_ID)
        self._lock=threading.Lock()

    def _notice(self,notice):
        if self._allowed():
            try:self._window.evaluate_js('window.dispatchEvent(new CustomEvent("kook-members-event",{detail:'+json.dumps(notice,ensure_ascii=True)+'}))')
            except Exception:pass  # Closed native view; never log member names or tickets.

    def auth(self,action,payload=None):
        if not self._allowed():return {'ok':False}
        if action in {'login','logout','change_password'}:self._members.stop()
        try:
            if action=='restore':return self._client.restore()
            if action=='login':return self._client.login(payload)
            if action=='session':return self._client.session()
            if action=='logout':return self._client.logout()
            if action=='change_password':return self._client.change_password(payload)
        except (OSError,ValueError):return {'ok':False,'error':'无法保存客户端登录状态，请检查数据目录权限'}
        return {'ok':False,'error':'不支持的账号操作'}

    def request(self,action,payload=None):
        return self._client.invoke(action,payload) if self._allowed() else {'ok':False}

    def members_watch(self,bot,guild,channel,watch_id):
        return self._members.start(bot,guild,channel,watch_id) if self._allowed() else {'ok':False}

    def members_unwatch(self,watch_id):
        if self._allowed():self._members.stop(watch_id)

    def preferences(self,value=None):
        if not self._allowed():return {'theme':'light'}
        with self._lock:
            try:
                data=json.loads(self._prefs.read_text(encoding='utf-8')) if self._prefs.is_file() else {}
                if not isinstance(data,dict):data={}
            except (ValueError,OSError):data={}
            if value is not None:
                if not isinstance(value,dict) or set(value)!={'theme'} or value['theme'] not in ('light','dark','system'):return {'theme':'light'}
                data={'theme':value['theme']};atomic_write(self._prefs,json.dumps(data).encode())
            return {'theme':data.get('theme','light')}

    def favorites(self,action,payload=None):
        if not self._allowed():return {'ok':False}
        payload=payload or {}
        if not isinstance(payload,dict):return {'ok':False}
        if action=='list':return self._client._call('GET','/api/me/favorites',query=payload)
        if action=='add':return self._client._call('POST','/api/me/favorites',body=payload)
        if action=='remove':
            import re
            identifier=payload.get('id','')
            if isinstance(identifier,str) and re.fullmatch('[a-f0-9]{32}',identifier):
                return self._client._call('DELETE','/api/me/favorites/'+identifier,body={})
        return {'ok':False,'error':'不支持的收藏操作'}

    def updates(self,action,payload=None):
        if not self._allowed():return {'ok':False}
        with self._lock:
            try:
                data=self._update_store.load()
                if action=='subscription':
                    if not isinstance(payload,dict) or (payload.get('channel'),payload.get('opt_in')) not in [('stable',False),('beta',True)]:raise ValueError()
                    data={**data,'channel':payload['channel'],'opt_in':payload['opt_in']};self._update_store.save(data)
                elif action!='status':return {'ok':False,'code':'OTA_NOT_CONFIGURED','error':'更新服务尚未接入，请手动升级绿色版'}
                return {'ok':True,'data':{'state':'unconfigured','project_id':PROJECT_ID,'current_version':APP_VERSION,
                    'channel':data['channel'],'prerelease_opt_in':data['opt_in'],'can_check':False,'can_download':False,'can_install':False}}
            except Exception:return {'ok':False,'code':'OTA_STATE_INVALID','error':'本地更新状态需要检查'}

    def close(self):
        # Deliberately no playback command / logout: remote audio survives this view.
        self._members.close()


def renderer_html():
    root=Path(__file__).resolve().parent.parent
    ui=root/'client_edge'/'ui'
    shared=root/'windows'/'static'
    model=(root/'wechat-miniapp'/'utils'/'mobile-model.js').read_text(encoding='utf-8')
    values={'CSS':(root/'desktop'/'ui'/'app.css').read_text(encoding='utf-8')+(shared/'css'/'channel-picker.css').read_text(encoding='utf-8')+(shared/'css'/'favorites.css').read_text(encoding='utf-8')+(ui/'app.css').read_text(encoding='utf-8'),
            'MODEL':'(function(){const module={exports:{}};'+model+';window.KookModel=module.exports;})();',
            'CLOCK':(root/'desktop'/'ui'/'playback-clock.js').read_text(encoding='utf-8'),
            'PICKER':(shared/'js'/'channel-picker.js').read_text(encoding='utf-8'),
            'FAVORITES':(shared/'js'/'favorites.js').read_text(encoding='utf-8'),
            'JS':(ui/'icons.js').read_text(encoding='utf-8')+(ui/'app.js').read_text(encoding='utf-8')}
    html=(ui/'index.html').read_text(encoding='utf-8')
    for key,value in values.items():html=html.replace('/*CLIENT_'+key+'*/',value)
    return html


def run_window(root):
    import webview
    from desktop.native_frame import configure_native_frame
    bridge=Bridge(root)
    webview.settings.update({'ALLOW_FILE_URLS':False,'ALLOW_DOWNLOADS':False,
        'OPEN_EXTERNAL_LINKS_IN_BROWSER':False,'DRAG_REGION_DIRECT_TARGET_ONLY':False})
    window=webview.create_window(PRODUCT_NAME,html=renderer_html(),js_api=bridge,width=1280,height=820,
        min_size=(1040,640),frameless=True,resizable=True,easy_drag=False,shadow=False,background_color='#f5f6fa')
    bridge._window=window
    window.events.before_show+=configure_native_frame
    window.events.closed+=bridge.close
    def state(maximized):
        bridge._maximized=maximized
        window.evaluate_js('document.documentElement.dataset.windowMaximized='+('"true"' if maximized else '"false"'))
    window.events.maximized+=lambda:state(True)
    window.events.restored+=lambda:state(False)
    webview.start(gui='edgechromium',private_mode=True,debug=False)
