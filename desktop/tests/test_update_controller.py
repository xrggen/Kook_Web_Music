import unittest
from pathlib import Path
from unittest import mock

from desktop.build_info import APP_VERSION, PROJECT_ID
from desktop.update_controller import UpdateController
from desktop.window_host import DesktopBridge


class UpdateReservationTests(unittest.TestCase):
    def test_status_is_truthful_and_does_not_advertise_unimplemented_capabilities(self):
        snapshot = UpdateController().invoke('status')['data']
        self.assertEqual('unconfigured', snapshot['state'])
        self.assertEqual(APP_VERSION, snapshot['current_version'])
        self.assertEqual(PROJECT_ID, snapshot['project_id'])
        self.assertFalse(snapshot['prerelease_opt_in'])
        for flag in ('can_check', 'can_download', 'can_install'):
            self.assertFalse(snapshot[flag])

    def test_check_does_not_claim_latest_or_use_business_credentials(self):
        with mock.patch.dict('os.environ', {'OTA_ENABLED': 'true', 'OTA_ORIGIN': 'https://untrusted.invalid'}), \
                mock.patch('requests.Session') as transport, mock.patch('subprocess.Popen') as process:
            result = UpdateController().invoke('check')
        self.assertFalse(result['ok'])
        self.assertEqual('OTA_NOT_CONFIGURED', result['code'])
        self.assertEqual('unconfigured', result['data']['state'])
        transport.assert_not_called()
        process.assert_not_called()

    def test_download_and_install_cannot_be_activated_by_renderer_payloads(self):
        updater = UpdateController()
        for action in ('status', 'check', 'download', 'cancel', 'install'):
            for payload in ({'url': 'https://untrusted.invalid/update.exe'}, {'path': 'C:/other.exe'},
                            {'projectId': 'gen_ScreenShare'}, {'channel': 'beta'}, False, '', []):
                with self.subTest(action=action, payload=payload):
                    result = updater.invoke(action, payload)
                    self.assertEqual('OTA_INVALID_REQUEST', result['code'])
        for action in ('download', 'cancel', 'install'):
            payload = {'handle': 'not-a-candidate'} if action == 'download' else {'handle': 'not-a-candidate', 'confirmed': True} if action == 'install' else None
            self.assertEqual('OTA_NOT_READY', updater.invoke(action, payload)['code'])

    def test_unknown_actions_and_mutated_snapshots_cannot_enable_installer(self):
        updater = UpdateController()
        for action in ('execute', 'configure', '../install', None, {}):
            self.assertEqual('OTA_UNKNOWN_ACTION', updater.invoke(action)['code'])
        updater.get_snapshot()['can_install'] = True
        self.assertFalse(updater.get_snapshot()['can_install'])

    def test_bridge_checks_origin_and_remains_independent_of_playback_service(self):
        bridge = DesktopBridge('http://127.0.0.1:18483', Path('C:/synthetic-profile'))
        window = mock.Mock()
        bridge._window = window
        window.get_current_url.return_value = 'https://untrusted.invalid/'
        self.assertEqual('OTA_INVALID_ORIGIN', bridge.updates('status')['code'])
        window.get_current_url.return_value = 'about:blank'
        with mock.patch.object(bridge._service, 'invoke', side_effect=AssertionError('No Service request')):
            self.assertTrue(bridge.updates('status')['ok'])
            self.assertEqual('OTA_NOT_CONFIGURED', bridge.updates('check')['code'])


if __name__ == '__main__':
    unittest.main()
