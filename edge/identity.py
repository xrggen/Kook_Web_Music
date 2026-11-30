"""Resolve the public KOOK identity locally; never return the supplied credential."""
from __future__ import annotations

import re
from typing import Any

import requests


def normalize_identity(value: Any) -> dict:
    if not isinstance(value, dict):
        return {"verified": False, "bot_id": "", "name": "", "avatar": ""}
    bot_id = str(value.get("id") or value.get("bot_id") or "")
    if not re.fullmatch(r"[0-9]{1,32}", bot_id) or value.get("bot") is not True:
        return {"verified": False, "bot_id": "", "name": "", "avatar": ""}
    avatar = str(value.get("avatar") or "")[:2048]
    if not avatar.startswith("https://"):
        avatar = ""
    return {"verified": True, "bot_id": bot_id,
            "name": str(value.get("username") or value.get("name") or bot_id)[:128], "avatar": avatar}


def probe_bot_identity(token: str) -> dict:
    empty = {"verified": False, "bot_id": "", "name": "", "avatar": ""}
    if not token:
        return {**empty, "state": "unconfigured"}
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get("https://www.kookapp.cn/api/v3/user/me",
                                   headers={"Authorization": "Bot " + token},
                                   timeout=(3, 7), allow_redirects=False)
            if response.status_code != 200 or len(response.content) > 128 * 1024:
                return {**empty, "state": "verification_failed"}
            body = response.json()
            identity = normalize_identity(body.get("data") if isinstance(body, dict) and body.get("code") == 0 else None)
            return {**identity, "state": "verified" if identity["verified"] else "verification_failed"}
    except (requests.RequestException, ValueError):
        return {**empty, "state": "verification_unavailable"}
