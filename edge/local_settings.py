"""Windows Edge settings saved by the local admin UI.

The two secret files are protected with Windows DPAPI for the current user.
Only non-secret settings are returned to the Web UI.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path


MANAGED_KEYS = (
    "ALLOWGROUP", "ALLOWCHANNEL", "ALLOWUSER", "BOT_ALLOW_UNRESTRICTED",
    "FFMPEG_PATH", "FFPROBE_PATH",
)
ALLOW_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class _Blob(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("data", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is required")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    operation.argtypes = [
        ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    source = ctypes.create_string_buffer(data)
    source_blob = _Blob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    result = _Blob()
    if not operation(ctypes.byref(source_blob), None, None, None, None, 0x1, ctypes.byref(result)):
        raise OSError(ctypes.get_last_error(), "Windows DPAPI operation failed")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def _settings_dir() -> Path:
    override = os.environ.get("KOOK_MUSIC_V3_DATA_DIR", "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise ValueError("KOOK_MUSIC_V3_DATA_DIR must be absolute")
        return path.resolve()
    for parent in Path(__file__).resolve().parents:
        shared = parent / "env"
        if (shared / "dependency-inventory.json").is_file():
            return shared / "projects" / "kookmusic-v3" / "runtime"
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        raise RuntimeError("Windows user data directory unavailable")
    return Path(local_app_data) / "KookWebMusic"


def _ids(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    values = [part.strip() for part in value.split(",") if part.strip()]
    if len(values) > 100 or any(not ALLOW_ID.fullmatch(part) for part in values):
        raise ValueError(f"{field} contains invalid IDs")
    return ",".join(dict.fromkeys(values))


def validate_public(payload: dict) -> dict[str, str]:
    if not isinstance(payload, dict) or set(payload) - set(MANAGED_KEYS):
        raise ValueError("unsupported local setting")
    result: dict[str, str] = {}
    for field in ("ALLOWGROUP", "ALLOWCHANNEL", "ALLOWUSER"):
        if field in payload:
            result[field] = _ids(payload[field], field)
    if "BOT_ALLOW_UNRESTRICTED" in payload:
        value = payload["BOT_ALLOW_UNRESTRICTED"]
        if not isinstance(value, bool):
            raise ValueError("BOT_ALLOW_UNRESTRICTED must be boolean")
        result["BOT_ALLOW_UNRESTRICTED"] = "true" if value else "false"
    for field in ("FFMPEG_PATH", "FFPROBE_PATH"):
        if field in payload:
            value = payload[field]
            if not isinstance(value, str) or len(value) > 512 or any(ord(ch) < 32 for ch in value):
                raise ValueError(f"{field} is invalid")
            value = value.strip()
            result[field] = value
    return result


def validate_bot_token(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Bot Token must be text")
    token = value.strip()
    if not 16 <= len(token) <= 512 or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
        raise ValueError("Bot Token must be 16–512 printable ASCII characters without spaces")
    return token


class LocalSettingsStore:
    def __init__(self) -> None:
        self.data_dir = _settings_dir()
        self.settings_path = self.data_dir / "local-settings.dpapi"
        self.web_path = self.data_dir / "web-secret.dpapi"

    def _write(self, path: Path, data: bytes) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".kook-v3-", dir=str(self.data_dir))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _read(self) -> dict[str, str]:
        stored = self.settings_path.is_file()
        if stored:
            raw = json.loads(_dpapi(self.settings_path.read_bytes(), protect=False).decode("utf-8"))
        else:
            raw = {key: os.environ.get(key, "") for key in MANAGED_KEYS}
            raw["BOT_ALLOW_UNRESTRICTED"] = (
                "true" if raw["BOT_ALLOW_UNRESTRICTED"].strip().lower() in {"1", "true", "yes", "on"} else "false"
            )
            raw["BOT_TOKEN"] = os.environ.get("BOT_TOKEN", "").strip()
        if not isinstance(raw, dict) or set(raw) - (set(MANAGED_KEYS) | {"BOT_TOKEN"}):
            raise ValueError("invalid local settings")
        values = {key: value for key, value in raw.items() if key in MANAGED_KEYS}
        if "BOT_ALLOW_UNRESTRICTED" in values:
            if values["BOT_ALLOW_UNRESTRICTED"] not in ("true", "false"):
                raise ValueError("invalid local settings")
            values["BOT_ALLOW_UNRESTRICTED"] = values["BOT_ALLOW_UNRESTRICTED"] == "true"
        normalized = validate_public(values)
        token = raw.get("BOT_TOKEN", "")
        if token:
            normalized["BOT_TOKEN"] = validate_bot_token(token) if stored else token
        return normalized

    def read_public(self) -> dict[str, str]:
        return {key: value for key, value in self._read().items() if key in MANAGED_KEYS}

    def public_state(self) -> dict:
        values = self._read()
        return {
            "settings": {
                **{key: value for key, value in values.items() if key in MANAGED_KEYS},
                "BOT_ALLOW_UNRESTRICTED": values.get("BOT_ALLOW_UNRESTRICTED", "false") == "true",
            },
            "bot_token_configured": bool(values.get("BOT_TOKEN")),
            "restart_required": True,
        }

    def apply_to_environment(self) -> None:
        if sys.platform != "win32":
            return
        for key, value in self._read().items():
            os.environ[key] = value
        if not os.environ.get("SECRET_KEY", "").strip() and os.environ.get('KOOK_MUSIC_EDGE_LOCAL_OPEN') != '1':
            if self.web_path.is_file():
                os.environ["SECRET_KEY"] = _dpapi(self.web_path.read_bytes(), protect=False).decode("utf-8")
            else:
                web_secret = secrets.token_urlsafe(48)
                self._write(self.web_path, _dpapi(web_secret.encode("utf-8"), protect=True))
                os.environ["SECRET_KEY"] = web_secret

    def update(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("request must be an object")
        allowed = set(MANAGED_KEYS) | {"bot_token"}
        if set(payload) - allowed:
            raise ValueError("unsupported local setting")
        token = validate_bot_token(payload["bot_token"]) if payload.get("bot_token") else None
        incoming = {key: value for key, value in payload.items() if key in MANAGED_KEYS}
        values = self._read()
        values.update(validate_public(incoming))
        if "BOT_ALLOW_UNRESTRICTED" in values:
            values["BOT_ALLOW_UNRESTRICTED"] = values["BOT_ALLOW_UNRESTRICTED"] == "true"
        normalized = validate_public({key: value for key, value in values.items() if key in MANAGED_KEYS})
        if token is not None:
            normalized["BOT_TOKEN"] = token
        elif values.get("BOT_TOKEN"):
            normalized["BOT_TOKEN"] = values["BOT_TOKEN"]
        encrypted = _dpapi(json.dumps(normalized, ensure_ascii=False).encode("utf-8"), protect=True)
        self._write(self.settings_path, encrypted)
        return self.public_state()
