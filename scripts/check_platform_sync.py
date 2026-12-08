#!/usr/bin/env python3
"""Fail when Windows/Ubuntu shared runtime files drift apart.

Windows is the authoritative implementation. OS-specific behavior belongs inside shared
code behind platform checks; platform directories may differ only in documentation and
explicitly platform-only packaging/deployment assets.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "windows"
UBUNTU = ROOT / "Ubuntu"

SHARED_FILES = (
    "static/js/favorites.js", "static/js/cloud-favorites.js", "static/css/favorites.css",
    ".env.example", "account_api.py", "api.py", "app.py", "auth.py", "bili_account_api.py", "bili_utils.py",
    "channel_members.py", "member_stream.py", "config.py", "cookie_login.py", "cookie_login_captcha.py", "create_env.py",
    "kookvoice/__init__.py", "kookvoice/kookvoice.py", "kookvoice/requestor.py",
    "qq_account_api.py", "qq_credential.py", "qq_utils.py", "requirements.txt", "routes.py", "run.py",
    "runtime_health.py", "save_cookie.py", "service_watchdog.py", "bot_gateway.py", "process_options.py",
    "static/css/channel-picker.css", "static/css/app.css", "static/css/auth.css", "static/css/bot-context.css", "static/css/dashboard.css", "static/css/desktop-v3.css", "static/css/mobile.css", "static/css/mobile-polish.css", "static/css/style.css", "static/css/theme.css",
    "static/js/channel-picker.js", "static/js/member-events.js", "static/js/account.js", "static/js/app-ui.js", "static/js/auth-client.js", "static/js/bili_account.js", "static/js/bot-context.js", "static/js/cloud-bots.js", "static/js/dashboard-ui.js", "static/js/dashboard.js",
    "static/js/library.js", "static/js/main.js", "static/js/mobile-ui.js", "static/js/qq_account.js", "static/js/settings.js",
    "static/js/status.js", "static/js/theme-init.js", "static/js/users.js",
    "templates/_app_early_ui.html", "templates/_app_sidebar.html", "templates/account.html", "templates/bots.html", "templates/change_password.html", "templates/dashboard.html", "templates/index.html",
    "templates/library.html", "templates/login.html", "templates/settings.html", "templates/status.html", "templates/test.html", "templates/users.html",
    "tests/test_channel_members.py", "tests/test_member_stream.py", "tests/test_auth.py", "tests/test_stability.py", "tests/test_watchdog.py", "tests/test_bot_gateway.py",
    "tests/test_wechat_auth.py", "tests/test_wechat_binding.py", "utils.py",
    "tests/test_portable_ownership.py", "tests/test_process_options.py",
    "static/vendor/README.md", "static/vendor/manifest.json",
    "static/vendor/bootstrap-5.3.0/bootstrap.min.css", "static/vendor/bootstrap-5.3.0/bootstrap.bundle.min.js", "static/vendor/bootstrap-5.3.0/LICENSE",
    "static/vendor/bootstrap-icons-1.10.0/bootstrap-icons.css", "static/vendor/bootstrap-icons-1.10.0/LICENSE.md",
    "static/vendor/bootstrap-icons-1.10.0/fonts/bootstrap-icons.woff", "static/vendor/bootstrap-icons-1.10.0/fonts/bootstrap-icons.woff2",
)

def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main() -> int:
    failures: list[str] = []
    for relative in SHARED_FILES:
        win = WINDOWS / relative
        ubuntu = UBUNTU / relative
        if not win.is_file():
            failures.append(f"Windows 主线缺少共享文件: {relative}")
            continue
        if not ubuntu.is_file():
            failures.append(f"Ubuntu 缺少共享文件: {relative}")
            continue
        if win.read_bytes() != ubuntu.read_bytes():
            failures.append(f"共享文件发生分叉: {relative} (windows={digest(win)[:12]}, Ubuntu={digest(ubuntu)[:12]})")
    if failures:
        print("FAILED: Windows / Ubuntu shared runtime drift detected")
        for failure in failures:
            print(f"- {failure}")
        print("\nWindows 是主线；请同步修改 Ubuntu 对应文件，或把 OS 差异收敛到共享代码内部。")
        return 1
    print(f"PASS: {len(SHARED_FILES)} shared runtime files are byte-for-byte identical")
    return 0

if __name__ == "__main__":
    sys.exit(main())
