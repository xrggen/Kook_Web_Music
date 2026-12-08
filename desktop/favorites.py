"""Native-dialog file transfers and installation-local collections."""
from __future__ import annotations
import json
import os
import stat
import threading
import time
import uuid
from pathlib import Path
from shared.favorites import FavoritesStore, MAX_FILE_BYTES


def selected_json(path):
    path = Path(path).absolute()
    protected = ('secret', 'token', 'credential', 'cookie', 'auth', 'remote-pem')
    if path.suffix.lower() != '.json' or any(any(word in part.lower() for word in protected) for part in path.parts) or 'key' in path.name.lower():
        raise ValueError('请选择普通收藏 JSON 文件，不支持认证配置或凭据路径')
    for part in (path, *path.parents):
        try: info = part.lstat()
        except FileNotFoundError: continue
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('收藏文件路径不能穿过目录联接或符号链接')
    return path


class DesktopFavorites:
    def __init__(self, path):
        self.path = path
        self._store = None
        self._lock = threading.Lock()
        self.pending = None

    @property
    def store(self):
        if self._store is None: self._store = FavoritesStore.local(self.path)
        return self._store

    def invoke(self, action, payload, window):
        if not self._lock.acquire(blocking=False): return {'ok': False, 'error': '收藏操作正在进行，请稍后再试'}
        try:
            if not isinstance(payload, dict): raise ValueError('收藏参数无效')
            if action == 'list': result = self.store.list(0, payload)
            elif action == 'add':
                if set(payload) - {'platform','source_id','page','name','artist'}: raise ValueError('收藏参数无效')
                result = self.store.add(0, payload)
            elif action == 'remove':
                if set(payload) != {'id'}: raise ValueError('收藏参数无效')
                result = self.store.remove(0, payload['id'])
            elif action == 'import':
                if payload: raise ValueError('请通过原生对话框选择文件')
                import webview
                self.pending = None
                chosen = window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=('收藏文件 (*.json)',))
                if not chosen: return {'ok': True, 'data': {'cancelled': True}}
                path = selected_json(chosen[0] if isinstance(chosen, (list, tuple)) else chosen)
                if path.stat().st_size > MAX_FILE_BYTES: raise ValueError('收藏文件不能超过 4 MiB')
                with path.open('rb') as handle: preview = self.store.preview(0, handle.read(MAX_FILE_BYTES+1))
                token = uuid.uuid4().hex
                self.pending = (token, time.monotonic(), preview['items'])
                result = {k: preview[k] for k in ('added','duplicates','invalid')}; result['handle'] = token
            elif action in {'import.confirm', 'import.cancel'}:
                if set(payload) != {'handle'} or not self.pending or payload['handle'] != self.pending[0] or time.monotonic()-self.pending[1] > 600:
                    raise ValueError('导入预览已失效，请重新选择文件')
                items = self.pending[2]; self.pending = None
                result = self.store.merge(0, items) if action == 'import.confirm' else {'cancelled': True}
            elif action == 'export':
                if payload: raise ValueError('请通过原生对话框选择文件')
                import webview
                chosen = window.create_file_dialog(webview.SAVE_DIALOG, save_filename=time.strftime('KookMusic-收藏夹-%Y%m%d.json'), file_types=('收藏文件 (*.json)',))
                if not chosen: return {'ok': True, 'data': {'cancelled': True}}
                path = selected_json(chosen[0] if isinstance(chosen, (list, tuple)) else chosen)
                exported = self.store.export(0)
                value = json.dumps(exported, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                temporary = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
                try:
                    with temporary.open('xb') as handle: handle.write(value); handle.flush(); os.fsync(handle.fileno())
                    os.replace(temporary, path)
                finally:
                    if temporary.exists(): temporary.unlink()
                result = {'exported': True, 'count': len(exported['items'])}
            else: raise ValueError('不支持的收藏操作')
            return {'ok': True, 'data': result}
        except ValueError as exc: return {'ok': False, 'error': str(exc)}
        except Exception: return {'ok': False, 'error': '收藏操作未完成，请检查文件或存储是否可用'}
        finally: self._lock.release()
