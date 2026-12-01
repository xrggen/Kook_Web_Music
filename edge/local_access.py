"""Open Windows desktop control plane, confined to its loopback origin."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from flask import g, jsonify, redirect, request


LOCAL_USER = {"id": 0, "username": "本机控制台", "role": "admin",
              "enabled": True, "must_change_password": False}


def _loopback(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def register_local_access(app) -> None:
    """Install no login, passwords, sessions or IAM database for Windows Edge."""
    @app.before_request
    def local_boundary():
        host = request.host.partition(":")[0].lower()
        if (not _loopback(request.remote_addr or "") or host not in {"127.0.0.1", "localhost"}
                or request.headers.get("Sec-Fetch-Site") == "cross-site"):
            return jsonify(success=False, error="本地控制台仅允许本机访问"), 403
        origin = request.headers.get("Origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                return jsonify(success=False, error="来源地址无效"), 403
            if parsed.scheme != request.scheme or parsed.netloc.lower() != request.host.lower():
                return jsonify(success=False, error="不允许跨站访问本地控制台"), 403
        g.current_user = dict(LOCAL_USER)
        g.auth_session = None
        if request.path.startswith(("/api/admin/users", "/api/auth/wechat/")):
            return jsonify(success=False, error="本地客户端不提供账号管理"), 404

    @app.get("/api/auth/session")
    def local_session():
        return jsonify(success=True, user=LOCAL_USER, local_desktop=True)

    def desktop_home():
        return redirect("/dashboard")

    for path in ("/login", "/change-password", "/users", "/logout"):
        app.add_url_rule(path, "local_redirect_" + path[1:], desktop_home, methods=["GET", "POST"])

    @app.context_processor
    def local_context():
        return {"current_user": dict(LOCAL_USER), "csrf_token": "", "local_desktop_mode": True}

    @app.after_request
    def local_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
            "script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
            "img-src 'self' data: https:; connect-src 'self'; form-action 'self'"
        )
        return response

    app.config["_AUTH_REGISTERED"] = True
