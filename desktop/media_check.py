"""Exercise the shipped media tools without files, networking, or system FFmpeg."""
import json
import os
from pathlib import Path
import subprocess

try:
    from process_options import background_process_options
except ImportError:
    from windows.process_options import background_process_options


def check_media(resource_root):
    folder = Path(resource_root) / 'windows' / 'ffmpeg' / 'bin'
    environment = os.environ.copy()
    environment['PATH'] = str(folder) + os.pathsep + str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32')
    def run(tool, *args, data=None):
        result = subprocess.run([str(folder / tool), *args], input=data, capture_output=True,
                                timeout=15, check=True, env=environment, **background_process_options())
        return result.stdout
    wav = run('ffmpeg.exe', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
              '-t', '0.05', '-c:a', 'pcm_s16le', '-f', 'wav', 'pipe:1')
    result = json.loads(run('ffprobe.exe', '-v', 'error', '-show_entries', 'stream=codec_name,sample_rate',
                            '-of', 'json', '-i', 'pipe:0', data=wav))
    if not any(row.get('codec_name') == 'pcm_s16le' and row.get('sample_rate') == '48000' for row in result.get('streams', [])):
        raise ValueError('Bundled media probe failed')
    opus = run('ffmpeg.exe', '-v', 'error', '-i', 'pipe:0', '-c:a', 'libopus', '-f', 'ogg', 'pipe:1', data=wav)
    if not opus.startswith(b'OggS'):
        raise ValueError('Bundled Opus encoder failed')
