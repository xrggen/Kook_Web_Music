from __future__ import annotations

import os
import ssl
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import requests
from requests.exceptions import SSLError

from desktop import system_tls


class SystemTlsTests(unittest.TestCase):
    def setUp(self):
        # An empty in-memory context avoids reading any actual trust-store or
        # certificate file. Production's create_default_context is mocked.
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context_factory = mock.patch.object(system_tls.ssl, "create_default_context", return_value=self.context)
        self.context_factory.start()
        self.environment = mock.patch.dict(os.environ, {}, clear=True)
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.context_factory.stop()

    def test_pool_uses_system_context_with_mandatory_hostname_and_chain_validation(self):
        adapter = system_tls.SystemTrustAdapter()
        self.assertIs(self.context, adapter.poolmanager.connection_pool_kw["ssl_context"])
        self.assertEqual(ssl.CERT_REQUIRED, adapter.poolmanager.connection_pool_kw["cert_reqs"])
        self.assertTrue(self.context.check_hostname)
        self.assertEqual(ssl.CERT_REQUIRED, self.context.verify_mode)
        system_tls.ssl.create_default_context.assert_called_once_with(purpose=ssl.Purpose.SERVER_AUTH)
        adapter.close()

    def test_legacy_cert_verify_never_checks_or_opens_ca_or_client_certificate_paths(self):
        adapter = system_tls.SystemTrustAdapter()
        conn = SimpleNamespace(conn_kw={}, ca_certs="synthetic-ca.pem", ca_cert_dir="synthetic-dir",
            ca_cert_data="synthetic-data", cert_file="synthetic-client.pem", key_file="synthetic-client.key")
        with mock.patch("builtins.open", side_effect=AssertionError("certificate file opened")), \
                mock.patch("os.path.exists", side_effect=AssertionError("certificate path checked")), \
                mock.patch("os.path.isdir", side_effect=AssertionError("CA directory checked")):
            adapter.cert_verify(conn, "https://example.test/", True, None)
        self.assertEqual(ssl.CERT_REQUIRED, conn.cert_reqs)
        for name in system_tls._FILE_OPTIONS:
            self.assertIsNone(getattr(conn, name))
        self.assertIs(self.context, conn.conn_kw["ssl_context"])
        self.assertTrue(self.context.check_hostname)
        adapter.close()

    def test_modern_pool_key_uses_context_and_never_resolves_ca_files(self):
        adapter = system_tls.SystemTrustAdapter()
        with mock.patch("builtins.open", side_effect=AssertionError("certificate file opened")), \
                mock.patch("os.path.isdir", side_effect=AssertionError("CA directory checked")):
            host, options = adapter.build_connection_pool_key_attributes(
                SimpleNamespace(url="https://example.test:8443/music"), True)
        self.assertEqual({"scheme": "https", "host": "example.test", "port": 8443}, host)
        self.assertEqual({"ssl_context", "cert_reqs"}, set(options))
        self.assertIs(self.context, options["ssl_context"])
        self.assertEqual(ssl.CERT_REQUIRED, options["cert_reqs"])
        adapter.close()

    def test_https_proxy_uses_verified_system_context_for_both_tls_legs(self):
        adapter = system_tls.SystemTrustAdapter()
        with mock.patch.object(system_tls.ORIGINAL_HTTP_ADAPTER, "proxy_manager_for", return_value="synthetic-manager") as proxy:
            self.assertEqual("synthetic-manager", adapter.proxy_manager_for("https://proxy.example.test:8443"))
        self.assertIs(self.context, proxy.call_args.kwargs["ssl_context"])
        self.assertIs(self.context, proxy.call_args.kwargs["proxy_ssl_context"])
        self.assertEqual(ssl.CERT_REQUIRED, proxy.call_args.kwargs["cert_reqs"])
        adapter.close()

    def test_custom_files_and_verification_bypass_fail_before_network_or_path_access(self):
        adapter = system_tls.SystemTrustAdapter()
        request = requests.Request("GET", "https://example.test/").prepare()
        with mock.patch.object(system_tls.ORIGINAL_HTTP_ADAPTER, "send", side_effect=AssertionError("network reached")), \
                mock.patch("builtins.open", side_effect=AssertionError("file reached")):
            for verify, cert in ((False, None), (None, None), ("synthetic-ca.pem", None),
                    (True, "synthetic-client.pem"), (True, ("synthetic-cert.pem", "synthetic-key.pem"))):
                with self.subTest(verify=verify, client_cert=cert), self.assertRaises(SSLError):
                    adapter.send(request, verify=verify, cert=cert)
                with self.assertRaises(SSLError):
                    adapter.build_connection_pool_key_attributes(request, verify, cert)
        adapter.close()

    def test_openssl_file_environment_is_rejected_before_creating_context(self):
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": "synthetic-ca.pem"}):
            with self.assertRaises(SSLError): system_tls.SystemTrustAdapter()
        system_tls.ssl.create_default_context.assert_not_called()

    def test_pool_overrides_cannot_disable_hostname_or_substitute_fingerprint_policy(self):
        adapter=system_tls.SystemTrustAdapter()
        for options in ({"assert_hostname":False},{"assert_hostname":"another.example.test"},
                {"assert_fingerprint":"synthetic-fingerprint"},{"ca_certs":"synthetic-ca.pem"}):
            with self.subTest(options=options),self.assertRaises(SSLError):
                adapter.init_poolmanager(1,1,**options)
        adapter.close()

    def test_install_only_affects_frozen_windows_sessions_and_keeps_original_adapter(self):
        original = requests.adapters.HTTPAdapter
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(sys, "frozen", False, create=True):
            self.assertFalse(system_tls.install())
            self.assertIs(original, requests.sessions.HTTPAdapter)
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(requests.sessions, "HTTPAdapter", original):
            self.assertTrue(system_tls.install())
            self.assertTrue(system_tls.install())
            self.assertIs(original, requests.adapters.HTTPAdapter)
            session = requests.Session()
            self.assertIsInstance(session.get_adapter("https://example.test"), system_tls.SystemTrustAdapter)
            self.assertTrue(session.get_adapter("https://example.test")._context().check_hostname)
            session.close()


if __name__ == "__main__": unittest.main()
