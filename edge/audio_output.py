"""Bounded PCM output to a Windows audio device, independent of KOOK/RTP."""
from __future__ import annotations

import ctypes
import os
import threading
import time
from array import array
from collections import deque
from ctypes import wintypes as w

RATE = 48000
FRAME_BYTES = 4  # Signed 16-bit, stereo.
CHUNK_BYTES = RATE * FRAME_BYTES // 10


class AudioOutputError(RuntimeError):
    pass


class WaveFormat(ctypes.Structure):
    _pack_ = 2
    _fields_ = [('tag', w.WORD), ('channels', w.WORD), ('rate', w.DWORD),
                ('bytes_per_second', w.DWORD), ('alignment', w.WORD),
                ('bits', w.WORD), ('extra', w.WORD)]


class WaveHeader(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('length', w.DWORD), ('recorded', w.DWORD),
                ('user', ctypes.c_size_t), ('flags', w.DWORD), ('loops', w.DWORD),
                ('next', ctypes.c_void_p), ('reserved', ctypes.c_size_t)]


class WaveCaps(ctypes.Structure):
    _fields_ = [('manufacturer', w.WORD), ('product', w.WORD), ('version', w.DWORD),
                ('name', w.WCHAR * 32), ('formats', w.DWORD), ('channels', w.WORD),
                ('reserved', w.WORD), ('support', w.DWORD)]


class MmTime(ctypes.Structure):
    _fields_ = [('kind', w.UINT), ('value', w.DWORD), ('reserved', w.DWORD)]


def _library():
    if os.name != 'nt':
        raise AudioOutputError('本机音频输出仅支持 Windows 客户端')
    lib = ctypes.WinDLL('winmm.dll', winmode=0x00000800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    signatures = {
        'waveOutOpen': [ctypes.POINTER(w.HANDLE), w.UINT, ctypes.POINTER(WaveFormat), ctypes.c_size_t, ctypes.c_size_t, w.DWORD],
        'waveOutGetDevCapsW': [ctypes.c_size_t, ctypes.POINTER(WaveCaps), w.UINT],
        'waveOutPrepareHeader': [w.HANDLE, ctypes.POINTER(WaveHeader), w.UINT],
        'waveOutUnprepareHeader': [w.HANDLE, ctypes.POINTER(WaveHeader), w.UINT],
        'waveOutWrite': [w.HANDLE, ctypes.POINTER(WaveHeader), w.UINT],
        'waveOutGetPosition': [w.HANDLE, ctypes.POINTER(MmTime), w.UINT],
        'waveOutPause': [w.HANDLE], 'waveOutRestart': [w.HANDLE],
        'waveOutReset': [w.HANDLE], 'waveOutClose': [w.HANDLE],
    }
    for name, parameters in signatures.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = parameters, w.UINT
    lib.waveOutGetNumDevs.restype = w.UINT
    return lib


def devices():
    lib = _library()
    rows = [{'id': -1, 'name': 'Windows 默认音频设备'}]
    for index in range(min(64, lib.waveOutGetNumDevs())):
        caps = WaveCaps()
        if lib.waveOutGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            rows.append({'id': index, 'name': caps.name or f'音频设备 {index + 1}'})
    return rows


def scale_pcm(data: bytes, volume: int) -> bytes:
    """Apply per-player gain; never change the Windows or other apps' volume."""
    if volume == 100:
        return data
    if volume == 0:
        return bytes(len(data))
    samples = array('h')
    samples.frombytes(data)
    return array('h', (int(sample * volume / 100) for sample in samples)).tobytes()


class WindowsAudioSink:
    def __init__(self, device=-1):
        self.lib = _library()
        self.handle = w.HANDLE()
        self.lock = threading.RLock()
        self.buffers = deque()
        self.closed = False
        self.paused = False
        fmt = WaveFormat(1, 2, RATE, RATE * FRAME_BYTES, FRAME_BYTES, 16, 0)
        if self.lib.waveOutOpen(ctypes.byref(self.handle), device & 0xffffffff,
                                ctypes.byref(fmt), 0, 0, 0):
            raise AudioOutputError('无法打开音频设备，请检查输出设备或重新选择')

    def _reap(self):
        while self.buffers and self.buffers[0][0].flags & 1:  # WHDR_DONE
            header, data = self.buffers.popleft()
            if self.lib.waveOutUnprepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header)):
                self.buffers.appendleft((header, data))
                break

    def write(self, data, cancelled):
        started = time.monotonic()
        while not cancelled.is_set():
            with self.lock:
                if self.closed:
                    return False
                if self.paused:
                    started = time.monotonic()
                self._reap()
                if len(self.buffers) < 4:
                    storage = ctypes.create_string_buffer(data)
                    header = WaveHeader(data=ctypes.addressof(storage), length=len(data))
                    size = ctypes.sizeof(header)
                    if self.lib.waveOutPrepareHeader(self.handle, ctypes.byref(header), size):
                        raise AudioOutputError('音频设备无法准备播放缓冲')
                    self.buffers.append((header, storage))  # Keep both alive until returned.
                    if self.lib.waveOutWrite(self.handle, ctypes.byref(header), size):
                        raise AudioOutputError('音频设备已断开，请重新选择输出设备')
                    return True
            if time.monotonic() - started > 20:
                raise AudioOutputError('音频设备长时间没有响应，请重新选择')
            cancelled.wait(.02)
        return False

    def position(self):
        with self.lock:
            if self.closed:
                return 0.0
            value = MmTime(kind=2)  # TIME_SAMPLES, as recommended by WinMM.
            if self.lib.waveOutGetPosition(self.handle, ctypes.byref(value), ctypes.sizeof(value)):
                return 0.0
            return value.value / (RATE if value.kind == 2 else RATE * FRAME_BYTES if value.kind == 4 else 1000)

    def pause(self, paused):
        with self.lock:
            if not self.closed and self.paused != paused:
                function = self.lib.waveOutPause if paused else self.lib.waveOutRestart
                if function(self.handle):
                    raise AudioOutputError('音频设备暂停或恢复失败')
                self.paused = paused

    def reset(self):
        with self.lock:
            if not self.closed:
                self.lib.waveOutReset(self.handle)

    def drain(self, cancelled):
        position, changed = self.position(), time.monotonic()
        while not cancelled.is_set():
            with self.lock:
                self._reap()
                if not self.buffers or self.closed:
                    return
                current = self.position()
                if self.paused or current != position:
                    position, changed = current, time.monotonic()
                elif time.monotonic() - changed > 20:
                    raise AudioOutputError('音频设备长时间没有响应，请重新选择')
            cancelled.wait(.02)

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.lib.waveOutReset(self.handle)
            self._reap()
            self.lib.waveOutClose(self.handle)
            self.closed = True
