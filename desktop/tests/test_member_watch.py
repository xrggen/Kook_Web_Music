import asyncio
from types import SimpleNamespace
import unittest
from unittest import mock

from desktop.member_watch import MemberWatch


class NativeMemberWatchTests(unittest.TestCase):
    def test_targets_are_fixed_and_old_unsubscribe_cannot_cancel_a_new_watch(self):
        notify=mock.Mock();watch=MemberWatch('http://127.0.0.1:18483',notify)
        self.assertFalse(watch.start('guild','../bad','id')['ok'])
        self.assertIsNone(watch.loop)
        watch.loop=mock.Mock();watch.active='current';watch.task=mock.Mock()
        watch.stop('previous');watch.loop.call_soon_threadsafe.assert_not_called()
        watch.stop('current');watch.loop.call_soon_threadsafe.assert_called_once_with(watch.task.cancel)

    def test_member_events_are_separate_from_command_slots_and_window_origin_is_checked(self):
        from desktop.window_host import DesktopBridge
        from pathlib import Path
        bridge=DesktopBridge('http://127.0.0.1:18483',Path('C:/synthetic/profile'))
        bridge._window=mock.Mock();bridge._window.get_current_url.return_value='https://untrusted.invalid'
        self.assertFalse(bridge.members_watch('guild','voice','watch')['ok'])
        self.assertIsNone(bridge._members.loop)
        bridge._member_notice({'type':'ready'});bridge._window.evaluate_js.assert_not_called()

