"""Typed local IPC for the desktop renderer; never exposes server HTML."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import requests
from shared.relay_protocol import action_spec, validate_rpc_payload


EXTRA = {
    'settings.get': ('GET', '/api/admin/edge/local-settings'),
    'settings.save': ('PATCH', '/api/admin/edge/local-settings'),
    'cloud.config': ('GET', '/api/admin/edge/config'),
    'cloud.save': ('PATCH', '/api/admin/edge/config'),
    'cloud.status': ('GET', '/api/admin/edge/status'),
    'cloud.pair': ('POST', '/api/admin/edge/pair'),
    'cloud.reconnect': ('POST', '/api/admin/edge/reconnect'),
}
LOCAL_ACTIONS = {
    'local.playlist.current': ('GET', '/api/local/playback'),
    'local.audio.devices': ('GET', '/api/local/devices'),
    **{'local.' + name: ('POST', '/api/local/playback/' + route) for name, route in {
        'playlist.add': 'add', 'playlist.import': 'import', 'playlist.clear': 'clear',
        'playlist.remove': 'remove', 'playlist.promote': 'promote',
        'playlist.repeat': 'repeat', 'playlist.single_repeat': 'single_repeat',
        'playback.pause': 'pause', 'playback.resume': 'resume', 'playback.stop': 'stop',
        'playback.skip': 'skip', 'playback.seek': 'seek', 'audio.volume': 'volume',
        'audio.mute': 'mute', 'audio.device': 'device',
    }.items()},
}
PUBLIC_ACTIONS = frozenset({
    'runtime.identity', 'runtime.stats',
    'guild.list', 'channel.list', 'channel.active', 'channel.members', 'music.search',
    'playback.join', 'playback.leave', 'playback.pause', 'playback.resume', 'playback.skip',
    'playback.stop', 'playback.seek', 'playlist.current', 'playlist.add', 'playlist.import',
    'playlist.repeat', 'playlist.single_repeat', 'playlist.clear', 'playlist.remove', 'playlist.promote',
    'netease.account.status', 'netease.account.playlists', 'netease.account.logout',
    'qq.account.status', 'qq.account.playlists', 'qq.account.logout',
    'bili.account.status', 'bili.account.playlists', 'bili.account.logout',
})


class DesktopService:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip('/')
        self._slots = threading.BoundedSemaphore(8)
        self._qr = {}
        self._qr_lock = threading.Lock()
        self._qr_generation = 0

    def invoke(self, action: str, payload=None, *, internal=False) -> dict:
        if not isinstance(action, str):
            return {'ok': False, 'error': '操作名称无效', 'code': 'UNKNOWN_ACTION'}
        if not internal and action not in PUBLIC_ACTIONS and action not in EXTRA and action not in LOCAL_ACTIONS:
            return {'ok': False, 'error': '客户端不支持此操作', 'code': 'UNKNOWN_ACTION'}
        try:
            cleaned = validate_rpc_payload(payload or {})
            if action in EXTRA or action in LOCAL_ACTIONS:
                method, path = (EXTRA | LOCAL_ACTIONS)[action]
                timeout = 90 if action == 'local.playlist.import' else 20
            else:
                spec = action_spec(action)
                method, path, timeout = spec.method, spec.path, spec.timeout
            if not self._slots.acquire(timeout=1):
                return {'ok': False, 'error': '服务正在处理其他操作，请稍后再试', 'code': 'BUSY'}
            try:
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.request(method, self.base_url + path, params=cleaned['query'],
                                               json=cleaned['json'] if method != 'GET' else None,
                                               timeout=(2, timeout), allow_redirects=False)
                    if len(response.content) > 4 * 1024 * 1024:
                        raise ValueError('oversized response')
                    data = response.json()
                    if not isinstance(data, dict):
                        raise ValueError('invalid response')
                    if not response.ok or data.get('success') is False:
                        if action == 'channel.members':
                            message = {403: '无权读取该频道成员', 404: '频道不存在或不可访问',
                                       429: '读取过于频繁，请稍后重试', 503: '机器人离线或尚未配置'}.get(response.status_code, '暂时无法读取频道成员')
                            return {'ok': False, 'error': message, 'code': 'MEMBERS_UNAVAILABLE', 'status': response.status_code}
                        return {'ok': False, 'error': '操作未完成，请检查服务或配置后重试',
                                'code': 'SERVICE_ERROR', 'status': response.status_code}
                    if not internal and action == 'netease.account.status':
                        source = data.get('data') or {}
                        profile, account = source.get('profile') or {}, source.get('account') or {}
                        data = {'data': {'profile': {k: profile[k] for k in ('userId', 'nickname') if k in profile},
                                         'account': {'id': account.get('id')}}}
                    elif not internal and action in {'qq.account.status', 'bili.account.status'}:
                        data = {k: data[k] for k in ('logged_in', 'uin', 'uid', 'uname') if k in data}
                    return {'ok': True, 'data': data}
            finally:
                self._slots.release()
        except (requests.RequestException, ValueError, TypeError):
            return {'ok': False, 'error': '播放服务暂时不可用，请重新连接或重启服务', 'code': 'SERVICE_UNAVAILABLE'}

    def qr_create(self, platform: str) -> dict:
        prefixes = {'wy': 'netease', 'qq': 'qq', 'bili': 'bili'}
        if platform not in prefixes:
            return {'ok': False, 'error': '请选择音乐平台'}
        self.qr_cancel()
        with self._qr_lock:
            generation = self._qr_generation
        prefix = prefixes[platform] + '.account.'
        if platform == 'wy':
            key = self.invoke(prefix + 'qr_key', internal=True)
            if not key.get('ok'):
                return key
            fields = {'key': key['data'].get('data', {}).get('unikey')}
        else:
            fields = {}
        created = self.invoke(prefix + 'qr_create', {'json': fields}, internal=True)
        if not created.get('ok'):
            return created
        body = created['data']
        if platform == 'wy':
            image = body.get('data', {}).get('qrimg', '')
        else:
            image = body.get('qrcode', '')
            fields = {'ptqrtoken': body.get('ptqrtoken'), 'qrsig': body.get('qrsig')} if platform == 'qq' else {'qrcode_key': body.get('qrcode_key')}
        if not isinstance(image, str) or len(image) > 1500000 or not fields or any(v is None for v in fields.values()):
            return {'ok': False, 'error': '二维码暂不可用，请重试'}
        with self._qr_lock:
            if generation != self._qr_generation:
                return {'ok': False, 'error': '二维码已取消'}
            self._qr[platform] = (fields, time.monotonic())
        return {'ok': True, 'data': {'image': image}}

    def qr_poll(self, platform: str) -> dict:
        with self._qr_lock:
            pending = self._qr.get(platform)
        if not pending or time.monotonic() - pending[1] > 180:
            return {'ok': True, 'data': {'status': 'expired'}}
        prefix = {'wy': 'netease', 'qq': 'qq', 'bili': 'bili'}[platform] + '.account.'
        result = self.invoke(prefix + 'qr_check', {'json': pending[0]}, internal=True)
        if not result.get('ok'):
            return result
        with self._qr_lock:
            if self._qr.get(platform) is not pending:
                return {'ok': False, 'error': '二维码已取消'}
        body = result['data']
        status = {800: 'expired', 801: 'waiting', 802: 'scanned', 803: 'success'}.get(body.get('code')) if platform == 'wy' else body.get('status')
        if status == 'success' and platform == 'wy':
            cookie = body.get('cookie')
            if not isinstance(cookie, str) or not cookie:
                return {'ok': False, 'error': '登录状态未确认，请刷新'}
            saved = self.invoke(prefix + 'cookie', {'json': {'cookie': cookie}}, internal=True)
            if not saved.get('ok'):
                return saved
        if status in {'success', 'expired'}:
            self.qr_cancel()
        return {'ok': True, 'data': {'status': status or 'waiting'}}

    def qr_cancel(self):
        with self._qr_lock:
            self._qr.clear()
            self._qr_generation += 1


def preferences_get(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(value, dict) and value.get('theme') in {'light', 'dark', 'system'}:
            return {'theme': value['theme']}
    except (OSError, ValueError):
        pass
    return {'theme': 'light'}


def preferences_save(path: Path, value: dict) -> bool:
    if not isinstance(value, dict) or set(value) != {'theme'} or value['theme'] not in {'light', 'dark', 'system'}:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value), encoding='utf-8')
    temporary.replace(path)
    return True
