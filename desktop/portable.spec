# PyInstaller onedir build with an explicit, non-secret asset allow-list.
from pathlib import Path
import hashlib
import json
import os

from PyInstaller.utils.hooks import collect_submodules, collect_data_files


ROOT = Path(SPECPATH).resolve().parent
WINDOWS = ROOT / "windows"
EDGE = ROOT / "edge"
MEDIA = json.loads((ROOT / 'desktop' / 'ffmpeg-runtime.json').read_text(encoding='utf-8'))
MEDIA_ROOT = Path(os.environ['KOOKMUSIC_BUILD_FFMPEG_DIR']).resolve()
media_binaries, media_data = [], []
for asset in MEDIA['assets']:
    source = MEDIA_ROOT / asset['path']
    if source.is_symlink() or not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != asset['sha256']:
        raise SystemExit('Bundled FFmpeg component differs from the approved manifest: ' + asset['path'])
    destination = str(Path('windows/ffmpeg') / Path(asset['path']).parent)
    (media_binaries if source.suffix.lower() in {'.exe', '.dll'} else media_data).append((str(source), destination))
ASSET_SUFFIXES = {".html", ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2"}
PRUNED_DIRECTORY_NAMES = {
    ".git", ".venv", "venv", "node_modules", "cookie", "cookies", "data", "userdata",
    "logs", "log", "authdata", "credentials", "secrets", "cache", "__pycache__",
}
FORBIDDEN_SUFFIXES = {
    ".env", ".pem", ".key", ".ppk", ".pfx", ".p12", ".jks", ".keystore", ".db",
    ".sqlite", ".sqlite3", ".log", ".secret", ".dpapi", ".session", ".zip",
}


def safe_assets(folder: Path, target_root: str):
    result = []
    if not folder.is_dir() or folder.is_symlink():
        raise SystemExit(f"required product asset directory unavailable: {folder}")
    for current, directories, filenames in __import__("os").walk(folder, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if name.casefold() not in PRUNED_DIRECTORY_NAMES
            and not (current_path / name).is_symlink()
        ]
        for filename in filenames:
            source = current_path / filename
            if source.is_symlink() or not source.is_file():
                continue
            if source.suffix.casefold() not in ASSET_SUFFIXES:
                continue
            if source.name.casefold().endswith(tuple(FORBIDDEN_SUFFIXES)):
                continue
            if any(marker in source.name.casefold() for marker in ("private-key", "appsecret", "accesstoken", "credential")):
                continue
            destination = Path(target_root) / source.relative_to(folder)
            result.append((str(source), str(destination.parent)))
    return result


def exact_asset(source: Path, destination: str):
    if source.is_symlink() or not source.is_file():
        raise SystemExit(f"required product metadata unavailable: {source}")
    if source.suffix.casefold() in FORBIDDEN_SUFFIXES:
        raise SystemExit(f"refusing protected metadata type: {source.name}")
    return [(str(source), destination)]


def module_names(folder: Path, prefix: str = ""):
    names = []
    for source in sorted(folder.glob("*.py")):
        if source.stem != "__init__":
            names.append(prefix + source.stem)
    return names


datas = []
datas.extend(media_data)
datas.extend(exact_asset(ROOT / 'desktop' / 'ffmpeg-runtime.json', 'windows/ffmpeg'))
datas.extend(exact_asset(ROOT / 'desktop' / 'ffmpeg-NOTICE.txt', 'windows/ffmpeg'))
datas.extend(safe_assets(WINDOWS / "templates", "windows/templates"))
datas.extend(safe_assets(WINDOWS / "static", "windows/static"))
datas.extend(safe_assets(EDGE / "templates", "edge/templates"))
datas.extend(safe_assets(EDGE / "static", "edge/static"))
datas.extend(safe_assets(ROOT / "desktop" / "ui", "desktop/ui"))
datas.extend(exact_asset(ROOT / "wechat-miniapp" / "utils" / "mobile-model.js", "desktop/ui"))
datas.extend(exact_asset(ROOT / "LICENSE", "."))
datas.extend(exact_asset(WINDOWS / "static" / "vendor" / "manifest.json", "windows/static/vendor"))
datas.extend(exact_asset(WINDOWS / "static" / "vendor" / "README.md", "windows/static/vendor"))
datas.extend(exact_asset(WINDOWS / "static" / "vendor" / "bootstrap-5.3.0" / "LICENSE", "windows/static/vendor/bootstrap-5.3.0"))
datas.extend(exact_asset(WINDOWS / "static" / "vendor" / "bootstrap-icons-1.10.0" / "LICENSE.md", "windows/static/vendor/bootstrap-icons-1.10.0"))

hiddenimports = module_names(WINDOWS)
hiddenimports.extend(module_names(WINDOWS / "kookvoice", "kookvoice."))
hiddenimports.extend(module_names(EDGE, "edge."))
hiddenimports.extend(collect_submodules("khl"))
hiddenimports.extend(collect_submodules("aiohttp"))
hiddenimports.extend(["desktop.system_tls", "desktop.window_host", "webview.platforms.winforms", "webview.platforms.edgechromium", "clr", "clr_loader", "pythonnet", "_cffi_backend"])
datas.extend(collect_data_files('webview'))
datas.extend(collect_data_files('pythonnet'))
datas.extend(collect_data_files('clr_loader'))
hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    [str(ROOT / "desktop" / "entrypoint.py")],
    pathex=[str(ROOT), str(WINDOWS)],
    binaries=media_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest.mock", "tkinter", "webview.platforms.qt", "webview.platforms.gtk", "webview.platforms.cef", "webview.platforms.mshtml"],
    noarchive=False,
    optimize=1,
)
protected_runtime_suffixes = {".pem", ".key", ".pfx", ".p12", ".jks", ".keystore"}
a.datas = [entry for entry in a.datas if Path(entry[0]).suffix.casefold() not in protected_runtime_suffixes]
# Dependency discovery also collects FFmpeg DLLs at the root. They are needed
# only beside the media executables; keep that single approved copy.
media_dlls = {Path(row['path']).name for row in MEDIA['assets'] if row['path'].endswith('.dll')}
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name not in media_dlls
              or entry[0].replace('\\', '/').startswith('windows/ffmpeg/bin/')]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="KookMusicV3",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="KookMusicV3",
)
