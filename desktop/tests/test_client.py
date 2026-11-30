from __future__ import annotations

import io
import json
import unittest
from pathlib import Path
from unittest import mock

from desktop import client


class DesktopClientTests(unittest.TestCase):
    def test_rejects_non_edge_service_on_local_port(self):
        response = io.BytesIO(json.dumps({"status": "ok", "role": "cloud"}).encode())
        response.status = 200
        with mock.patch.object(client.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = response
            with self.assertRaisesRegex(client.ClientUnavailable, "没有可用的 Edge"):
                client.require_edge_service(18483, "synthetic-instance")
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual("http://127.0.0.1:18483/healthz", request.full_url)

    def test_rejects_foreign_v3_instance(self):
        response = io.BytesIO(json.dumps({
            "status": "ok", "role": "edge", "app_family": client.APP_FAMILY,
            "instance_id": "another-instance",
        }).encode())
        response.status = 200
        with mock.patch.object(client.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = response
            with self.assertRaisesRegex(client.ClientUnavailable, "另一套 KOOK Music 实例"):
                client.require_edge_service(18483, "this-instance")

    def test_accepts_owned_v3_instance(self):
        response = io.BytesIO(json.dumps({
            "status": "ok", "role": "edge", "app_family": client.APP_FAMILY,
            "instance_id": "this-instance",
        }).encode())
        response.status = 200
        with mock.patch.object(client.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = response
            client.require_edge_service(18483, "this-instance")

    def test_portable_environment_isolated_from_host_credentials(self):
        with mock.patch.dict("os.environ", {
            "BOT_TOKEN": "synthetic-host-bot-token",
            "EDGE_AGENT_TOKEN": "synthetic-host-edge-token",
            "SECRET_KEY": "synthetic-host-secret-key",
            "AUTH_DATABASE_PATH": "C:/old-instance/control.db",
            "PYTHONPATH": "C:/old-project",
            "PATH": "C:/Windows/System32",
        }, clear=True):
            environment = client.service_environment(Path("C:/portable/userdata"), "instance-id", 18483)
        self.assertNotIn("BOT_TOKEN", environment)
        self.assertNotIn("EDGE_AGENT_TOKEN", environment)
        self.assertNotIn("SECRET_KEY", environment)
        self.assertNotIn("AUTH_DATABASE_PATH", environment)
        self.assertNotIn("PYTHONPATH", environment)
        self.assertEqual("C:/Windows/System32", environment["PATH"])
        self.assertEqual("18483", environment["EDGE_LOCAL_PORT"])
        self.assertEqual("18484", environment["MUSIC_API_PORT"])
        self.assertEqual("18485", environment["QQ_MUSIC_API_PORT"])
        self.assertEqual("1", environment["KOOK_MUSIC_SKIP_DOTENV"])
        self.assertEqual("1", environment["KOOK_MUSIC_PORTABLE_GUARDIAN"])

    def test_initial_password_policy(self):
        self.assertTrue(client.valid_initial_password("SyntheticPass!23"))
        for value in ("Short!1", "NoSpecial123", "nouppercase!23", "UPPERCASE!23", "a" * 129 + "A!"):
            with self.subTest(value=value):
                self.assertFalse(client.valid_initial_password(value))

    def test_app_window_uses_isolated_profile_and_loopback_url(self):
        command = client.browser_command(
            Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
            Path("C:/shared/kookmusic-v3/profile"),
            18483,
        )
        self.assertIn("--app=http://127.0.0.1:18483/dashboard", command)
        self.assertIn("--user-data-dir=C:\\shared\\kookmusic-v3\\profile", command)
        self.assertNotIn("--remote-debugging-port", " ".join(command))

    def test_rejects_invalid_port(self):
        for value in ("", "0", "1023", "65536", "-1", "18473/path"):
            with self.subTest(value=value), self.assertRaises(client.ClientUnavailable):
                client.local_port(value)


if __name__ == "__main__":
    unittest.main()
