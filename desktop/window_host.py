"""Frameless WebView2 host with explicit window controls and native resizing."""
from __future__ import annotations

import threading
from pathlib import Path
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


class DesktopBridge(WindowControls):
    def __init__(self, base_url, profile, restart=None, maintenance=None):
        super().__init__()
        from desktop.bridge import DesktopService
        from desktop.update_controller import UpdateController
        from desktop.update_state import UpdateStore
        self._service = DesktopService(base_url)
        self._updates = UpdateController(store=UpdateStore(Path(profile).parent.resolve() / 'updates', 'local-preferences'))
        self._preferences = Path(profile).parent / 'ui-preferences.json'
        from desktop.favorites import DesktopFavorites
        self._favorites = DesktopFavorites(Path(profile).parent / 'favorites.sqlite3')
        from desktop.login_transfer import LoginAdapter, LoginTransfer
        self._login_transfer = LoginTransfer(LoginAdapter(Path(profile).parent,
            lambda: self._service.invoke('runtime.identity').get('data', {})), maintenance)
        self._restart = restart
        self._restart_lock = threading.Lock()
        from desktop.member_watch import MemberWatch
        self._members = MemberWatch(base_url,self._member_notice)

    def _member_notice(self,notice):
        import json
        if self._allowed():
            self._window.evaluate_js('window.dispatchEvent(new CustomEvent("kook-members-event",{detail:'+json.dumps(notice,ensure_ascii=True)+'}))')

    def members_watch(self,guild,channel,watch_id):
        return self._members.start(guild,channel,watch_id) if self._allowed() else {'ok':False}

    def members_unwatch(self,watch_id):
        if self._allowed(): self._members.stop(watch_id)

    def members_close(self):
        self._members.close()

    def request(self, action, payload=None):
        return self._service.invoke(action, payload) if self._allowed() else {'ok': False, 'error': '窗口来源无效'}

    def favorites(self, action, payload=None):
        if not self._allowed(): return {'ok': False, 'error': '窗口来源无效'}
        return self._favorites.invoke(action, payload if payload is not None else {}, self._window)

    def login_transfer(self, action, payload=None):
        if not self._allowed(): return {'ok': False, 'error': '窗口来源无效'}
        return self._login_transfer.invoke(action, payload if payload is not None else {}, self._window)

    def updates(self, action, payload=None):
        if not self._allowed():
            return {'ok': False, 'code': 'OTA_INVALID_ORIGIN', 'error': '窗口来源无效'}
        return self._updates.invoke(action, payload)

    def preferences(self, value=None):
        from desktop.bridge import preferences_get, preferences_save
        if not self._allowed():
            return {'theme': 'light'}
        if value is not None:
            preferences_save(self._preferences, value)
        return preferences_get(self._preferences)

    def qr_create(self, platform):
        return self._service.qr_create(platform) if self._allowed() else {'ok': False}

    def qr_poll(self, platform):
        return self._service.qr_poll(platform) if self._allowed() else {'ok': False}

    def qr_cancel(self):
        self._service.qr_cancel()

    def restart_service(self):
        if not self._allowed() or self._restart is None:
            return {'ok': False, 'error': '此服务由其他入口启动，请在原入口重启'}
        if not self._restart_lock.acquire(blocking=False):
            return {'ok': False, 'error': '服务正在重启'}
        try:
            self._restart()
            return {'ok': True}
        except (OSError, RuntimeError, ValueError):
            return {'ok': False, 'error': '服务未能启动，请检查端口、Node/npm 与音乐组件后重试'}
        finally:
            self._restart_lock.release()


def renderer_html() -> str:
    folder = Path(__file__).resolve().parent / 'ui'
    model = folder / 'mobile-model.js'
    if not model.is_file():
        model = folder.parents[1] / 'wechat-miniapp' / 'utils' / 'mobile-model.js'
    normalizer = '(function(){const module={exports:{}};' + model.read_text(encoding='utf-8') + ';window.KookModel=module.exports;})();'
    shared = folder.parents[1] / 'windows' / 'static'
    return ((folder / 'index.html').read_text(encoding='utf-8')
            .replace('/*CLIENT_CSS*/', (folder / 'app.css').read_text(encoding='utf-8') + (shared / 'css/channel-picker.css').read_text(encoding='utf-8') + (shared / 'css/favorites.css').read_text(encoding='utf-8'))
            .replace('/*CLIENT_FAVORITES*/', (shared / 'js/favorites.js').read_text(encoding='utf-8'))
            .replace('/*CLIENT_PICKER*/', (shared / 'js/channel-picker.js').read_text(encoding='utf-8'))
            .replace('/*CLIENT_MODEL*/', normalizer).replace('/*CLIENT_CLOCK*/', (folder / 'playback-clock.js').read_text(encoding='utf-8'))
            .replace('/*CLIENT_JS*/', (folder / 'app.js').read_text(encoding='utf-8')))


def run_window(base_url: str, profile, restart=None, title="gen Music", maintenance=None) -> None:
    import webview
    from desktop.native_frame import configure_native_frame

    controls = DesktopBridge(base_url, profile, restart, maintenance)
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = False
    window = webview.create_window(
        title, html=renderer_html(), js_api=controls, width=1280, height=820,
        min_size=(1040, 640), frameless=True, resizable=True, easy_drag=False,
        shadow=False, background_color="#f5f6fa",
    )
    controls._window = window
    window.events.before_show += configure_native_frame
    window.events.closed += controls.qr_cancel
    window.events.closed += controls.members_close

    def window_state(maximized):
        controls._maximized = maximized
        window.evaluate_js("document.documentElement.dataset.windowMaximized=" + ("'true'" if maximized else "'false'"))

    window.events.maximized += lambda: window_state(True)
    window.events.restored += lambda: window_state(False)
    # The renderer is owned by the desktop process and survives Service failures.
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(profile), debug=False)
