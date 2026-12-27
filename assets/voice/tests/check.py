"""Check the target setup without recording, playing audio or starting a turn."""
import json
import os
import re
import shutil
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

mac=sys.platform=="darwin"
for cmd in (voice.TMUX,voice.CAPTURE[0],voice.PLAY[0],
            "/bin/ps" if mac else "/usr/bin/ps", voice.FFMPEG if mac else "/usr/bin/ffmpeg"):
    require(Path(cmd).is_file() and os.access(cmd,os.X_OK), 'Missing '+cmd)
# Syntax checks, too, must use a private tmux server rather than the user's.
with tempfile.TemporaryDirectory(prefix="voice-config-",dir="/tmp") as tmp:
    subprocess.run([voice.TMUX,'-S',str(Path(tmp)/'check.sock'),'-f','/dev/null',
                    'new-session','-d','sleep 5',';','source-file','-n',str(voice.HERE/'tmux.conf'),
                    ';','kill-server'],check=True,
                   env=dict(HOME=tmp,SHELL='/bin/sh',PATH='/usr/bin:/bin',TERM='xterm-256color'))
if mac:
    helper=str(voice.HERE/'macos_audio')
    require(voice.CAPTURE==[helper,'record'] and voice.PLAY==[helper,'play'],
            'Expected the installed local macOS audio helper.')
    info=json.loads(subprocess.check_output([helper,'status'],timeout=8))
    require(info.get('permission') in ('authorized','denied','restricted','notDetermined','unknown')
            and type(info.get('input')) is bool and type(info.get('output')) is bool,
            'Invalid audio status.')
    print('macOS device presence (input, output):',info['input'],info['output'],
          'Permission:',info['permission'],'(no capture or playback)')
else:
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
with patch.object(voice,"CLIP",4), patch.object(voice,"Client"), patch.object(voice,"checked_chat"), \
        patch.object(voice,"transcribe_clip",side_effect=["one",voice.Problem("Failed second clip")]) as clip, \
        patch.object(voice,"preview") as preview, patch.object(voice,"deliver") as send, patch.object(voice,"show"):
    try:
        voice.submit("%1",None,dict(id="x",cwd="/tmp"),b"01234567")
    except voice.Problem:
        require(clip.call_count==2,"Expected one attempt per transcript clip.")
    else:
        raise SystemExit("Missing transcript clip accepted")
    preview.assert_not_called()
    send.assert_not_called()
print("Ordered clips, failed second clip and preview cancellation verified.")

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

class Probe(voice.Client):
    def call(self, method, params):
        require(method in ('initialize','model/list','thread/loaded/list') or
                (method=='thread/read' and params.get('includeTurns') is False),
                'Only metadata requests are allowed on the shared server.')
        result=super().call(method,params)
        if method=='initialize':
            self.agent=result.get('userAgent','')
        return result


def server_version(agent):
    match=re.match(r'(?:voice_note|codex-tui)/(\d+\.\d+\.\d+)(?: |$)',agent)
    return match.group(1) if match else None


for name in ('codex-tui','voice_note'):
    require(server_version(name+'/0.180.0 (Mac OS)')=='0.180.0','Unknown Codex server identity.')
for agent in ('other/0.180.0','unrelated codex-tui/0.180.0','voice_note/0.180.0-beta','codex-tui/0.180'):
    require(server_version(agent) is None,'Ambiguous server version accepted.')


def schema_binary(agent):
    cli=shutil.which('codex')
    require(cli,'Add the installed Codex CLI to PATH.')
    if not mac:
        return Path(cli)
    live=server_version(agent)
    require(live,'Cannot identify the running Codex app-server version.')
    choices=[]
    # A managed daemon may be newer than the Homebrew client. Inspect the
    # opened socket and accept packages only inside this user's release tree.
    probe=subprocess.run([cli,'app-server','daemon','version'],stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL,timeout=10)
    if probe.returncode==0:
        info=json.loads(probe.stdout)
        require(info.get('appServerVersion')==live and
                Path(info['socketPath']).resolve()==voice.SOCKET.resolve(),
                'Codex daemon version or socket changed during the check.')
        if info.get('managedCodexVersion')==live and info.get('managedCodexPath'):
            path=Path(info['managedCodexPath']).resolve(strict=True)
            root=Path.home().resolve()/'.codex/packages/app-server-daemon/releases'
            require(path.is_relative_to(root) and path.parts[-2:]==('bin','codex')
                    and path.stat().st_uid==os.getuid() and not path.stat().st_mode & 0o022,
                    'Unexpected managed Codex executable.')
            choices.append(path)
    choices.append(Path(cli))
    for path in choices:
        out=subprocess.check_output([path,'--version'],text=True,stderr=subprocess.DEVNULL,timeout=8)
        if out.strip()=='codex-cli '+live:
            return path
    raise SystemExit('No installed CLI matches the running Codex server version.')


require(voice.SOCKET.is_socket(),'Open the intended Codex chat and check the shared control socket.')
with Probe() as client:
    codex=schema_binary(client.agent)
    models={m['id'] for m in client.items('model/list') if 'audio' in m.get('inputModalities',[])}
    available=0
    for tid in client.items('thread/loaded/list'):
        t=client.read(tid)
        if (t.get('model') in models and t.get('canAcceptDirectInput') and
            not t.get('ephemeral') and not t.get('parentThreadId') and t['status']['type'] in ('idle','active')):
            available+=1
    require(available,'No eligible chat. Check the intended chat and its model.')
print('Compatible loaded chats:',available,'Check the intended destination in the panel.')

with tempfile.TemporaryDirectory(prefix="voice-schema-",dir="/tmp") as tmp:
    env=dict(HOME=tmp,CODEX_HOME=tmp,PATH=os.environ["PATH"])
    subprocess.run([codex,'app-server','generate-json-schema','--experimental','--out',tmp],
                   env=env,cwd=tmp,timeout=30,check=True,stderr=subprocess.DEVNULL)
    schema=json.loads((Path(tmp)/'v2/TurnStartParams.json').read_text())
    thread=json.loads((Path(tmp)/'v2/ThreadStartParams.json').read_text())
    require('isolatedDynamicTools' in thread['properties'] and 'outputSchema' in schema['properties'],
            'Update Codex for isolated transcription before enabling.')
    variants=schema['definitions']['UserInput']['oneOf']
    require(any('audio' in v.get('properties',{}).get('type',{}).get('enum',[]) and
                any('url' in item.get('properties',{}) for item in v.get('anyOf',[])) for v in variants),
            'Check the installed turn/start schema for audio URL input before enabling.')
