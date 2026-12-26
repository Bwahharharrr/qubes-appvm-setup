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
require(voice.encode(pcm,True)['url'].startswith('data:audio/ogg;base64,T2dnUw'), 'Check ffmpeg and libopus.')
print('92-second synthetic recording encoded locally.')

# Bad output can never be handed to a working thread.
for bad in ("", "{}", "raw reply", '{"transcript":""}', '{"transcript":"[unclear]"}',
            '{"transcript":"x","extra":true}', json.dumps({"transcript":"bad"+chr(27)+"[J"})):
    try:
        voice.transcript_result({"status":"completed","items":[dict(type="agentMessage",text=bad)]})
    except voice.Problem:
        continue
    raise SystemExit("Malformed or silent transcript accepted")
with patch.object(voice,"Client") as client:
    fake=client.return_value.__enter__.return_value
    fake.call.return_value=dict(thread={"id":"temporary","ephemeral":True},isolatedDynamicTools=False)
    try:
        voice.transcribe_clip(dict(id="test",model="demo",modelProvider="loopback"),{})
    except voice.Problem:
        pass
    else:
        raise SystemExit("Unisolated thread accepted")
    require([call.args[0] for call in fake.call.call_args_list]==["thread/start","thread/unsubscribe"],
            "Audio sent without isolation")
print("Silence, invalid output and missing isolation blocked.")

# A multi-clip note must have one ordered transcript or no delivery.
with patch.object(voice,"CLIP",4), patch.object(voice,"Client"), patch.object(voice,"checked_chat"), patch.object(voice,"transcribe_clip",side_effect=["one","two"]):
    require(voice.transcribe(None,None,None,b"01234567",lambda *_:None)=="one\n\ntwo",
            "Clips were not joined in order.")
with patch.object(voice,"transcribe",return_value="Only a preview"), patch.object(voice,"preview",return_value=False), patch.object(voice,"deliver") as send, patch.object(voice,"show"):
    require(not voice.submit("%1",None,dict(id="x",cwd="/tmp"),b"00"),"Preview cancel failed")
    send.assert_not_called()
print("Ordered clips and preview cancellation verified.")

# Each direct send encodes every clip in order before one delivery. A failed
# conversion must never deliver just the first part of a long voice note.
for requested in (False,True):
    with patch.object(voice,"CLIP",4), patch.object(voice,"deliver") as send, \
            patch.object(voice,"encode",side_effect=lambda part,_:bytes(part)) as encode:
        voice.send_direct("%1",None,None,b"0123456789",lambda *_:None,request_transcript=requested)
        send.assert_called_once()
        title,*clips=send.call_args.args[3]
        require((voice.DIRECT_REQUEST in title["text"])==requested,"Wrong direct send option")
        require(clips==[b"0123",b"4567",b"89"],"Incomplete or reordered audio clips")
        send.reset_mock()
        encode.side_effect=[b"0123",voice.Problem("Synthetic conversion failure")]
        try:
            voice.send_direct("%1",None,None,b"0123456789",lambda *_:None,request_transcript=requested)
        except voice.Problem:
            pass
        else:
            raise SystemExit("Missed clip conversion failure")
        send.assert_not_called()
print("A and D preserve clip order and block partial delivery on conversion failure.")

# Block every actual request here. Simulate a pane change before send.
with patch.object(voice,'Client') as client, patch.object(voice,'target',return_value='changed'):
    chat=dict(id='test',cwd='/tmp')
    stub=client.return_value.__enter__.return_value
    stub.confirm.return_value=chat
    try:
        voice.send_direct('%1','original',chat,pcm[:voice.BPS],lambda *_:None)
    except voice.Problem as err:
        require('target changed' in str(err),str(err))
    else:
        raise SystemExit('Destination guard failed.')
    stub.call.assert_not_called()
print('Changed pane prevented delivery.')

with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['codex','app-server','generate-json-schema','--experimental','--out',tmp],check=True)
    schema=json.loads((Path(tmp)/'v2/TurnStartParams.json').read_text())
    thread=json.loads((Path(tmp)/'v2/ThreadStartParams.json').read_text())
    require('isolatedDynamicTools' in thread['properties'] and 'outputSchema' in schema['properties'],
            'Update Codex for isolated transcription before enabling.')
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
print('Compatible loaded chats:',available,'Check the intended destination in the panel.')
