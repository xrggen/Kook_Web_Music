"""Versioned password-encrypted login backups, using Windows CNG AES-256-GCM.

Native ABI: learn.microsoft.com/windows/win32/api/bcrypt/
ns-bcrypt-bcrypt_authenticated_cipher_mode_info . No custom cipher implementation.
"""
import ctypes
import hashlib
import os
from ctypes import wintypes as w

MAGIC = b'KMLOGIN1'
LIMIT = 4 * 1024 * 1024


class _AuthInfo(ctypes.Structure):
    _fields_ = [('cbSize',w.ULONG),('dwInfoVersion',w.ULONG),('pbNonce',ctypes.c_void_p),('cbNonce',w.ULONG),
                ('pbAuthData',ctypes.c_void_p),('cbAuthData',w.ULONG),('pbTag',ctypes.c_void_p),('cbTag',w.ULONG),
                ('pbMacContext',ctypes.c_void_p),('cbMacContext',w.ULONG),('cbAAD',w.ULONG),('cbData',ctypes.c_ulonglong),('dwFlags',w.ULONG)]


def _gcm(key, nonce, data, aad=b'', tag=None):
    if len(key)!=32 or len(nonce)!=12 or (tag is not None and len(tag)!=16): raise ValueError('加密参数无效')
    lib=ctypes.WinDLL('bcrypt')
    pointer=ctypes.c_void_p
    declarations={
        'BCryptOpenAlgorithmProvider':[ctypes.POINTER(pointer),w.LPCWSTR,w.LPCWSTR,w.ULONG],
        'BCryptSetProperty':[pointer,w.LPCWSTR,pointer,w.ULONG,w.ULONG],
        'BCryptGenerateSymmetricKey':[pointer,ctypes.POINTER(pointer),pointer,w.ULONG,pointer,w.ULONG,w.ULONG],
        'BCryptEncrypt':[pointer,pointer,w.ULONG,pointer,pointer,w.ULONG,pointer,w.ULONG,ctypes.POINTER(w.ULONG),w.ULONG],
        'BCryptDecrypt':[pointer,pointer,w.ULONG,pointer,pointer,w.ULONG,pointer,w.ULONG,ctypes.POINTER(w.ULONG),w.ULONG],
        'BCryptDestroyKey':[pointer], 'BCryptCloseAlgorithmProvider':[pointer,w.ULONG],
    }
    for name,arguments in declarations.items():
        function=getattr(lib,name);function.argtypes=arguments;function.restype=ctypes.c_long
    def check(status):
        if status!=0: raise ValueError('密码错误或登录备份已损坏')
    algorithm,handle=pointer(),pointer()
    secret=ctypes.create_string_buffer(key)
    try:
        check(lib.BCryptOpenAlgorithmProvider(ctypes.byref(algorithm),'AES',None,0))
        mode=ctypes.create_unicode_buffer('ChainingModeGCM')
        check(lib.BCryptSetProperty(algorithm,'ChainingMode',mode,ctypes.sizeof(mode),0))
        check(lib.BCryptGenerateSymmetricKey(algorithm,ctypes.byref(handle),None,0,secret,len(key),0))
        nonce_buffer=ctypes.create_string_buffer(nonce);aad_buffer=ctypes.create_string_buffer(aad)
        tag_buffer=ctypes.create_string_buffer(tag or b'\0'*16,16)
        info=_AuthInfo();info.cbSize=ctypes.sizeof(info);info.dwInfoVersion=1
        info.pbNonce=ctypes.addressof(nonce_buffer);info.cbNonce=len(nonce)
        info.pbAuthData=ctypes.addressof(aad_buffer);info.cbAuthData=len(aad)
        info.pbTag=ctypes.addressof(tag_buffer);info.cbTag=16
        source=ctypes.create_string_buffer(data);output=ctypes.create_string_buffer(max(1,len(data)));length=w.ULONG()
        operation=lib.BCryptEncrypt if tag is None else lib.BCryptDecrypt
        check(operation(handle,source,len(data),ctypes.byref(info),None,0,output,len(data),ctypes.byref(length),0))
        return output.raw[:length.value],tag_buffer.raw
    finally:
        if handle: lib.BCryptDestroyKey(handle)
        if algorithm: lib.BCryptCloseAlgorithmProvider(algorithm,0)
        ctypes.memset(secret,0,ctypes.sizeof(secret))


def password_bytes(password):
    if not isinstance(password,str) or not 12<=len(password)<=256:
        raise ValueError('备份密码需为 12–256 个字符')
    return password.encode('utf-8')


def encrypt(raw,password):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=LIMIT: raise ValueError('登录备份大小无效')
    salt,nonce=os.urandom(16),os.urandom(12)
    key=hashlib.pbkdf2_hmac('sha256',password_bytes(password),salt,600000,32)
    header=MAGIC+salt+nonce
    ciphertext,tag=_gcm(key,nonce,raw,header)
    return header+ciphertext+tag


def decrypt(raw,password):
    if not isinstance(raw,bytes) or not 53<=len(raw)<=LIMIT+52 or raw[:8]!=MAGIC:
        raise ValueError('登录备份格式或版本不支持')
    salt,nonce=raw[8:24],raw[24:36]
    key=hashlib.pbkdf2_hmac('sha256',password_bytes(password),salt,600000,32)
    return _gcm(key,nonce,raw[36:-16],raw[:36],raw[-16:])[0]
