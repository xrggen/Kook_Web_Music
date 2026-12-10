"""Private per-product session vault; passwords are never persisted."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import uuid

from .build_info import PROJECT_ID


def dpapi(raw, protect=True):
    if os.name != 'nt':
        raise OSError('Windows DPAPI required')
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    buf = ctypes.create_string_buffer(raw)
    entropy_buf = ctypes.create_string_buffer(PROJECT_ID.encode())
    source = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    entropy = Blob(len(PROJECT_ID.encode()), ctypes.cast(entropy_buf, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(result)):
        raise OSError('Session protection failed')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def atomic_write(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or any(p.is_symlink() or p.is_junction() for p in path.parents):
        raise OSError('Linked profile not supported')
    tmp = path.with_name('.' + path.name + '.' + uuid.uuid4().hex)
    try:
        with tmp.open('xb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()


class Vault:
    def __init__(self, root, codec=dpapi):
        self.path = Path(root) / 'cloud-session.dpapi'
        self.codec = codec

    def save(self, origin, cookies):
        raw = json.dumps({'product': PROJECT_ID, 'origin': origin, 'cookies': cookies}).encode()
        atomic_write(self.path, self.codec(raw, True))

    def load(self):
        if self.path.is_symlink() or any(p.is_symlink() or p.is_junction() for p in self.path.parents):
            raise OSError('Linked profile not supported')
        if not self.path.exists(): return None
        if self.path.stat().st_size > 32768: raise ValueError('Invalid saved session')
        data = json.loads(self.codec(self.path.read_bytes(), False))
        if data.get('product') != PROJECT_ID: raise ValueError('Session product mismatch')
        return data

    def clear(self):
        if self.path.is_symlink() or any(p.is_symlink() or p.is_junction() for p in self.path.parents):
            raise OSError('Linked session not supported')
        self.path.unlink(missing_ok=True)
