import unittest
from unittest import mock

from desktop.window_host import RESIZE_EDGES, WindowControls, DesktopBridge, renderer_html
from desktop.native_frame import FRAME_STYLE_MASK, configure_native_frame, without_system_frame


class WindowHostTests(unittest.TestCase):
    def test_private_collection_and_transfer_methods_reject_foreign_origin(self):
        controls=DesktopBridge.__new__(DesktopBridge)
        controls._origin='about:blank';controls._window=mock.Mock()
        controls._window.get_current_url.return_value='https://untrusted.invalid/'
        controls._favorites=mock.Mock();controls._login_transfer=mock.Mock()
        self.assertFalse(controls.favorites('list')['ok'])
        self.assertFalse(controls.login_transfer('export',{})['ok'])
        controls._favorites.invoke.assert_not_called();controls._login_transfer.invoke.assert_not_called()
    def test_renderer_embeds_fractional_progress_clock_before_its_controller(self):
        html = renderer_html()
        self.assertNotIn('/*CLIENT_', html)
        self.assertIn('step="0.01"', html)
        self.assertIn('id="seek-control"', html)
        self.assertIn('id="page-content" data-view="play"',html)
        self.assertNotIn('id="page-content" data-page=',html)
        self.assertLess(html.index('root.KookPlaybackClock = Clock'),
                        html.index('new window.KookPlaybackClock()'))

    def test_native_frame_removal_preserves_taskbar_and_window_control_styles(self):
        styles = FRAME_STYLE_MASK | 0x10000000 | 0x00080000 | 0x00010000 | 0x00020000
        self.assertEqual(0x100B0000, without_system_frame(styles))
        window = mock.Mock()
        window.native.Handle.ToInt64.return_value = 1234
        from types import SimpleNamespace
        forms = SimpleNamespace(FormBorderStyle=SimpleNamespace(**{'None': 'borderless'}), Padding=lambda value: value)
        with mock.patch.dict('sys.modules', {'System.Windows.Forms': forms}), mock.patch('desktop.native_frame.ctypes.WinDLL', create=True) as dll, mock.patch('desktop.native_frame.attach_window_fit') as fit:
            dll.return_value.GetWindowLongPtrW.return_value = styles
            configure_native_frame(window)
            self.assertEqual('borderless', window.native.FormBorderStyle)
            self.assertEqual(0, window.native.Padding)
            dll.return_value.SetWindowLongPtrW.assert_called_once_with(1234, -16, without_system_frame(styles))
            self.assertEqual(2, dll.return_value.DwmSetWindowAttribute.call_count)
            fit.assert_called_once_with(window)

    def test_window_controls_are_restricted_to_local_document(self):
        controls = WindowControls('http://127.0.0.1:18483')
        window = mock.Mock()
        controls._window = window
        window.get_current_url.return_value = 'https://other.example/'
        self.assertFalse(controls.window_action('close'))
        window.destroy.assert_not_called()
        window.get_current_url.return_value = 'http://127.0.0.1:18483/settings'
        self.assertTrue(controls.window_action('minimize'))
        window.minimize.assert_called_once()
        self.assertFalse(controls.window_action('execute'))

    def test_resizing_supports_eight_directions_and_rejects_maximized_window(self):
        self.assertEqual(8, len(RESIZE_EDGES))
        controls = WindowControls('http://127.0.0.1:18483')
        controls._window = mock.Mock()
        controls._window.get_current_url.return_value = 'http://127.0.0.1:18483/dashboard'
        system = mock.Mock()
        system.Action.side_effect = lambda callback: callback
        controls._window.native.Invoke.side_effect = lambda callback: callback()
        with mock.patch.dict('sys.modules', {'System': system}):
            self.assertTrue(controls.resize_window(100, 120, 1180, 740))
            controls._window.native.SetBounds.assert_called_once_with(100, 120, 1180, 740)
            for values in ((0, 0, 900, 740), (0, 0, 1180, 500), (0, 0, 20000, 740), (0, 0, '1180', 740)):
                self.assertFalse(controls.resize_window(*values))
            controls._maximized = True
            self.assertFalse(controls.resize_window(100, 120, 1180, 740))
