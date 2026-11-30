"""Requests adapter using the Windows system trust store in the frozen client.

The portable distribution contains no CA bundle. Certificate-chain validation
and hostname validation remain mandatory. This adapter deliberately rejects
custom CA/client-certificate files and ``verify=False`` before opening them.

The two extension points cover Requests 2.26 and the Requests >=2.32.2 pool-key
API documented at https://requests.readthedocs.io/en/stable/api/ .
"""
from __future__ import annotations

import os
import ssl
import sys
import threading
from urllib.parse import urlsplit

import requests.adapters
import requests.sessions
from requests.exceptions import SSLError


# Never replace requests.adapters.HTTPAdapter itself: old Requests versions use
# that module-global class in super(HTTPAdapter, self), so replacing it recurses.
ORIGINAL_HTTP_ADAPTER = requests.adapters.HTTPAdapter
_INSTALL_LOCK = threading.Lock()
_FILE_OPTIONS = ("ca_certs", "ca_cert_dir", "ca_cert_data", "cert_file", "key_file", "key_password")


def _verified_system_context() -> ssl.SSLContext:
    # OpenSSL honours these environment variables even when no cafile argument
    # is supplied. Reject them before creating the default Windows context.
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        raise SSLError("Portable TLS requires Windows system trust; external CA paths are unsupported")
    context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return context


class SystemTrustAdapter(ORIGINAL_HTTP_ADAPTER):
    """HTTPAdapter with a shared, verified system context for its pools."""

    def _context(self) -> ssl.SSLContext:
        # Also works after HTTPAdapter.__setstate__, which reinitializes pools.
        context = getattr(self, "_system_ssl_context", None)
        if context is None:
            context = _verified_system_context()
            self._system_ssl_context = context
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = True
        return context

    @staticmethod
    def _validate_options(verify, cert) -> None:
        if verify is not True:
            raise SSLError("Portable TLS requires verify=True and Windows system trust")
        if cert is not None:
            raise SSLError("Portable TLS does not accept client-certificate files")

    def _pool_options(self, kwargs: dict) -> dict:
        options = dict(kwargs)
        if any(options.get(name) is not None for name in _FILE_OPTIONS):
            raise SSLError("Portable TLS does not accept certificate-file pool options")
        if options.get("assert_hostname") is not None or options.get("assert_fingerprint"):
            raise SSLError("Portable TLS requires hostname and chain validation")
        for name in _FILE_OPTIONS:
            options.pop(name, None)
        options["ssl_context"] = self._context()
        options["cert_reqs"] = ssl.CERT_REQUIRED
        return options

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        return super().init_poolmanager(connections, maxsize, block=block, **self._pool_options(pool_kwargs))

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        options = self._pool_options(proxy_kwargs)
        # HTTPS proxies need the same trust policy for their own outer TLS leg.
        # SOCKS proxies have no separate TLS-to-proxy context parameter.
        if str(proxy).lower().startswith("https://"):
            options["proxy_ssl_context"] = self._context()
        return super().proxy_manager_for(proxy, **options)

    def cert_verify(self, conn, url, verify, cert):
        self._validate_options(verify, cert)
        if urlsplit(url).scheme.lower() != "https":
            return
        context = self._context()
        conn.cert_reqs = ssl.CERT_REQUIRED
        # Do not call the base method: it locates/opens certifi's CA bundle.
        # Clear legacy per-pool file overrides as well as modern cadata fields.
        for name in _FILE_OPTIONS:
            setattr(conn, name, None)
        conn.assert_hostname = None
        conn.assert_fingerprint = None
        if isinstance(getattr(conn, "conn_kw", None), dict):
            conn.conn_kw["ssl_context"] = context

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        """Requests >=2.32.2 hook; avoid its default CA/cert-file resolver."""
        self._validate_options(verify, cert)
        parsed = urlsplit(request.url)
        host = {"scheme": parsed.scheme.lower(), "host": parsed.hostname, "port": parsed.port}
        return host, {"ssl_context": self._context(), "cert_reqs": ssl.CERT_REQUIRED}

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        self._validate_options(verify, cert)
        return super().send(request, stream=stream, timeout=timeout, verify=verify, cert=cert, proxies=proxies)


def install() -> bool:
    """Install before constructing any Requests Session in the frozen app."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    with _INSTALL_LOCK:
        if requests.sessions.HTTPAdapter is SystemTrustAdapter:
            return True
        requests.sessions.HTTPAdapter = SystemTrustAdapter
    return True
