"""First V3 Windows client: attach an isolated app window to a local Edge service."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


DEFAULT_PORT = 18473


class ClientUnavailable(RuntimeError):
    """The local Edge service or browser cannot host the client."""


def local_port(value: str | None = None) -> int:
    raw = value if value is not None else os.environ.get("KOOK_MUSIC_EDGE_PORT", str(DEFAULT_PORT))
    if not raw.isdecimal() or not 1 <= int(raw) <= 65535:
        raise ClientUnavailable("本地端口配置无效。")
    return int(raw)


def local_url(port: int) -> str:
    return f"http://127.0.0.1:{port}"


def require_edge_service(port: int) -> None:
    request = urllib.request.Request(
        f"{local_url(port)}/healthz",
        headers={"Accept": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=2) as response:
            if response.status != 200:
                raise ClientUnavailable("本地 Edge 服务尚未就绪。")
            payload = json.load(response)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ClientUnavailable("无法连接本机 Edge 服务。请先启动 V3 Edge。") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok" or payload.get("role") != "edge":
        raise ClientUnavailable("18473 端口不是 V3 Edge 服务，已停止打开客户端。")


def find_edge_browser() -> Path:
    candidates = []
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        location = os.environ.get(variable, "").strip()
        if location:
            candidates.append(Path(location) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    command = shutil.which("msedge.exe")
    if command:
        candidates.append(Path(command))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise ClientUnavailable("未找到 Microsoft Edge。请安装或修复系统浏览器。")


def profile_directory() -> Path:
    override = os.environ.get("KOOK_MUSIC_V3_PROFILE_DIR", "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise ClientUnavailable("浏览器配置目录必须是绝对路径。")
        return path.resolve()
    for parent in Path(__file__).resolve().parents:
        shared = parent / "env"
        if (shared / "dependency-inventory.json").is_file():
            return shared / "projects" / "kookmusic-v3" / "desktop-client-profile"
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        raise ClientUnavailable("无法确定 Windows 用户数据目录。")
    return Path(local_app_data) / "KookWebMusic" / "DesktopClient"


def browser_command(browser: Path, profile: Path, port: int) -> list[str]:
    return [
        str(browser),
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        f"--user-data-dir={profile}",
        "--window-size=1280,820",
        f"--app={local_url(port)}/dashboard",
    ]


def show_error(message: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "gen Music V3", 0x10)
    else:
        print(message, file=sys.stderr)


def main() -> int:
    try:
        if sys.platform != "win32":
            raise ClientUnavailable("首轮桌面客户端仅支持 Windows。")
        port = local_port()
        require_edge_service(port)
        browser = find_edge_browser()
        profile = profile_directory()
        profile.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(browser_command(browser, profile, port), close_fds=True)
        return 0
    except (ClientUnavailable, OSError) as exc:
        show_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
