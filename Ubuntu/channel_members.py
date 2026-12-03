"""Bounded, short-lived voice membership snapshots. No payload/credential logs."""
from __future__ import annotations

import copy
import json
import re
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

import requests
from shared.member_events import SERVICE_MEMBERS

IDENTIFIER = re.compile(r'^[A-Za-z0-9_-]{1,128}$')


class MembersError(Exception):
    def __init__(self, code, message, status=502):
        self.code, self.message, self.status = code, message, status


class MemberDirectory:
    def __init__(self, token, clock=time.monotonic):
        self._token, self._clock = token, clock
        self._lock = threading.RLock()
        self._cache, self._flights = OrderedDict(), {}
        self._slots = threading.BoundedSemaphore(4)
        self._generation = 0

    def invalidate(self, channel=None):
        with self._lock:
            self._generation += 1
            for key in list(self._cache):
                if channel is None or key[1] == channel:
                    self._cache.pop(key, None)

    def _api(self, path, query):
        if not self._token:
            raise MembersError('BOT_UNAVAILABLE', '机器人尚未配置', 503)
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.get('https://www.kookapp.cn/api/v3/' + path, params=query,
                                 headers={'Authorization': 'Bot ' + self._token},
                                 timeout=(2, 4), allow_redirects=False, stream=True) as response:
                    if response.status_code in {401, 403}:
                        raise MembersError('MEMBERS_FORBIDDEN', '机器人无权读取该频道成员', 403)
                    if response.status_code == 404:
                        raise MembersError('CHANNEL_NOT_FOUND', '频道不存在或不可访问', 404)
                    if response.status_code == 429:
                        raise MembersError('MEMBERS_RATE_LIMITED', '读取过于频繁，请稍后重试', 429)
                    if response.status_code != 200:
                        raise MembersError('MEMBERS_UNAVAILABLE', '暂时无法读取频道成员')
                    body = bytearray()
                    for chunk in response.iter_content(16384):
                        body.extend(chunk)
                        if len(body) > 1024*1024:
                            raise MembersError('MEMBERS_INVALID_RESPONSE', '频道成员响应超出限制')
                    result = json.loads(body)
                    if not isinstance(result, dict) or type(result.get('code')) is not int or result['code'] != 0:
                        raise MembersError('MEMBERS_UNAVAILABLE', '暂时无法读取频道成员')
                    return result.get('data')
        except (requests.RequestException, ValueError, UnicodeError):
            raise MembersError('MEMBERS_UNAVAILABLE', '暂时无法读取频道成员') from None

    def validate_target(self, guild, channel):
        if not all(isinstance(value,str) and IDENTIFIER.fullmatch(value) for value in (guild,channel)):
            raise MembersError('INVALID_TARGET', '请指定有效的服务器和频道', 400)
        detail = self._api('channel/view', {'target_id': channel})
        if not isinstance(detail, dict) or str(detail.get('guild_id')) != guild or detail.get('type') != 2:
            raise MembersError('CHANNEL_MISMATCH', '频道不属于所选服务器或不是语音频道', 403)

    def _fetch(self, guild, channel):
        self.validate_target(guild, channel)
        users = self._api('channel/user-list', {'channel_id': channel})
        if not isinstance(users, list) or len(users) > 1000:
            raise MembersError('MEMBERS_INVALID_RESPONSE', '频道成员响应格式无效')
        members, seen = [], set()
        for user in users:
            if not isinstance(user, dict):
                raise MembersError('MEMBERS_INVALID_RESPONSE', '频道成员响应格式无效')
            uid = str(user.get('id') or '')
            if not IDENTIFIER.fullmatch(uid):
                raise MembersError('MEMBERS_INVALID_RESPONSE', '频道成员响应格式无效')
            if uid in seen:
                continue
            seen.add(uid)
            avatar = str(user.get('avatar') or '')[:2048]
            try:
                url = urlsplit(avatar)
                if (url.scheme != 'https' or url.hostname not in {'img.kookapp.cn', 'img.kaiheila.cn'}
                        or url.username or url.password or url.port not in {None, 443}):
                    avatar = ''
            except ValueError:
                avatar = ''
            members.append({'id': uid, 'name': str(user.get('nickname') or user.get('username') or '未知用户')[:128],
                            'avatar': avatar, 'bot': user.get('bot') is True})
        return {'success': True, 'guild_id': guild, 'channel_id': channel,
                'members': members, 'count': len(members), 'sampled_at': time.time()}

    def get(self, guild, channel):
        if not all(isinstance(value, str) and IDENTIFIER.fullmatch(value) for value in (guild, channel)):
            raise MembersError('INVALID_TARGET', '请指定有效的服务器和频道', 400)
        key = (guild, channel)
        with self._lock:
            cached = self._cache.get(key)
            if cached and self._clock()-cached[0] < 4:
                self._cache.move_to_end(key)
                return copy.deepcopy(cached[1])
            flight = self._flights.get(key)
            owner = flight is None
            if owner:
                if len(self._flights) >= 16:
                    raise MembersError('MEMBERS_BUSY', '成员查询繁忙，请稍后重试', 429)
                flight = {'done': threading.Event(), 'result': None, 'error': None}
                self._flights[key] = flight
            generation = self._generation
        if not owner:
            if not flight['done'].wait(10):
                raise MembersError('MEMBERS_TIMEOUT', '成员查询超时，请稍后重试', 504)
            if flight['error']: raise flight['error']
            return copy.deepcopy(flight['result'])
        acquired = self._slots.acquire(blocking=False)
        try:
            if not acquired:
                raise MembersError('MEMBERS_BUSY', '成员查询繁忙，请稍后重试', 429)
            result = self._fetch(guild, channel)
            with self._lock:
                if generation == self._generation:
                    self._cache[key] = (self._clock(), result)
                    self._cache.move_to_end(key)
                    while len(self._cache) > 128: self._cache.popitem(last=False)
                flight['result'] = result
            return copy.deepcopy(result)
        except MembersError as error:
            flight['error'] = error
            raise
        except Exception:
            error = MembersError('MEMBERS_UNAVAILABLE', '暂时无法读取频道成员')
            flight['error'] = error
            raise error from None
        finally:
            if acquired: self._slots.release()
            with self._lock:
                self._flights.pop(key, None)
                flight['done'].set()


_directory = None


def configure(token):
    global _directory
    _directory = MemberDirectory(token)
    return _directory


def invalidate(channel=None):
    if _directory: _directory.invalidate(channel)
    SERVICE_MEMBERS.publish(channel, channel_id=channel)
