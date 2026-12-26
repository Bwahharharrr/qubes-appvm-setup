import os,termios,struct,subprocess,pathlib,sys,fcntl,time,select,re,pty,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from trial import server,voice,sample,verify,base
with server() as (where,srv,watch,tid):
 D=Path(where)
 os.chdir(D)
 (D/'codex').symlink_to('/usr/bin/python3')
 (D/'pane.py').write_text("""import os,tty
tty.setraw(0)
os.write(1,b'\\033[?2004hready')
while True:
 data=os.read(0,65536)
 if not data:break
 with open("pane-input","ab") as f:f.write(data)
""")
 pcm=sample()
 (D/'sample.raw').write_bytes(pcm)
 (D/'test.py').write_text(f'''import sys,os
from pathlib import Path
sys.path.insert(0,{str(base/'direct')!r})
import voice
D=Path(__file__).parent
voice.SOCKET=D/'probe.sock'
assert str(voice.SOCKET).startswith('/tmp/voice-test-')
voice.CAPTURE=['/usr/bin/python3','-c','import sys,time;sys.stdout.buffer.write(open(sys.argv[1],"rb").read());sys.stdout.buffer.flush();time.sleep(60)',str(D/'sample.raw')]
voice.PLAY=['/usr/bin/python3','-c','import sys;open(sys.argv[1],"wb").write(sys.stdin.buffer.read())',str(D/'replay.raw')]
voice.main()
''')
 conf=(base/'direct/tmux.conf').read_text()
 conf,n=re.subn(r'/[^\s";]*/direct/voice[.]py',str(D/'test.py'),conf)
 if n!=1 or 'voice.py' in conf:
  raise RuntimeError('Test requires an unambiguous replacement of the helper path.')
 (D/'test.conf').write_text(conf)
 env=dict(PATH='/usr/bin:/bin',HOME=str(D),TERM='xterm-256color',CODEX_HOME=str(D),LANG='C.UTF-8')
 mux=['/usr/bin/tmux','-S',str(D/'sock'),'-f',str(D/'test.conf')]
 def command(*argv):
  return subprocess.run(mux+list(argv),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout.strip()
 master,slave=pty.openpty()
 fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',30,120,0,0))
 p=subprocess.Popen(mux+['new-session','-s','test','exec '+str(D/'codex')+' -I -B '+str(D/'pane.py')+' resume '+tid],stdin=slave,stdout=slave,stderr=slave,env=env,start_new_session=True)
 buf=b""
 def read_for(t):
  global buf
  stop=time.monotonic()+t
  while time.monotonic()<stop:
   if select.select([master],[],[],.08)[0]:
    buf+=os.read(master,65536)
 def text():
  return re.sub(rb'\x1b\[[\d;?]*[A-Za-z~]|[\x00-\x1f\x7f-\xff]',b'',buf).decode('ascii','replace')
 def wait(s,timeout=6):
  global buf
  end=time.monotonic()+timeout
  while time.monotonic()<end:
   read_for(.16)
   if s in text():
    if s=='Confirm and send':
     for required in ('Listen back','Cancel and discard','Direct audio','Space','Esc','Enter','Nothing sent yet'):
      assert required in text(), (required,text()[-700:])
    buf=b''
    return
  raise AssertionError((s,text()[-500:]))
 def key(k=b"\x1b[19~"):
  global buf
  buf=b""
  os.write(master,k)
 try:
  read_for(1.0)
  assert command('display','-p','#{pane_current_command}')=='codex'
  key()
  wait('Stop and review')
  read_for(1.15)
  assert len(srv.requests)==0
  key(b'\x1b')
  read_for(1.15)
  assert len(srv.requests)==0
  print('Esc discards during recording')
  key()
  wait('Stop and review')
  read_for(1.0)
  key()
  wait('Confirm and send')
  read_for(1.0)
  assert not srv.requests
  key(b' ')
  wait('Confirm and send')
  read_for(1.15)
  assert (D/'replay.raw').read_bytes()==pcm and not srv.requests
  print('F8 to stop, local replay intact, no request')
  key(b'\x1b')
  read_for(.7)
  assert not srv.requests
  key()
  wait('Stop and review')
  read_for(.7)
  key(b'\r\r')
  wait('Confirm and send')
  read_for(1.2)
  assert not srv.requests
  print('Enter to stop, accidental duplicate ignored, no request')
  key(b'\r')
  wait('Checking a test voice message for the terminal.',timeout=18)
  assert len(srv.requests)==1, 'Destination acted before the preview'
  wait('received your transcript',timeout=10)
  verify(srv,watch,voice.encode(pcm,False)['url'])
  assert len(srv.requests)==2
  assert not (D/'pane-input').exists() and not command('list-buffers')
  print('Explicit second Enter delivers only the displayed transcript, no tmux buffers, no composer keystrokes')
  read_for(.95)
  key()
  wait('Stop and review')
  read_for(.72)
  key(b'\r')
  wait('Direct audio')
  read_for(.75)
  assert len(srv.requests)==2
  key(b'd')
  wait('received your audio',timeout=10)
  read_for(1.1)
  assert len(srv.requests)==3, 'Direct audio must use exactly one additional request'
  import json
  record=srv.requests[-1]
  last=[x for x in record['input'] if x.get("role")=="user"][-1]["content"]
  assert voice.DIRECT_REQUEST in json.dumps(last)
  assert voice.encode(pcm,False)['url'] in json.dumps(last)
  assert record.get('text',{}).get('format',{}).get('type')!='json_schema'
  assert not (D/'pane-input').exists() and not command('list-buffers')
  print('D sends audio once directly to the working chat with an in-chat transcript request.')
 finally:
  command('kill-server')
  p.wait(timeout=3)
  os.close(slave);os.close(master)
