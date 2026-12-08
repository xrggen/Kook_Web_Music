from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path


for _stream_name in ("stdout", "stderr"):
    if getattr(sys, _stream_name, None) is None:
        setattr(sys, _stream_name, open(os.devnull, "w", encoding="utf-8"))

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))


def _self_check() -> int:
    resource_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    required = (
        resource_root / "windows" / "templates" / "login.html",
        resource_root / "windows" / "templates" / "dashboard.html",
        resource_root / "windows" / "static" / "css" / "app.css",
        resource_root / "windows" / "static" / "vendor" / "bootstrap-5.3.0" / "bootstrap.min.css",
        resource_root / "windows" / "static" / "vendor" / "bootstrap-icons-1.10.0" / "bootstrap-icons.css",
        resource_root / "windows" / "static" / "vendor" / "bootstrap-icons-1.10.0" / "fonts" / "bootstrap-icons.woff2",
        resource_root / "windows" / "static" / "vendor" / "bootstrap-5.3.0" / "LICENSE",
        resource_root / "windows" / "static" / "vendor" / "bootstrap-icons-1.10.0" / "LICENSE.md",
        resource_root / "LICENSE",
        resource_root / "edge" / "templates" / "settings.html",
        resource_root / "edge" / "static" / "edge-settings.js",
        resource_root / 'desktop' / 'ui' / 'index.html',
        resource_root / 'desktop' / 'ui' / 'app.css',
        resource_root / 'desktop' / 'ui' / 'app.js',
        resource_root / 'desktop' / 'ui' / 'playback-clock.js',
        resource_root / 'desktop' / 'ui' / 'mobile-model.js',
        resource_root / 'windows' / 'static' / 'js' / 'channel-picker.js',
        resource_root / 'windows' / 'static' / 'css' / 'channel-picker.css',
        resource_root / 'windows' / 'static' / 'js' / 'favorites.js',
        resource_root / 'windows' / 'static' / 'css' / 'favorites.css',
    )
    modules = ("flask", "requests", "khl", "aiohttp", "PIL", "qrcode", "psutil", "dotenv", "webview", "clr", "process_options", "desktop.member_watch", "member_stream", "shared.member_events", "edge.local_playback", "edge.audio_output", "desktop.update_controller", "desktop.update_core", "desktop.update_state")
    missing = [str(path.relative_to(resource_root)) for path in required if not path.is_file()]
    manifest = resource_root / 'windows' / 'ffmpeg' / 'ffmpeg-runtime.json'
    if not manifest.is_file():
        missing.append('bundled-media:manifest')
    else:
        assets = json.loads(manifest.read_text(encoding='utf-8'))['assets']
        missing.extend('bundled-media:' + row['path'] for row in assets
                       if not (manifest.parent / row['path']).is_file())
    for module in modules:
        try:
            importlib.import_module(module)
        except Exception:
            missing.append(f"python:{module}")
    for module in ('shared.favorites', 'desktop.favorites', 'desktop.login_transfer', 'desktop.transfer_crypto'):
        try:
            importlib.import_module(module)
        except Exception:
            missing.append(f"python:{module}")
    if not missing:
        try:
            from desktop.media_check import check_media
            check_media(resource_root)
        except Exception as exc:
            missing.append('bundled-media:' + type(exc).__name__)
    print(json.dumps({"ok": not missing, "missing": missing}, ensure_ascii=True))
    return 0 if not missing else 2


def main() -> int:
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        from desktop.system_tls import install

        install()
    if "--self-check" in sys.argv[1:]:
        return _self_check()
    from desktop.client import main as client_main

    return client_main()


if __name__ == "__main__":
    raise SystemExit(main())
