"""Non-secret updater state with bounded JSON and atomic, link-checked writes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path


class UpdateFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@contextmanager
def exclusive_lock(path, code):
    """OS-owned byte lock: a crash releases ownership, file existence is not it."""
    with path.open('a+b') as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b'\0'); stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise UpdateFailure(code) from None
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def initial_state():
    return {'schema': 1, 'channel': 'stable', 'opt_in': False,
            'catalog_revision': 0, 'security_epoch': 0, 'journal': None}


class UpdateStore:
    def __init__(self, root: Path, namespace: str):
        self.base_root = Path(root)
        self.root = self.base_root / hashlib.sha256(namespace.encode()).hexdigest()[:24]

    def path(self, name):
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,149}', name):
            raise UpdateFailure('OTA_STORAGE_ERROR')
        target = self.root / name
        for part in (target, *target.parents):
            if part.is_symlink() or part.is_junction():
                raise UpdateFailure('OTA_STORAGE_ERROR')
        return target

    def prepare(self):
        self.path('state.json')
        self.root.mkdir(parents=True, exist_ok=True)
        self.path('state.json')

    def load(self):
        file = self.path('state.json')
        if not file.exists():
            return initial_state()
        try:
            if file.stat().st_size > 65536:
                raise ValueError()
            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError()
                    result[key] = value
                return result
            def invalid_constant(_): raise ValueError()
            value = json.loads(file.read_text(encoding='utf-8'), object_pairs_hook=unique,
                               parse_constant=invalid_constant)
            if type(value) is not dict or set(value) != set(initial_state()) or type(value['schema']) is not int or value['schema'] != 1:
                raise ValueError()
            if (value['channel'], value['opt_in']) not in [('stable', False), ('beta', True)] or type(value['opt_in']) is not bool:
                raise ValueError()
            for field in ('catalog_revision', 'security_epoch'):
                if type(value[field]) is not int or not 0 <= value[field] <= 2**53-1:
                    raise ValueError()
            if value['journal'] is not None and type(value['journal']) is not dict:
                raise ValueError()
            return value
        except (OSError, ValueError, RecursionError, UnicodeError):
            raise UpdateFailure('OTA_STATE_INVALID') from None

    def save(self, state):
        self.prepare()
        data = json.dumps(state, ensure_ascii=True, allow_nan=False).encode()
        if len(data) > 65536:
            raise UpdateFailure('OTA_STORAGE_ERROR')
        temporary = self.path(uuid.uuid4().hex + '.tmp')
        with exclusive_lock(self.path('state.lock'), 'OTA_STORAGE_BUSY'):
            current = self.load()
            if state['catalog_revision'] < current['catalog_revision']:
                raise UpdateFailure('OTA_CATALOG_ROLLBACK')
            if state['security_epoch'] < current['security_epoch']:
                raise UpdateFailure('OTA_SECURITY_ROLLBACK')
            pending = current['journal']
            if pending and pending.get('stage') != 'confirmed' and (state['journal'] or {}).get('transaction') != pending.get('transaction'):
                raise UpdateFailure('OTA_STATE_CHANGED')
            try:
                with temporary.open('xb') as output:
                    output.write(data); output.flush(); os.fsync(output.fileno())
                os.replace(temporary, self.path('state.json'))
            finally:
                if temporary.exists():
                    temporary.unlink()
