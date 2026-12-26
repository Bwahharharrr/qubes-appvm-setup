import os,shutil,subprocess,sys,time,threading,json,base64,http.server,tempfile,contextlib
from pathlib import Path
base=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(base/'direct'))
import voice
class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        n=int(self.headers['Content-Length'])
        payload=self.rfile.read(n)
        if self.headers.get("Content-Encoding")=='zstd':
            payload=subprocess.check_output(["zstd","-dc"],input=payload)
        obj=json.loads(payload)
        self.server.requests.append(obj)
        transcribing=any(v.get("type")=="input_audio" for x in obj["input"] for v in x.get("content",[]))
        answer=json.dumps({"transcript":"Checking a test voice message for the terminal."}) if transcribing else "Synthetic text accepted"
        item={"type":"message","id":"msg_fixture","role":"assistant","content":[{"type":"output_text","text":answer}]}
        events=[{"type":"response.created","response":{"id":"resp_local","status":"in_progress","output":[]}},{"type":"response.output_item.done","item":item,"output_index":0},{"type":"response.completed","response":{"id":"resp_local","status":"completed","output":[item]}}]
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.send_header("Connection","close")
        self.end_headers()
        for x in events:self.wfile.write(("event: "+x['type']+"\ndata: "+json.dumps(x)+"\n\n").encode())
        self.wfile.flush()

@contextlib.contextmanager
def server():
    with tempfile.TemporaryDirectory(prefix="voice-test-",dir="/tmp") as temp:
        d=Path(temp)
        srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),Mock)
        srv.requests=[]
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        home=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')
        models=json.loads((home/'models_cache.json').read_text())['models']
        model=next((m for m in models if 'audio' in m.get('input_modalities',[]) and m.get('slug')),None)
        assert model, 'No audio model in local CLI cache. Check the signed-in CLI and its current catalogue.'
        slug=model['slug']
        codex=shutil.which('codex')
        assert codex, 'Add the installed Codex CLI to PATH.'
        model['supported_in_api']=True
        model['supports_websockets']=False
        (d/'catalog.json').write_text(json.dumps({"models":[model]}))
        (d/'config.toml').write_text(f"""model = {json.dumps(slug)}
model_provider = "loopback"
model_catalog_json = "{d}/catalog.json"
web_search = "disabled"
[model_providers.loopback]
name = "Loopback"
base_url = "http://127.0.0.1:{srv.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
""")
        voice.SOCKET=d/'probe.sock'
        (d/'app-server-control').mkdir()
        (d/'app-server-control/app-server-control.sock').symlink_to(voice.SOCKET)
        env=dict(PATH='/usr/bin:/bin',HOME=temp,CODEX_HOME=temp,LANG='C.UTF-8',NO_PROXY='127.0.0.1,localhost')
        with open(d/'errors','wb') as err:
            child=subprocess.Popen([codex,'app-server','--listen','unix://'+str(voice.SOCKET)],env=env,cwd=d,stderr=err,stdout=subprocess.DEVNULL,stdin=subprocess.DEVNULL)
        try:
            for _ in range(90):
                if voice.SOCKET.exists() or child.poll() is not None:break
                time.sleep(.10)
            with voice.Client() as starter:
                start=starter.call('thread/start',dict(cwd=temp,ephemeral=False,model=slug,modelProvider="loopback",approvalPolicy="never",sandbox="read-only"))
                tid=start['thread']['id']
                print('throwaway thread',start['modelProvider'],start['model'])
                assert start['modelProvider']=='loopback'
                print('supported?',[(m['id'],m.get("inputModalities")) for m in starter.items('model/list')][:2])
                yield temp,srv,starter,tid
        except Exception:
            print((d/'errors').read_text(errors='replace')[-500:])
            raise
        finally:
            child.terminate()
            try:child.wait(timeout=4)
            except subprocess.TimeoutExpired:child.kill();child.wait()
            srv.shutdown();srv.server_close()

def sample():
    a=subprocess.check_output(['espeak-ng','-v','en-gb','-s','150','--stdout','Checking a test voice message for the terminal.'])
    return subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i','pipe:0','-ar','16000','-ac','1','-f','s16le','pipe:1'],input=a)

def feed_long(paced):
    """Replace parec in the disposable server only. No microphone access."""
    import hashlib
    block=voice.BPS//20
    cycle=Path("sample.raw").read_bytes().ljust(9*voice.BPS,b"\0")
    assert len(cycle)==9*voice.BPS
    digest=hashlib.sha256()
    started=time.monotonic()
    for index in range(31*60*20):
        pos=(index*block)%len(cycle)
        data=bytes(block) if 11*60<=index//20<13*60 else cycle[pos:pos+block]
        digest.update(data)
        if paced:
            time.sleep(max(0,started+(index+1)/20-time.monotonic()))
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    Path("sent.sha").write_text(digest.hexdigest())
    time.sleep(90)  # Keep the pipe open until the synthetic stop key.

def verify_long(srv):
    assert len(srv.requests)==1, 'Expected one delivery and no transcription turn'
    user=[x for x in srv.requests[0]['input'] if x.get('role')=='user'][-1]['content']
    assert [x['type'] for x in user]==['input_text']+['input_audio']*3
    assert user[0]['text']=='Voice message (31:00)'
    durations=[]
    for item in user[1:]:
        prefix,data=item['audio_url'].split(',',1)
        assert prefix=='data:audio/ogg;base64'
        raw=base64.b64decode(data,validate=True)
        # Opus timestamps use 48 kHz. Remove the encoder's initial delay.
        header=raw.index(b'OpusHead')
        delay=int.from_bytes(raw[header+10:header+12],'little')
        end=raw.rindex(b'OggS')+6
        durations.append((int.from_bytes(raw[end:end+8],'little')-delay)/48000)
    assert durations==[900,900,60],durations
    print('A sent one message with three complete clips (15, 15, 1 minute) and no transcript request.')

def verify(srv,watch,expected):
    methods=set()
    while True:
        e=json.loads(watch.ws.recv(timeout=9))
        method=e.get('method','')
        methods.add(method)
        if method=='turn/completed':
            print('other client saw turn',e['params']['turn']['status'],'user and reply events', 'item/completed' in methods)
            if e['params']['turn']['status']!='completed':print(str(e['params']['turn'].get('error'))[:190])
            break
    assert len(srv.requests)==2
    first,second=srv.requests
    assert not first.get("tools")
    assert first["text"]["format"]["schema"]==voice.TRANSCRIPT_SCHEMA
    assert expected.encode("ascii") in json.dumps(first["input"]).encode()
    assert "input_audio" not in json.dumps(second["input"])
    items=[v for x in second['input'] if x.get('role')=='user' for v in x['content']]
    notes=[x['text'] for x in items if x.get("text","").startswith("Voice transcript (")]
    assert len(notes)==1 and notes[0].splitlines()[-1]=="Checking a test voice message for the terminal."
    print("Verified one tool-free audio request, then one visible text-only request.")

if __name__=='__main__' and sys.argv[1:] in (['--continuous'],['--accelerated']):
    feed_long(sys.argv[1]=='--continuous')
elif __name__=='__main__':
 with server() as (d,srv,watch,tid):
    t=voice.choose(tid)
    assert t['id']==tid
    pcm=sample()
    voice.show=lambda *a:None
    voice.preview=lambda title,text:True
    voice.target=lambda x:'fake'
    assert voice.submit('%test','fake',t,pcm)
    verify(srv,watch,voice.encode(pcm,False)['url'])
