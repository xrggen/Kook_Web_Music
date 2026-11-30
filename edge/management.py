from __future__ import annotations

import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

import requests

from flask import Blueprint, jsonify, request, send_from_directory

from .agent import EdgeAgentSupervisor
from .config_store import EdgeConfigStore
from .secret_store import EdgeSecretStore

LOGGER = logging.getLogger(__name__)


def register_edge_management(app, supervisor: EdgeAgentSupervisor, config_store: EdgeConfigStore, secret_store: EdgeSecretStore, edge_dir: Path) -> None:
    bp = Blueprint("edge_management", __name__)
    local_settings = app.extensions.get("v3_local_settings")

    @bp.post("/api/admin/edge/pair")
    def pair_cloud():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(success=False, error="请求体必须是 JSON 对象"), 400
        try:
            parsed = urlsplit(str(payload.get("cloud_url") or "").strip())
            parsed.port
        except ValueError:
            return jsonify(success=False, error="Cloud 地址或端口无效"), 400
        local_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if ((parsed.scheme != "https" and not local_http) or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in {"", "/"}):
            return jsonify(success=False, error="请填写 Cloud HTTPS 地址（含 Web 端口），不要包含路径或认证信息"), 400
        code = str(payload.get("code") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", code):
            return jsonify(success=False, error="配对码格式无效"), 400
        try:
            identity = supervisor._invoke_json("runtime.identity")
            if identity.get("verified") is not True:
                return jsonify(success=False, error="请先填写有效 Bot Token 并重启 Edge，再进行配对"), 409
            cfg = config_store.get()
            hostname = "[" + parsed.hostname + "]" if ":" in parsed.hostname else parsed.hostname
            origin = f"{parsed.scheme}://{hostname}:{parsed.port or (443 if parsed.scheme == 'https' else 80)}"
            headers = {}
            # An administrator may enter another Cloud address. Existing device
            # credentials must never be forwarded to that new server.
            if cfg.cloud_origin == origin and secret_store.configured():
                existing_token = secret_store.read()
                if existing_token:
                    headers["Authorization"] = "Bearer " + existing_token
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(origin + "/api/edge/pair", headers=headers,
                                        json={"code": code, "agent_id": cfg.agent_id, "agent_name": cfg.agent_name,
                                              "bot": {"id": identity["bot_id"], "name": identity.get("name", ""), "avatar": identity.get("avatar", "")}},
                                        timeout=(4, 12), allow_redirects=False)
            if len(response.content) > 128 * 1024:
                raise ValueError("invalid pairing response")
            result = response.json()
            if response.status_code == 404:
                return jsonify(success=False, error="Cloud 尚未提供配对功能，请先升级 Cloud 服务"), 409
            if not response.ok or not isinstance(result, dict) or result.get("success") is not True:
                return jsonify(success=False, error="Cloud 拒绝配对，请检查配对码是否过期、已使用或机器人不匹配"), 400
            if str(result.get("bot_id")) != str(identity["bot_id"]) or str(result.get("agent_id")) != cfg.agent_id:
                raise ValueError("pairing identity mismatch")
            secret_store.write(result.get("agent_token", ""))
            config_store.update({"host": parsed.hostname, "path": "/edge/v2/connect", "enabled": True,
                                 "cloud_origin": origin,
                                 "port_start": result.get("port_start", 28470), "port_end": result.get("port_end", 28479),
                                 "tls_verify": True})
            supervisor.reload()
            return jsonify(success=True, approved=result.get("approved") is True,
                           binding_status=result.get("binding_status", "pending"), bot_id=identity["bot_id"])
        except (requests.RequestException, ValueError, KeyError):
            return jsonify(success=False, error="无法完成 Cloud 配对，请检查 HTTPS 地址、证书和配对码"), 502

    if local_settings is not None:
        @bp.get("/api/admin/edge/local-settings")
        def get_local_settings():
            return jsonify({"success": True, **local_settings.public_state()})

        @bp.patch("/api/admin/edge/local-settings")
        def update_local_settings():
            payload = request.get_json(silent=True)
            try:
                result = local_settings.update(payload)
            except (TypeError, ValueError) as exc:
                return jsonify({"success": False, "error": str(exc)}), 400
            return jsonify({"success": True, **result})

    @bp.get("/api/admin/edge/config")
    def get_config():
        cfg = config_store.get()
        return jsonify({"success": True, "config": cfg.public_dict(), "token_configured": secret_store.configured()})

    @bp.patch("/api/admin/edge/config")
    def update_config():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
        if "cloud_origin" in payload:
            return jsonify(success=False, error="Cloud 配对地址只能通过配对流程修改"), 400
        current = config_store.get()
        if payload.get("agent_id", current.agent_id) != current.agent_id:
            return jsonify(success=False, error="客户端安装身份不可手工更改"), 400
        if current.cloud_origin and str(payload.get("host", current.host)).strip().rstrip(".") != current.host:
            return jsonify(success=False, error="更换 Cloud 主机请使用配对流程，原接入凭据不会发送到其他主机"), 400
        try:
            cfg = config_store.update(payload)
        except (TypeError, ValueError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        supervisor.reload()
        return jsonify({"success": True, "config": cfg.public_dict(), "reconnecting": True})

    @bp.post("/api/admin/edge/token")
    def update_token():
        payload = request.get_json(silent=True)
        token = str((payload or {}).get("token", "")).strip() if isinstance(payload, dict) else ""
        try:
            secret_store.write(token)
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        supervisor.reload()
        return jsonify({"success": True, "token_configured": True, "reconnecting": True})

    @bp.post("/api/admin/edge/reconnect")
    def reconnect():
        supervisor.reload()
        return jsonify({"success": True, "reconnecting": True})

    @bp.post("/api/admin/edge/test-ports")
    def test_ports():
        try:
            results = supervisor.test_ports()
        except Exception as exc:
            LOGGER.warning("Edge WSS port-pool test failed: %s", type(exc).__name__)
            return jsonify({"success": False, "error": type(exc).__name__}), 502
        return jsonify({"success": True, "ports": results})

    @bp.get("/api/admin/edge/status")
    def status():
        return jsonify({"success": True, "edge": supervisor.status()})

    @bp.get("/edge-static/<path:filename>")
    def edge_static(filename: str):
        return send_from_directory(str(Path(edge_dir) / "static"), filename, max_age=300)

    app.register_blueprint(bp)
