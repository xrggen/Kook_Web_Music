"""Desktop-only local queue and playback; no Bot, voice channel or Cloud identity."""
from __future__ import annotations

import atexit
import logging
import math
import re
import subprocess
import threading
import uuid
from urllib.parse import urlsplit

from .audio_output import AudioOutputError, WindowsAudioSink, CHUNK_BYTES, FRAME_BYTES, devices, scale_pcm

LOGGER = logging.getLogger(__name__)
MAX_QUEUE = 500


class LocalPlaybackError(ValueError):
    pass


def number(value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not minimum <= value <= maximum:
        raise LocalPlaybackError('播放参数超出有效范围')
    return value


def track(value):
    if not isinstance(value, dict) or set(value) - {'song_id', 'song_name', 'artist_name', 'platform', 'page', 'duration'}:
        raise LocalPlaybackError('歌曲参数无效')
    platform, song = value.get('platform', 'wy'), str(value.get('song_id', ''))
    patterns = {'wy': r'[0-9]{1,32}', 'qq': r'[A-Za-z0-9]{1,128}', 'bili': r'BV[A-Za-z0-9]{10}'}
    if isinstance(value.get('song_id'), bool) or not isinstance(platform, str) or platform not in patterns or not re.fullmatch(patterns[platform], song):
        raise LocalPlaybackError('请选择有效的平台歌曲')
    def text(name):
        raw = value.get(name, '')
        if not isinstance(raw, str) or len(raw) > 256 or any(ord(char) < 32 for char in raw):
            raise LocalPlaybackError('歌曲信息格式无效')
        return raw
    page = number(value.get('page', 1), 1, 10000)
    if int(page) != page:
        raise LocalPlaybackError('视频分 P 参数无效')
    return {'id': uuid.uuid4().hex, 'song_id': song, 'platform': platform, 'name': text('song_name') or song,
            'artist': text('artist_name'), 'page': int(page), 'duration': float(number(value.get('duration', 0), 0, 604800))}


class PlatformSource:
    def resolve(self, item):
        # These are the already configured Service adapters, including platform login.
        if item['platform'] == 'bili':
            from bili_utils import get_bili_play_url
            result = get_bili_play_url(item['song_id'], item['page']) or {}
            return result.get('raw_url'), result.get('duration') or item['duration']
        if item['platform'] == 'qq':
            from qq_utils import get_qq_music_url
            return get_qq_music_url(item['song_id']), item['duration']
        from utils import get_music_url
        return get_music_url(item['song_id']), item['duration']

    def playlist(self, platform, playlist_id):
        if platform == 'bili':
            from bili_utils import get_bili_favorite_all_tracks as fetch
        elif platform == 'qq':
            from qq_utils import get_qq_playlist_urls as fetch
        else:
            from utils import get_playlist_urls as fetch
        return [track({'platform': platform, 'song_id': row.get('id'), 'song_name': row.get('name', ''),
                       'artist_name': row.get('artist', ''), 'page': row.get('page', 1)}) for row in fetch(playlist_id)]


def decoder_command(executable, source, position, platform):
    # Accept only adapter-produced network sources; never accept a path/URL from IPC.
    if not isinstance(source, str) or urlsplit(source).scheme not in {'http', 'https'}:
        raise LocalPlaybackError('该歌曲暂时无法播放，请检查平台登录或歌曲权限')
    try:
        from kookvoice.kookvoice import _validate_media_source
    except ModuleNotFoundError as failure:
        if failure.name != 'kookvoice': raise
        from windows.kookvoice.kookvoice import _validate_media_source
    _validate_media_source(source)
    number(position, 0, 604800)
    command = [executable, '-hide_banner', '-loglevel', 'info', '-nostats', '-nostdin',
               '-protocol_whitelist', 'http,https,tcp,tls,crypto', '-rw_timeout', '15000000',
               '-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_delay_max', '3']
    if platform == 'bili':
        command += ['-user_agent', 'Mozilla/5.0', '-referer', 'https://www.bilibili.com/']
    return command + ['-ss', f'{position:.3f}', '-i', source, '-vn', '-sn', '-dn',
                      '-acodec', 'pcm_s16le', '-ac', '2', '-ar', '48000', '-f', 's16le', 'pipe:1']


class DecodeSession:
    def __init__(self, sink_factory, device):
        self.cancelled = threading.Event()
        self.lock = threading.RLock()
        self.sink_factory, self.device = sink_factory, device
        self.sink = self.proc = None
        self.played = 0.0

    def cancel(self):
        already_cancelled = self.cancelled.is_set()
        self.cancelled.set()
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                try: self.proc.kill()
                except OSError: pass
            if self.sink is not None:
                if not already_cancelled:
                    self.played = self.sink.position()
                self.sink.reset()

    def play(self, command, player, epoch):
        received = 0
        reader = None
        try:
            with self.lock:
                if self.cancelled.is_set():
                    return False
                self.sink = self.sink_factory(self.device)
                self.proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            def read_duration():
                while True:
                    line = self.proc.stderr.readline(8192)
                    if not line: return
                    match = re.search(rb'Duration: (\d{1,3}):(\d{2}):(\d{2}(?:\.\d+)?)', line)
                    if match:
                        hours, minutes, seconds = (float(value) for value in match.groups())
                        player.duration(epoch, hours * 3600 + minutes * 60 + seconds)
            reader = threading.Thread(target=read_duration, name='local-audio-duration', daemon=True)
            reader.start()
            while not self.cancelled.is_set():
                paused, volume = player.controls(epoch)
                self.sink.pause(paused)
                if paused:
                    self.cancelled.wait(.04)
                    continue
                data = self.proc.stdout.read(CHUNK_BYTES)
                if not data:
                    break
                data = data[:len(data) - len(data) % FRAME_BYTES]
                if data:
                    received += len(data)
                    player.started(epoch)
                    if not self.sink.write(scale_pcm(data, volume), self.cancelled):
                        return False
            if self.cancelled.is_set():
                return False
            self.sink.drain(self.cancelled)
            if self.cancelled.is_set():
                return False
            if self.proc.wait(timeout=3) != 0 or not received:
                raise LocalPlaybackError('音频解码失败，请检查平台登录、歌曲权限或网络后重试')
            return True
        finally:
            self.cancel()
            with self.lock:
                proc, sink = self.proc, self.sink
            if proc is not None:
                try: proc.wait(timeout=3)
                except subprocess.TimeoutExpired: pass
                if reader: reader.join(timeout=1)
                proc.stdout.close()
                proc.stderr.close()
            if sink is not None:
                sink.close()

    def position(self):
        with self.lock:
            return self.played if self.cancelled.is_set() else self.sink.position() if self.sink is not None else 0

    def pause(self, value):
        with self.lock:
            if self.sink is not None:
                self.sink.pause(value)


class LocalPlayer:
    def __init__(self, executable, source=None, sink_factory=WindowsAudioSink, session_factory=DecodeSession):
        self.executable, self.source = executable, source or PlatformSource()
        self.sink_factory, self.session_factory = sink_factory, session_factory
        self.lock = threading.RLock()
        self.work = threading.Event()
        self.closed = False
        self.queue, self.current, self.session = [], None, None
        self.status, self.error = 'idle', ''
        self.volume, self.muted, self.device = 50, False, -1
        self.single_repeat = self.list_repeat = self.paused = False
        self.offset, self.epoch = 0.0, 0
        self.thread = None

    def _wake(self):
        self.work.set()
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name='local-audio', daemon=True)
            self.thread.start()

    def _restart(self):
        self.epoch += 1
        if self.session is not None:
            self.session.cancel()
        self.session = None
        self.error = ''
        if self.current is not None and self.status != 'stopped':
            self.status = 'paused' if self.paused else 'loading'
            self._wake()

    def add(self, items):
        if not items:
            raise LocalPlaybackError('歌单为空或暂时无法读取')
        with self.lock:
            if self.closed:
                raise LocalPlaybackError('本机播放器已关闭')
            if len(self.queue) + len(items) + bool(self.current) > MAX_QUEUE:
                raise LocalPlaybackError(f'本机队列最多容纳 {MAX_QUEUE} 首')
            self.queue.extend(items)
            if self.current is None:
                self.current, self.offset = self.queue.pop(0), 0.0
                self.paused, self.status = False, 'loading'
                self._restart()

    def _position(self):
        return self.offset + (self.session.position() if self.session else 0)

    def snapshot(self):
        with self.lock:
            now = []
            if self.current:
                duration = self.current['duration']
                position = self._position()
                now.append({key: self.current[key] for key in ('id', 'name', 'artist', 'platform', 'duration', 'song_id', 'page')})
                now[0].update(playing=True, position=min(duration, position) if duration else position)
            return {'success': True, 'status': self.status, 'error': self.error, 'volume': self.volume,
                    'muted': self.muted, 'device': self.device,
                    'playlist': now + [{**{key: item[key] for key in ('id', 'name', 'artist', 'platform', 'duration', 'song_id', 'page')},
                                        'playing': False, 'queue_index': index} for index, item in enumerate(self.queue)],
                    'playback_modes': {'single_repeat': self.single_repeat, 'playlist_repeat': self.list_repeat}}

    def controls(self, epoch):
        with self.lock:
            return self.paused, 0 if self.muted else self.volume

    def started(self, epoch):
        with self.lock:
            if epoch == self.epoch:
                self.status = 'paused' if self.paused else 'playing'

    def duration(self, epoch, value):
        with self.lock:
            if epoch == self.epoch and self.current and 0 < value <= 604800:
                self.current['duration'] = value

    def command(self, action, data):
        with self.lock:
            if self.closed:
                raise LocalPlaybackError('本机播放器已关闭')
            if action == 'volume':
                value = number(data.get('volume'), 0, 100)
                self.volume = int(value)
            elif action == 'mute':
                if type(data.get('muted')) is not bool:
                    raise LocalPlaybackError('静音参数无效')
                self.muted = data['muted']
            elif action == 'device':
                device = data.get('device')
                if type(device) is not int or device not in {row['id'] for row in devices()}:
                    raise LocalPlaybackError('请选择可用的输出设备')
                self.offset = self._position()
                self.device = device
                self._restart()
            elif action in {'repeat', 'single_repeat'}:
                if action == 'repeat':
                    self.list_repeat = not self.list_repeat
                    if self.list_repeat: self.single_repeat = False
                else:
                    self.single_repeat = not self.single_repeat
                    if self.single_repeat: self.list_repeat = False
            elif action == 'clear':
                self.queue.clear()
            elif action in {'remove', 'promote'}:
                index = data.get('index')
                if type(index) is not int or not 0 <= index < len(self.queue):
                    raise LocalPlaybackError('队列已变化，请刷新后操作')
                item = self.queue.pop(index)
                if action == 'promote': self.queue.insert(0, item)
            elif action == 'skip':
                self._next(False)
            elif action == 'stop':
                self.status, self.offset, self.paused = 'stopped', 0.0, False
                self._restart()
            elif action == 'seek':
                if not self.current or not self.current['duration']:
                    raise LocalPlaybackError('当前歌曲尚未取得时长，暂不能跳转')
                self.offset = float(number(data.get('position'), 0, self.current['duration']))
                self.status = 'loading'
                self._restart()
            elif action in {'pause', 'resume'}:
                if self.current is None:
                    raise LocalPlaybackError('请先添加歌曲到本机队列')
                if action == 'resume' and self.status in {'stopped', 'error'}:
                    self.paused, self.status = False, 'loading'
                    self._restart()
                else:
                    self.paused = action == 'pause'
                    self.status = 'paused' if self.paused else 'playing' if self.session else 'loading'
                    if self.session: self.session.pause(self.paused)
            else:
                raise LocalPlaybackError('不支持的本机播放操作')
        return self.snapshot()

    def _next(self, automatic):
        if automatic and self.single_repeat and self.current:
            pass
        else:
            if self.current and self.list_repeat:
                self.queue.append(self.current)
            self.current = self.queue.pop(0) if self.queue else None
        self.offset, self.paused = 0.0, False
        self.status = 'loading' if self.current else 'idle'
        self._restart()

    def _run(self):
        while True:
            self.work.wait()
            self.work.clear()
            with self.lock:
                if self.closed: return
                if self.current is None or self.status == 'stopped': continue
                item, epoch, offset = dict(self.current), self.epoch, self.offset
                session = self.session_factory(self.sink_factory, self.device)
                self.session = session
            try:
                stage = 'resolve'
                source, duration = self.source.resolve(item)
                # No user-derived strings, signed URLs or exceptions enter logs/UI.
                with self.lock:
                    if epoch != self.epoch or self.closed: continue
                    if isinstance(duration, (int, float)) and math.isfinite(duration) and 0 < duration <= 604800:
                        self.current['duration'] = float(duration)
                command = decoder_command(self.executable, source, offset, item['platform'])
                stage = 'decode'
                complete = session.play(command, self, epoch)
                with self.lock:
                    if complete and epoch == self.epoch and not self.closed:
                        self._next(True)
            except Exception as failure:
                with self.lock:
                    if epoch == self.epoch and not self.closed:
                        self.status = 'error'
                        self.error = str(failure) if isinstance(failure, (LocalPlaybackError, AudioOutputError)) else '本机播放失败，请检查音频设备、平台登录和网络后重试'
                        LOGGER.warning('Local playback failed platform=%s stage=%s item=%s failure=%s',
                                       item['platform'], stage, item['id'][:12], type(failure).__name__)
            finally:
                session.cancel()

    def close(self):
        with self.lock:
            self.closed = True
            self.epoch += 1
            if self.session: self.session.cancel()
            self.work.set()
        if self.thread: self.thread.join(timeout=3)


def register_local_playback(app, player=None):
    """Register only in the Windows Edge process; never in Cloud or Relay actions."""
    from flask import jsonify, request
    if not app.config.get('WINDOWS_EDGE_LOCAL_OPEN'):
        return
    if player is None:
        from config import FFMPEG_PATH
        player = LocalPlayer(FFMPEG_PATH)
    app.extensions['local_audio_player'] = player
    import_slots = threading.BoundedSemaphore(1)
    atexit.register(player.close)

    @app.get('/api/local/playback')
    def local_snapshot():
        return jsonify(player.snapshot())

    @app.get('/api/local/devices')
    def local_devices():
        try: return jsonify(success=True, devices=devices())
        except AudioOutputError: return jsonify(success=False, error='无法读取 Windows 音频设备'), 503

    @app.post('/api/local/playback/<action>')
    def local_command(action):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(success=False, error='请提交有效的播放参数'), 400
        try:
            fields = {'import': {'platform', 'playlist_id'}, 'volume': {'volume'}, 'mute': {'muted'},
                      'device': {'device'}, 'remove': {'index'}, 'promote': {'index'}, 'seek': {'position'},
                      **{name: set() for name in ('pause', 'resume', 'skip', 'stop', 'clear', 'repeat', 'single_repeat')}}
            if action != 'add' and (action not in fields or set(data) - fields[action]):
                raise LocalPlaybackError('本机播放参数无效')
            if action == 'add':
                player.add([track(data)])
            elif action == 'import':
                platform, playlist_id = data.get('platform'), data.get('playlist_id')
                if not isinstance(platform, str) or platform not in {'wy', 'qq', 'bili'} or not isinstance(playlist_id, str) or not re.fullmatch(r'[0-9]{1,32}', playlist_id):
                    raise LocalPlaybackError('歌单或收藏夹参数无效')
                if not import_slots.acquire(blocking=False):
                    return jsonify(success=False, error='已有歌单正在导入，请稍后重试'), 429
                try: player.add(player.source.playlist(platform, playlist_id))
                finally: import_slots.release()
            else:
                player.command(action, data)
            return jsonify(player.snapshot())
        except (LocalPlaybackError, AudioOutputError) as failure:
            return jsonify(success=False, error=str(failure)), 400
        except Exception as failure:
            LOGGER.warning('Local playback command failed: %s', type(failure).__name__)
            return jsonify(success=False, error='本机播放操作未完成，请检查平台状态后重试'), 502
