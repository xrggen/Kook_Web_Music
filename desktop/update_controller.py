"""Restricted desktop intents over the local update engine; no source wiring."""
from __future__ import annotations

import threading

from desktop.build_info import APP_VERSION, PROJECT_ID
from desktop.update_core import UpdateEngine
from desktop.update_state import UpdateFailure, initial_state


class UpdateController:
    ACTIONS = frozenset({'status', 'check', 'download', 'cancel', 'install', 'subscription'})

    def __init__(self, store=None, engine: UpdateEngine | None = None):
        self.store, self.engine = store, engine
        self._lock = threading.Lock()
        self.data, self.error = initial_state(), None
        try:
            if store: self.data = store.load()
            if engine: engine.reconcile()
        except (UpdateFailure, OSError):
            self.error = 'OTA_STATE_INVALID'

    def get_snapshot(self):
        if self.engine:
            return self.engine.snapshot()
        with self._lock:
            return {
                'state': 'recovery-required' if self.error else 'unconfigured',
                'phase': 'local-logic', 'project_id': PROJECT_ID, 'current_version': APP_VERSION,
                'channel': self.data['channel'], 'prerelease_opt_in': self.data['opt_in'],
                'can_check': False, 'can_download': False, 'can_install': False, 'can_cancel': False,
                'message': '本地更新状态需要检查，请使用手动升级。' if self.error else '更新服务尚未接入，当前请使用绿色版手动升级。',
                'code': self.error,
            }

    def invoke(self, action, payload=None):
        if not isinstance(action, str) or action not in self.ACTIONS:
            return {'ok': False, 'code': 'OTA_UNKNOWN_ACTION', 'error': '不支持此更新操作'}
        payload = {} if payload is None else payload
        required = {'subscription': {'channel', 'opt_in'}, 'download': {'handle'},
                    'install': {'handle', 'confirmed'}}.get(action, set())
        if type(payload) is not dict or set(payload) != required:
            return {'ok': False, 'code': 'OTA_INVALID_REQUEST', 'error': '更新操作参数无效'}
        try:
            if self.error and action != 'status': raise UpdateFailure(self.error)
            if action == 'subscription':
                channel, opt_in = payload['channel'], payload['opt_in']
                if type(opt_in) is not bool or (channel, opt_in) not in [('stable', False), ('beta', True)]:
                    raise UpdateFailure('OTA_INVALID_REQUEST')
                if self.engine:
                    self.engine.subscription(channel, opt_in)
                else:
                    with self._lock:
                        updated = {**self.data, 'channel': channel, 'opt_in': opt_in}
                        if self.store: self.store.save(updated)
                        self.data = updated
            elif action != 'status':
                if not self.engine:
                    raise UpdateFailure('OTA_NOT_CONFIGURED' if action == 'check' else 'OTA_NOT_READY')
                if action == 'check': self.engine.check()
                elif action == 'download': self.engine.download(payload['handle'])
                elif action == 'cancel': self.engine.cancel()
                elif action == 'install': self.engine.install(payload['handle'], payload['confirmed'])
            return {'ok': True, 'data': self.get_snapshot()}
        except (UpdateFailure, OSError, ValueError, TypeError) as error:
            code = error.code if isinstance(error, UpdateFailure) else 'OTA_STORAGE_ERROR'
            return {'ok': False, 'code': code, 'error': '更新未完成，请查看更新状态后重试。', 'data': self.get_snapshot()}
