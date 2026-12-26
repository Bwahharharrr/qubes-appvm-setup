"""Check the target setup without recording, playing audio or starting a turn."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import voice
import websockets

print('websockets', websockets.__version__)
def require(condition, message):
    if not condition:
        raise SystemExit(message)

for cmd in (voice.TMUX,voice.CAPTURE[0],voice.PLAY[0],'/usr/bin/ps','/usr/bin/ffmpeg'):
    require(Path(cmd).is_file(), 'Missing '+cmd)
subprocess.run([voice.TMUX,'source-file','-n',str(voice.HERE/'tmux.conf')],check=True)
sources=subprocess.check_output(['pactl','list','short','sources'],text=True)
device=next(a.split('=',1)[1] for a in voice.CAPTURE if a.startswith('--device='))
require(device in {s.split()[1] for s in sources.splitlines() if s.strip()},
        'Configured microphone not found. Check pactl list short sources.')
require(not device.endswith('.monitor'), 'Choose a microphone, not a playback monitor.')
print('Capture source present:',device,'(check permission and real signal separately)')
pcm=bytes(voice.BPS*92)
require(voice.inputs(pcm)[1]['url'].startswith('data:audio/ogg;base64,T2dnUw'), 'Check ffmpeg and libopus.')
print('92-second synthetic recording encoded locally.')

# Block every actual request here. Simulate a pane change before send.
with patch.object(voice,'Client') as client, patch.object(voice,'target',return_value='changed'):
    chat=dict(id='test',cwd='/tmp')
    stub=client.return_value.__enter__.return_value
    stub.confirm.return_value=chat
    try:
        voice.send('%1','original',chat,pcm[:voice.BPS])
    except voice.Problem as err:
        require('target changed' in str(err),str(err))
    else:
        raise SystemExit('Destination guard failed.')
    stub.call.assert_not_called()
print('Changed pane prevented delivery.')

with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['codex','app-server','generate-json-schema','--experimental','--out',tmp],check=True)
    schema=json.loads((Path(tmp)/'v2/TurnStartParams.json').read_text())
    variants=schema['definitions']['UserInput']['oneOf']
    require(any('audio' in v.get('properties',{}).get('type',{}).get('enum',[]) and
                any('url' in item.get('properties',{}) for item in v.get('anyOf',[])) for v in variants),
            'Check the installed turn/start schema for audio URL input before enabling.')
require(voice.SOCKET.is_socket(),'Open the intended Codex chat and check the shared control socket.')
with voice.Client() as client:
    models={m['id'] for m in client.items('model/list') if 'audio' in m.get('inputModalities',[])}
    available=0
    for tid in client.items('thread/loaded/list'):
        t=client.read(tid)
        if (t.get('model') in models and t.get('canAcceptDirectInput') and
            not t.get('ephemeral') and not t.get('parentThreadId') and t['status']['type'] in ('idle','active')):
            available+=1
    require(available,'No eligible chat. Check the intended chat and its model.')
print('Compatible loaded chats:',available,'Check the intended destination on the popup.')
