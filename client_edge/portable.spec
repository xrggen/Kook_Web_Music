"""Cloud-only distribution: exact assets; no playback-host dependency discovery."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT=Path(SPECPATH).resolve().parent
assets=['client_edge/ui/index.html','client_edge/ui/app.css','client_edge/ui/app.js','client_edge/ui/icons.js',
    'desktop/ui/app.css','desktop/ui/playback-clock.js','windows/static/js/channel-picker.js',
    'windows/static/js/favorites.js','windows/static/css/channel-picker.css','windows/static/css/favorites.css',
    'wechat-miniapp/utils/mobile-model.js','LICENSE']
datas=[]
for item in assets:
    source=ROOT/item
    if not source.is_file() or source.is_symlink():raise SystemExit('Missing/linked asset: '+item)
    datas.append((str(source),str(Path(item).parent)))
for dependency in ('webview','pythonnet','clr_loader'):datas+=collect_data_files(dependency)
a=Analysis([str(ROOT/'client_edge/entrypoint.py')],pathex=[str(ROOT)],binaries=[],datas=datas,
    hiddenimports=['webview.platforms.winforms','webview.platforms.edgechromium','clr','clr_loader','pythonnet','_cffi_backend'],
    excludes=['edge','khl','kookvoice','cloud','desktop.client','desktop.bridge','desktop.window_host',
              'desktop.login_transfer','desktop.favorites','desktop.update_core','tkinter','pytest',
              'webview.platforms.qt','webview.platforms.gtk','webview.platforms.cef','webview.platforms.mshtml'],
    hookspath=[],hooksconfig={},runtime_hooks=[],noarchive=False,optimize=1)
# Requests uses the OS trust adapter; no PEM/client certificates are shipped.
a.datas=[row for row in a.datas if Path(row[0]).suffix.lower() not in {'.pem','.key','.pfx','.p12','.env','.db','.sqlite3','.log'}]
for row in a.pure:
    if row[0].split('.')[0] in {'edge','khl','kookvoice','cloud'}:raise SystemExit('Playback-host module leaked: '+row[0])
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='KookMusicClientEdge',debug=False,
    bootloader_ignore_signals=False,strip=False,upx=False,console=False,disable_windowed_traceback=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='KookMusicClientEdge')
