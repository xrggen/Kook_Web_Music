"""Remove OS non-client decoration; the application retains its resize grips."""
import ctypes
from ctypes import wintypes
from desktop.window_layout import attach_window_fit


FRAME_STYLE_MASK = 0x00C00000 | 0x00040000  # WS_CAPTION (includes BORDER/DLGFRAME), THICKFRAME


def without_system_frame(style):
    return style & ~FRAME_STYLE_MASK


def configure_native_frame(window):
    # before_show runs synchronously on the WinForms UI thread.
    from System.Windows.Forms import FormBorderStyle, Padding
    form = window.native
    form.FormBorderStyle = getattr(FormBorderStyle, 'None')
    form.Padding = Padding(0)
    handle = int(form.Handle.ToInt64())
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    style = user32.GetWindowLongPtrW(handle, -16)
    user32.SetWindowLongPtrW(handle, -16, without_system_frame(style))
    # Keep taskbar/window controls, but do not let DWM reintroduce a non-client border.
    dwm = ctypes.WinDLL('dwmapi')
    dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    disabled, no_color = wintypes.DWORD(1), wintypes.DWORD(0xFFFFFFFE)
    dwm.DwmSetWindowAttribute(handle, 2, ctypes.byref(disabled), ctypes.sizeof(disabled))
    # Border color is supported on Windows 11; earlier versions simply reject it.
    dwm.DwmSetWindowAttribute(handle, 34, ctypes.byref(no_color), ctypes.sizeof(no_color))
    user32.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010)
    attach_window_fit(window)
