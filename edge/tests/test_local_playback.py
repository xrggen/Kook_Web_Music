import threading
import time
import unittest
from array import array
from unittest import mock

from flask import Flask

from edge.audio_output import scale_pcm
from edge.local_access import register_local_access
from edge.local_playback import LocalPlayer, LocalPlaybackError, decoder_command, register_local_playback, track


def eventually(predicate):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if predicate(): return
        time.sleep(.005)
    raise AssertionError('Local playback state did not settle')


class FakeSession:
    sessions = None

    def __init__(self, sink, device):
        self.cancelled, self.finished = threading.Event(), threading.Event()
        self.playing = False
        self.paused = False
        self.seconds = 2.25
        self.command = None
        self.sessions.append(self)

    def play(self, command, player, epoch):
        self.playing, self.command = True, command
        player.started(epoch)
        while not self.cancelled.wait(.005):
            if self.finished.is_set(): return True
        return False

    def cancel(self): self.cancelled.set()
    def position(self): return self.seconds
    def pause(self, value): self.paused = value


class LocalPlayerTests(unittest.TestCase):
    def setUp(self):
        self.sessions = []
        self.factory = type('Session', (FakeSession,), {'sessions': self.sessions})
        self.source = mock.Mock()
        self.source.resolve.side_effect = lambda item: ('https://media.example.invalid/audio', 120)
        self.player = LocalPlayer('synthetic-ffmpeg', self.source, session_factory=self.factory)
        self.addCleanup(self.player.close)
        self.command = mock.patch('edge.local_playback.decoder_command', side_effect=lambda exe, url, offset, platform: [exe, offset, platform])
        self.command.start(); self.addCleanup(self.command.stop)

    def add(self, number=1):
        self.player.add([track({'song_id': str(number), 'song_name': f'Song {number}', 'platform': 'wy'})])

    def playing(self):
        eventually(lambda: self.player.snapshot()['status'] == 'playing')

    def test_no_bot_or_channel_is_needed_and_queue_metadata_contains_no_media_sources(self):
        self.add(); self.playing(); self.add(2)
        body = self.player.snapshot()
        self.assertEqual(['Song 1', 'Song 2'], [row['name'] for row in body['playlist']])
        self.assertEqual(0, body['playlist'][1]['queue_index'])
        self.assertEqual(2.25, body['playlist'][0]['position'])
        self.assertNotIn('http', str(body))
        self.assertNotIn('guild_id', body)
        self.player.command('clear', {})
        self.assertEqual(1, len(self.player.snapshot()['playlist']))

    def test_pause_resume_seek_and_stop_only_cancel_the_owned_decoder(self):
        self.add(); self.playing(); first = self.sessions[0]
        self.player.command('pause', {}); self.assertTrue(first.paused)
        self.assertEqual('paused', self.player.snapshot()['status'])
        self.player.command('resume', {}); self.assertFalse(first.paused)
        self.player.command('seek', {'position': 60.5})
        eventually(lambda: len(self.sessions) == 2 and self.sessions[-1].playing)
        self.assertTrue(first.cancelled.is_set())
        self.assertEqual(60.5, self.sessions[-1].command[1])
        self.player.command('stop', {})
        self.assertEqual('stopped', self.player.snapshot()['status'])
        self.assertEqual(0, self.player.snapshot()['playlist'][0]['position'])
        self.player.command('resume', {}); self.playing()
        self.assertEqual(0, self.sessions[-1].command[1])

    def test_single_and_list_repeat_are_exclusive_and_manual_skip_exits_single_repeat(self):
        self.add(); self.playing(); self.add(2)
        self.player.command('single_repeat', {})
        first = self.sessions[0]; first.finished.set()
        eventually(lambda: len(self.sessions) == 2 and self.sessions[-1].playing)
        self.assertEqual('Song 1', self.player.snapshot()['playlist'][0]['name'])
        self.player.command('skip', {})
        eventually(lambda: len(self.sessions) == 3 and self.sessions[-1].playing)
        self.assertEqual('Song 2', self.player.snapshot()['playlist'][0]['name'])
        self.player.command('repeat', {})
        self.assertEqual({'single_repeat': False, 'playlist_repeat': True}, self.player.snapshot()['playback_modes'])
        self.sessions[-1].finished.set()
        eventually(lambda: len(self.sessions) == 4 and self.sessions[-1].playing)
        self.assertEqual('Song 2', self.player.snapshot()['playlist'][0]['name'])

    def test_promote_remove_and_capacity_do_not_replace_the_current_track(self):
        self.add(); self.playing(); self.add(2); self.add(3)
        self.player.command('promote', {'index': 1})
        self.assertEqual(['Song 1', 'Song 3', 'Song 2'], [row['name'] for row in self.player.snapshot()['playlist']])
        self.player.command('remove', {'index': 1})
        with self.assertRaises(LocalPlaybackError): self.player.command('remove', {'index': 9})
        with mock.patch('edge.local_playback.MAX_QUEUE', 2):
            with self.assertRaises(LocalPlaybackError): self.add(4)
        self.assertEqual(['Song 1', 'Song 3'], [row['name'] for row in self.player.snapshot()['playlist']])

    def test_stopping_during_resolution_prevents_late_audio_and_close_stops_the_worker(self):
        gate, entered = threading.Event(), threading.Event()
        def resolve(item):
            entered.set(); gate.wait(2)
            return 'https://media.example.invalid/audio', 120
        self.source.resolve.side_effect = resolve
        self.add(); self.assertTrue(entered.wait(1))
        self.player.command('stop', {}); gate.set()
        eventually(lambda: self.sessions[0].cancelled.is_set())
        self.assertFalse(self.sessions[0].playing)
        self.player.close(); self.assertFalse(self.player.thread.is_alive())

    def test_failed_resolution_stops_without_repeating_or_exposing_exception_values(self):
        self.source.resolve.side_effect = RuntimeError('synthetic-private-source-not-for-ui')
        self.add(); eventually(lambda: self.player.snapshot()['status'] == 'error')
        self.assertNotIn('synthetic-private', self.player.snapshot()['error'])
        self.assertEqual(1, self.source.resolve.call_count)
        self.assertFalse(any(row.playing for row in self.sessions))

    def test_volume_mute_and_device_changes_preserve_the_queue_and_use_played_position(self):
        self.add(); self.playing()
        self.player.command('volume', {'volume': 23}); self.player.command('mute', {'muted': True})
        self.assertEqual((False, 0), self.player.controls(self.player.epoch))
        self.player.command('mute', {'muted': False})
        self.assertEqual((False, 23), self.player.controls(self.player.epoch))
        with mock.patch('edge.local_playback.devices', return_value=[{'id': -1}, {'id': 2}]):
            self.player.command('device', {'device': 2})
            eventually(lambda: len(self.sessions) == 2 and self.sessions[-1].playing)
            self.assertEqual(2.25, self.sessions[-1].command[1])
            with self.assertRaises(LocalPlaybackError): self.player.command('device', {'device': 3})
        self.assertEqual('Song 1', self.player.snapshot()['playlist'][0]['name'])


class LocalBoundaryTests(unittest.TestCase):
    def test_local_routes_are_absent_from_other_roles_and_reject_cross_site_access(self):
        absent = Flask('absent'); player = mock.Mock()
        register_local_playback(absent, player)
        self.assertEqual(404, absent.test_client().get('/api/local/playback').status_code)
        app = Flask('desktop'); app.config['WINDOWS_EDGE_LOCAL_OPEN'] = True
        register_local_access(app); register_local_playback(app, player)
        player.snapshot.return_value = {'success': True, 'playlist': []}
        client = app.test_client()
        self.assertEqual(200, client.get('/api/local/playback').status_code)
        self.assertEqual(403, client.post('/api/local/playback/stop', json={}, headers={'Origin': 'https://foreign.invalid'}).status_code)
        self.assertEqual(403, client.get('/api/local/playback', environ_overrides={'REMOTE_ADDR': '192.0.2.1'}).status_code)
        self.assertEqual(400, client.post('/api/local/playback/add', json={'song_id': 'http://127.0.0.1/private'}).status_code)
        player.add.assert_not_called(); player.command.assert_not_called()
        from shared.relay_protocol import ACTIONS
        self.assertFalse(any(name.startswith('local.') for name in ACTIONS))

    def test_tracks_and_decoder_cannot_accept_arbitrary_files_urls_options_or_invalid_numbers(self):
        for value in ({'song_id': '../bad'}, {'song_id': '123', 'url': 'https://foreign.invalid'},
                      {'song_id': True}, {'song_id': '123', 'platform': []}, {'song_id': '123', 'page': 1.5}):
            with self.assertRaises(LocalPlaybackError): track(value)
        for value in ('file:///C:/private/file', 'pipe:0', 'http://127.0.0.1/private'):
            with self.assertRaises(ValueError): decoder_command('ffmpeg', value, 0, 'wy')
        command = decoder_command('ffmpeg', 'https://audio.example.invalid/a?value=a&second=b', 12.5, 'bili')
        self.assertIn('https://audio.example.invalid/a?value=a&second=b', command)
        self.assertNotIn('-filter:a', command)
        with self.assertRaises(ValueError): decoder_command('ffmpeg', 'https://audio.example.invalid/a', float('nan'), 'wy')

    def test_pcm_gain_is_per_player_and_never_overflows(self):
        samples = array('h', [-32768, -1, 0, 32767])
        self.assertEqual([-16384, 0, 0, 16383], list(array('h', scale_pcm(samples.tobytes(), 50))))
        self.assertEqual(bytes(8), scale_pcm(samples.tobytes(), 0))
        self.assertEqual(samples.tobytes(), scale_pcm(samples.tobytes(), 100))
