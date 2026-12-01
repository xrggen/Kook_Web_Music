import unittest
from pathlib import Path
from unittest import mock

import requests

from desktop.bridge import DesktopService
from desktop.window_host import DesktopBridge, WindowControls, renderer_html


class DesktopBridgeTests(unittest.TestCase):
    def setUp(self):
        self.service = DesktopService('http://127.0.0.1:18483')
        self.session_patch = mock.patch('desktop.bridge.requests.Session')
        self.session = self.session_patch.start().return_value.__enter__.return_value
        self.addCleanup(self.session_patch.stop)
        self.response = self.session.request.return_value
        self.response.ok = True
        self.response.status_code = 200
        self.response.content = b'{}'
        self.response.json.return_value = {'success': True}

    def test_actions_are_fixed_and_credentials_or_arbitrary_routes_are_not_exposed(self):
        for action in ('/api/logs', 'runtime.logs', 'netease.account.cookie', 'qq.account.qr_check', [], None):
            self.assertFalse(self.service.invoke(action)['ok'])
        self.session.request.assert_not_called()
        self.assertTrue(self.service.invoke('playlist.single_repeat', {'json': {'channel_id': 'test'}})['ok'])
        args, kwargs = self.session.request.call_args
        self.assertEqual(('POST', 'http://127.0.0.1:18483/api/playlist/single-repeat'), args)
        self.assertFalse(kwargs['allow_redirects'])
        self.assertFalse(self.session.trust_env)

    def test_missing_route_html_and_offline_service_remain_structured_errors(self):
        self.response.json.side_effect = ValueError('404 HTML')
        result = self.service.invoke('guild.list')
        self.assertFalse(result['ok'])
        self.assertEqual('SERVICE_UNAVAILABLE', result['code'])
        self.assertNotIn('HTML', result['error'])
        self.session.request.side_effect = requests.ConnectionError('synthetic')
        self.assertFalse(self.service.invoke('settings.get')['ok'])

    def test_account_response_never_forwards_cookie_or_refresh_fields(self):
        self.response.json.return_value = {'logged_in': True, 'uin': '123', 'cookie': 'synthetic', 'refresh_token': 'synthetic'}
        self.assertEqual({'logged_in': True, 'uin': '123'}, self.service.invoke('qq.account.status')['data'])
        self.response.json.return_value = {'cookie': 'synthetic', 'data': {'profile': {'userId': 123, 'nickname': 'Test', 'cookie': 'synthetic'}, 'account': {'id': 123, 'secret': 'synthetic'}}}
        result = self.service.invoke('netease.account.status')['data']
        self.assertEqual({'data': {'profile': {'userId': 123, 'nickname': 'Test'}, 'account': {'id': 123}}}, result)

    def test_qr_keys_stay_in_python_and_cancellation_discards_inflight_generation(self):
        self.response.json.return_value = {'qrcode': 'data:image/png;base64,AA==', 'ptqrtoken': 'synthetic', 'qrsig': 'synthetic'}
        created = self.service.qr_create('qq')
        self.assertEqual({'image': 'data:image/png;base64,AA=='}, created['data'])
        self.service.qr_cancel()
        self.assertEqual('expired', self.service.qr_poll('qq')['data']['status'])
        def cancelled(*args, **kwargs):
            self.service.qr_cancel()
            return {'ok': True, 'data': {'qrcode': 'data:image/png;base64,AA==', 'ptqrtoken': 'synthetic', 'qrsig': 'synthetic'}}
        with mock.patch.object(self.service, 'invoke', side_effect=cancelled):
            self.assertFalse(self.service.qr_create('qq')['ok'])
        self.assertFalse(self.service._qr)

    def test_remote_document_cannot_use_bridge_or_restart_service(self):
        restart = mock.Mock()
        bridge = DesktopBridge('http://127.0.0.1:18483', Path('C:/synthetic/profile'), restart)
        bridge._window = mock.Mock()
        bridge._window.get_current_url.return_value = 'https://other.example/'
        with mock.patch.object(bridge._service, 'invoke') as invoke:
            self.assertFalse(bridge.request('settings.get')['ok'])
            invoke.assert_not_called()
        self.assertFalse(bridge.restart_service()['ok'])
        restart.assert_not_called()
        bridge._window.get_current_url.return_value = 'about:blank'
        self.assertTrue(bridge.restart_service()['ok'])
        restart.assert_called_once()

    def test_renderer_is_self_contained_and_not_a_service_page(self):
        html = renderer_html()
        self.assertNotIn('/*CLIENT_', html)
        self.assertNotIn('<iframe', html)
        self.assertNotIn('src="http://127.0.0.1', html)
        self.assertIn("connect-src 'none'", html)
        self.assertIn('data-theme="light"', html)
        controls = WindowControls()
        controls._window = mock.Mock()
        for url in ('http://127.0.0.1:18483/dashboard', 'https://other.example/', 'file:///untrusted.html'):
            controls._window.get_current_url.return_value = url
            self.assertFalse(controls.window_action('close'))
