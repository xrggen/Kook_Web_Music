from __future__ import annotations

import os
import json
import sys
import unittest
from unittest import mock

from edge import local_settings


class LocalSettingsTests(unittest.TestCase):
    def test_media_paths_cannot_be_changed_through_settings(self):
        for key in ('FFMPEG_PATH', 'FFPROBE_PATH'):
            with self.assertRaises(ValueError):
                local_settings.validate_public({key: 'external.exe'})

    def test_legacy_media_paths_are_ignored_without_rewriting_saved_credentials(self):
        store = object.__new__(local_settings.LocalSettingsStore)
        store.settings_path = mock.Mock()
        store.settings_path.is_file.return_value = True
        store.settings_path.read_bytes.return_value = b'synthetic encrypted data'
        legacy = {'FFMPEG_PATH': 'old.exe', 'FFPROBE_PATH': 'old-probe.exe', 'ALLOWGROUP': 'one'}
        with mock.patch.object(local_settings, '_dpapi', return_value=json.dumps(legacy).encode()):
            self.assertEqual({'ALLOWGROUP': 'one'}, store._read())

    def test_whitelist_and_open_access_require_explicit_valid_values(self):
        with self.assertRaises(ValueError):
            local_settings.validate_public({"ALLOWGROUP": "guild-one,invalid id"})
        with self.assertRaises(ValueError):
            local_settings.validate_public({"BOT_ALLOW_UNRESTRICTED": "true"})
        self.assertEqual(
            {"ALLOWGROUP": "one,two", "BOT_ALLOW_UNRESTRICTED": "false"},
            local_settings.validate_public({
                "ALLOWGROUP": " one, two,one ",
                "BOT_ALLOW_UNRESTRICTED": False,
            }),
        )

    def test_public_state_never_returns_bot_token(self):
        store = object.__new__(local_settings.LocalSettingsStore)
        with mock.patch.object(store, "_read", return_value={
            "BOT_TOKEN": "synthetic-test-token-value",
            "ALLOWGROUP": "one",
            "BOT_ALLOW_UNRESTRICTED": "false",
        }):
            state = store.public_state()
        self.assertTrue(state["bot_token_configured"])
        self.assertNotIn("synthetic-test-token-value", str(state))
        self.assertFalse(state["settings"]["BOT_ALLOW_UNRESTRICTED"])

    @unittest.skipUnless(sys.platform == "win32", "Windows local settings only")
    def test_saved_bot_settings_override_environment_before_service_import(self):
        store = object.__new__(local_settings.LocalSettingsStore)
        settings = {
            "BOT_TOKEN": "synthetic-test-token-value",
            "ALLOWGROUP": "new-guild",
            "BOT_ALLOW_UNRESTRICTED": "false",
        }
        with mock.patch.dict(os.environ, {
            "BOT_TOKEN": "old-synthetic-token-value", "ALLOWGROUP": "old-guild",
            "SECRET_KEY": "synthetic-existing-web-key",
        }), mock.patch.object(store, "_read", return_value=settings):
            store.apply_to_environment()
            self.assertEqual(settings["BOT_TOKEN"], os.environ["BOT_TOKEN"])
            self.assertEqual(settings["ALLOWGROUP"], os.environ["ALLOWGROUP"])
            self.assertEqual("synthetic-existing-web-key", os.environ["SECRET_KEY"])

    @unittest.skipUnless(sys.platform == "win32", "Windows DPAPI only")
    def test_dpapi_round_trip_uses_ciphertext(self):
        plain = b"synthetic-test-value"
        encrypted = local_settings._dpapi(plain, protect=True)
        self.assertNotIn(plain, encrypted)
        self.assertEqual(plain, local_settings._dpapi(encrypted, protect=False))


if __name__ == "__main__":
    unittest.main()
