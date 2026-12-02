"""Dormant unified-OTA boundary. No transport or installer is enabled yet.

The referenced rev 0.2 contract is a draft, not an implemented SDK. A reviewed
platform integration bundle and a verified project installer must be delivered
before replacing this reservation with the versioned protocol core. Neither
renderer input, environment variables nor Cloud pairing may enable updates.
"""
from __future__ import annotations

from desktop.build_info import APP_VERSION, PROJECT_ID


class UpdateController:
    ACTIONS = frozenset({'status', 'check', 'download', 'cancel', 'install'})

    def get_snapshot(self) -> dict:
        # Return a fresh, whitelisted object, never an SDK/HTTP/config object.
        return {
            'state': 'unconfigured',
            'phase': 'reserved',
            'project_id': PROJECT_ID,
            'current_version': APP_VERSION,
            'channel': 'stable',
            'prerelease_opt_in': False,
            'can_check': False,
            'can_download': False,
            'can_install': False,
            'message': '更新服务尚未接入，当前请使用绿色版手动升级。',
        }

    def invoke(self, action, payload=None) -> dict:
        if not isinstance(action, str) or action not in self.ACTIONS:
            return {'ok': False, 'code': 'OTA_UNKNOWN_ACTION', 'error': '不支持此更新操作'}
        # No URL, project ID, path, channel, executable or command from the UI.
        if payload is not None and (type(payload) is not dict or payload):
            return {'ok': False, 'code': 'OTA_INVALID_REQUEST', 'error': '更新操作参数无效'}
        snapshot = self.get_snapshot()
        if action == 'status':
            return {'ok': True, 'data': snapshot}
        return {
            'ok': False,
            'code': 'OTA_NOT_CONFIGURED' if action == 'check' else 'OTA_NOT_READY',
            'error': snapshot['message'],
            'data': snapshot,
        }
