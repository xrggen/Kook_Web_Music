import unittest
from unittest import mock

from desktop.window_host import RESIZE_EDGES, WindowControls


class WindowHostTests(unittest.TestCase):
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
