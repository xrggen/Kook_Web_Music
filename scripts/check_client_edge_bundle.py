"""Verify a newly built, credential-free Client Edge distribution before delivery."""
import argparse
import json
from pathlib import Path
import struct


def verify(folder):
    folder=Path(folder).resolve()
    exe=folder/'KookMusicClientEdge.exe'
    raw=exe.read_bytes()
    pe=struct.unpack_from('<I',raw,0x3c)[0]
    if raw[pe:pe+4]!=b'PE\0\0' or struct.unpack_from('<H',raw,pe+24+68)[0]!=2:
        raise ValueError('Expected Windows GUI subsystem; console flashes are not acceptable')
    files=[]
    for item in folder.rglob('*'):
        if item.is_symlink() or item.is_junction():raise ValueError('Linked release asset')
        if not item.is_file():continue
        relative=item.relative_to(folder).as_posix()
        lower=relative.lower()
        if item.suffix.lower() in {'.pem','.key','.pfx','.p12','.env','.db','.sqlite3','.log','.dpapi'}:
            raise ValueError('Protected/runtime file in distribution: '+relative)
        if any(part in {'node_modules','ffmpeg','cookie','userdata','cloud','edge','kookvoice'} for part in Path(lower).parts):
            raise ValueError('Hosted component/runtime data in distribution: '+relative)
        if item.name.lower() in {'node.exe','ffmpeg.exe','ffprobe.exe'}:raise ValueError('Playback component included')
        files.append(relative)
    root=Path(__file__).resolve().parents[1]
    for asset in ['client_edge/ui/index.html','client_edge/ui/app.js','client_edge/ui/app.css','client_edge/ui/icons.js',
                  'desktop/ui/app.css','desktop/ui/playback-clock.js','windows/static/js/channel-picker.js','windows/static/js/favorites.js']:
        if (folder/'_internal'/asset).read_bytes()!=(root/asset).read_bytes():raise ValueError('Stale packaged asset: '+asset)
    return {'files':len(files),'bytes':sum((folder/p).stat().st_size for p in files),'gui_subsystem':True,
            'hosted_components':False,'protected_files':False,'assets_match':True}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('folder');args=parser.parse_args()
    print(json.dumps(verify(args.folder),ensure_ascii=False))
