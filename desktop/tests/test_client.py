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
            with self.assertRaisesRegex(client.ClientUnavailable, "不是 V3 Edge"):
                client.require_edge_service(18473)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual("http://127.0.0.1:18473/healthz", request.full_url)

    def test_app_window_uses_isolated_profile_and_loopback_url(self):
        command = client.browser_command(
            Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
            Path("C:/shared/kookmusic-v3/profile"),
            18473,
        )
        self.assertIn("--app=http://127.0.0.1:18473/dashboard", command)
        self.assertIn("--user-data-dir=C:\\shared\\kookmusic-v3\\profile", command)
        self.assertNotIn("--remote-debugging-port", " ".join(command))

    def test_rejects_invalid_port(self):
        for value in ("", "0", "65536", "-1", "18473/path"):
            with self.subTest(value=value), self.assertRaises(client.ClientUnavailable):
                client.local_port(value)


if __name__ == "__main__":
    unittest.main()
