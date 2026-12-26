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
        item={"type":"message","id":"msg_fixture","role":"assistant","content":[{"type":"output_text","text":"Synthetic audio accepted"}]}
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
                start=starter.call('thread/start',dict(cwd=temp,ephemeral=True,model=slug,modelProvider="loopback",approvalPolicy="never",sandbox="read-only"))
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
    record=srv.requests[-1]
    items=[v for x in record['input'] if x.get('role')=='user' for v in x['content']]
    print('response input types',[x.get('type') for x in items][-8:])
    assert expected.encode('ascii') in json.dumps(items).encode(), 'Audio missing'
    print("Recording arrived intact, verified. Requests:",len(srv.requests))

if __name__=='__main__':
 with server() as (d,srv,watch,tid):
    t=voice.choose(tid)
    assert t['id']==tid
    pcm=sample()
    voice.show=lambda *a:None
    voice.target=lambda x:'fake'
    voice.send('%test','fake',t,pcm)
    verify(srv,watch,voice.inputs(pcm)[1]['url'])
