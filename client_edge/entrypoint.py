"""Independent windowed product entry. No hosted services or listening ports."""
import ctypes
import os
from pathlib import Path
import sys


def main():
    if os.name!='nt':raise SystemExit('Windows desktop required')
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR]
    kernel.CreateMutexW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    # Product-wide mutex intentionally differs from the playback-host mutex.
    handle=kernel.CreateMutexW(None,False,'Local\\KookMusicWindowsClientEdge')
    if not handle:raise OSError('Cannot create client mutex')
    if ctypes.get_last_error()==183:
        ctypes.windll.user32.MessageBoxW(None,'Cloud 客户端已经打开。','gen Music',0)
        kernel.CloseHandle(handle);return
    try:
        from desktop.system_tls import install
        install()
        root=Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'genMusic' / 'client-edge'
        # QA/developer override changes this product's profile only, never Edge's.
        override=os.environ.get('KOOKMUSIC_CLIENT_EDGE_DATA')
        if override:root=Path(override)
        root.mkdir(parents=True,exist_ok=True)
        from client_edge.window import run_window
        run_window(root)
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,'客户端未能启动。请确认 WebView2 已安装、数据目录可写，或联系维护者。','gen Music · Cloud Client',0x10)
        raise
    finally:kernel.CloseHandle(handle)


if __name__=='__main__':main()
