"""Shared native window controls; no playback-host dependencies."""
from urllib.parse import urlsplit

RESIZE_EDGES = {"left": 1, "right": 2, "top": 3, "top-left": 4,
                "top-right": 5, "bottom": 6, "bottom-left": 7, "bottom-right": 8}


class WindowControls:
    def __init__(self, origin: str = 'about:blank'):
        self._origin = origin
        self._window = None
        self._maximized = False

    def _allowed(self) -> bool:
        if self._window is None:
            return False
        if self._origin == 'about:blank':
            return self._window.get_current_url() in (None, '', 'about:blank')
        current = urlsplit(self._window.get_current_url() or "")
        return f"{current.scheme}://{current.netloc}" == self._origin

    def window_action(self, action: str) -> bool:
        if not self._allowed():
            return False
        if action == "minimize":
            self._window.minimize()
        elif action == "maximize":
            maximize = not self._maximized
            self._maximized = maximize
            if maximize:
                from System import Action
                from System.Windows.Forms import Screen
                form = self._window.native
                form.Invoke(Action(lambda: setattr(form, 'MaximizedBounds', Screen.FromControl(form).WorkingArea)))
                self._window.maximize()
            else:
                self._window.restore()
        elif action == "close":
            self._window.destroy()
        else:
            return False
        return True


    def window_geometry(self):
        if not self._allowed():
            return None
        from System import Action
        result = {}
        def read():
            bounds = self._window.native.Bounds
            result.update(x=int(bounds.X), y=int(bounds.Y), width=int(bounds.Width), height=int(bounds.Height))
        self._window.native.Invoke(Action(read))
        return result

    def resize_window(self, x, y, width, height):
        if not self._allowed() or self._maximized:
            return False
        if any(type(value) is not int for value in (x, y, width, height)):
            return False
        if not (-32768 <= x <= 32767 and -32768 <= y <= 32767 and 1040 <= width <= 16384 and 640 <= height <= 16384):
            return False
        from System import Action
        self._window.native.Invoke(Action(lambda: self._window.native.SetBounds(x, y, width, height)))
        return True


