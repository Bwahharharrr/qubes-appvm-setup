import os,termios,struct,subprocess,pathlib,sys,fcntl,time,select,re,pty,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from trial import server,voice,sample,verify,verify_long,direct
if sys.argv[1:] not in ([],['--continuous'],['--accelerated']):
 raise SystemExit('Choose --continuous or --accelerated for an optional 31-minute test.')
long_mode=sys.argv[1] if len(sys.argv)>1 else None
with server() as (where,srv,watch,tid):
 D=Path(where)
 os.chdir(D)
 # macOS reports the real executable rather than the name of a symlink
 # to Python. Exercise the actual foreground-process guard on this tty.
 if sys.platform=='darwin':
  pane=r"""
#include <termios.h>
#include <stdio.h>
int main(void) {
    struct termios tty;
    if (tcgetattr(0,&tty)) return 1;
    cfmakeraw(&tty);
    if (tcsetattr(0,TCSANOW,&tty)) return 1;
    setbuf(stdout,NULL);
    printf("\033[?1049h\033[?1002h\033[?1006h\033[?2004hready");
    int position=0, c, button, x, y;
    while ((c=getchar())!=EOF) {
        int n=0;
        if (c==27 && scanf("[<%d;%d;%dM%n",&button,&x,&y,&n)==3 && n && (button==64||button==65)) {
            position+=button==64 ? 1 : -1;
            printf("\033[2;1HChat position %d\033[K",position);
        } else {
            FILE *f=fopen("pane-input","ab");
            if (!f) return 2;
            fputc(c,f); fclose(f);
        }
    }
}
"""
  subprocess.run(['/usr/bin/clang','-x','c','-','-o',D/'codex'],input=pane,text=True,check=True,
                 env=dict(PATH='/usr/bin:/bin',HOME=where,TMPDIR=where),timeout=30)
  chat=str(D/'codex')
 else:
  (D/'codex').symlink_to(sys.executable)
  (D/'pane.py').write_text("""import os,tty,re
tty.setraw(0)
os.write(1,b'\\033[?1049h\\033[?1002h\\033[?1006h\\033[?2004hready')
position=0
while True:
 data=os.read(0,65536)
 if not data:break
 for code in re.findall(rb'\\x1b\\[<(64|65);[0-9]+;[0-9]+M',data):
  position+=1 if code==b"64" else -1
  os.write(1,b"\\033[2;1HChat position "+str(position).encode()+b"\\033[K")
 rest=re.sub(rb'\\x1b\\[<(64|65);[0-9]+;[0-9]+M',b'',data)
 if rest:
  with open("pane-input","ab") as f:f.write(rest)
""")
  chat=str(D/'codex')+' -I -B '+str(D/'pane.py')
 pcm=sample()
 (D/'sample.raw').write_bytes(pcm)
 endpoint=voice.SOCKET.stat()
 (D/'test.py').write_text(f'''import sys,os
from pathlib import Path
sys.path.insert(0,{str(direct)!r})
import voice
D=Path({str(D)!r})
assert Path(__file__).resolve().parent==D.resolve() and D.parent==Path('/tmp') and D.name.startswith('voice-test-')
assert Path(os.environ['TMUX'].split(',')[0]).samefile(D/'sock')
voice.SOCKET=D/'probe.sock'
endpoint=voice.SOCKET.stat()
assert voice.SOCKET.is_socket() and (endpoint.st_dev,endpoint.st_ino)=={(endpoint.st_dev,endpoint.st_ino)!r}
voice.CAPTURE=[sys.executable,'-I','-B','-c','import sys,time;sys.stdout.buffer.write(open(sys.argv[1],"rb").read());sys.stdout.buffer.flush();time.sleep(60)',str(D/'sample.raw')]
# Hold the real encoder only when the test needs to switch windows mid-send.
if (D/'hold-encoding').exists():
 import time
 encode=voice.encode
 def delayed(*args):
  (D/'encoding').touch()
  deadline=time.monotonic()+10
  while (D/'hold-encoding').exists():
   assert time.monotonic()<deadline
   time.sleep(.03)
  return encode(*args)
 voice.encode=delayed
if {long_mode!r}:
 import hashlib
 voice.CAPTURE=[sys.executable,'-I','-B',{str(direct/'tests/trial.py')!r},{long_mode!r}]
 record=voice.record
 def observe(*args):
  pcm=record(*args)
  assert len(pcm)==31*60*voice.BPS
  (D/'captured.sha').write_text(hashlib.sha256(pcm).hexdigest())
  return pcm
 voice.record=observe
voice.PLAY=[sys.executable,'-I','-B','-c','import sys;open(sys.argv[1],"wb").write(sys.stdin.buffer.read())',str(D/'replay.raw')]
voice.main()
''')
 conf=(direct/'tmux.conf').read_text()
 conf,n=re.subn(r'/[^\s";]*/direct/voice[.]py',str(D/'test.py'),conf)
 if n!=1 or 'voice.py' in conf:
  raise RuntimeError('Test requires an unambiguous replacement of the helper path.')
 (D/'test.conf').write_text(conf)
 env=dict(PATH='/usr/bin:/bin',HOME=str(D),SHELL='/bin/sh',TERM='xterm-256color',CODEX_HOME=str(D),LANG='en_US.UTF-8' if sys.platform=='darwin' else 'C.UTF-8')
 mux=[voice.TMUX,'-S',str(D/'sock'),'-f',str(D/'test.conf')]
 def command(*argv):
  return subprocess.run(mux+list(argv),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout.strip()
 master,slave=pty.openpty()
 fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',30,120,0,0))
 p=subprocess.Popen(mux+['new-session','-s','test','exec '+chat+' resume '+tid],stdin=slave,stdout=slave,stderr=slave,env=env,start_new_session=True)
 buf=b""
 def read_for(t):
  global buf
  stop=time.monotonic()+t
  while time.monotonic()<stop:
   if select.select([master],[],[],.08)[0]:
    buf+=os.read(master,65536)
 def text():
  return re.sub(rb'\x1b\[[\d;?]*[A-Za-z~]|[\x00-\x1f\x7f-\xff]',b'',buf).decode('ascii','replace')
 def wait(s,timeout=20):
  global buf
  end=time.monotonic()+timeout
  while time.monotonic()<end:
   read_for(.16)
   if s in text():
    if s=='Confirm and send':
     for required in ('Listen back','Cancel and discard','Direct audio','Audio only','Space','Esc','Enter','Nothing sent yet'):
      assert required in text(), (required,text()[-700:])
    buf=b''
    return
  raise AssertionError((s,text()[-500:]))
 def wait_layout(fmt,expected):
  # A panel exits asynchronously, then tmux can restore the original zoom.
  end=time.monotonic()+8
  while True:
   actual=command('display','-p',fmt)
   if actual==expected:return
   assert time.monotonic()<end,(actual,expected)
   read_for(.1)
 def key(k=b"\x1b[19~"):
  global buf
  buf=b""
  os.write(master,k)
 def scroll(expected_height=7):
  panel=command('display','-p','#{pane_id}')
  assert panel!='%0' and command('display','-pt',panel,'#{pane_in_mode}')=='0'
  bottom=int(command('display','-pt','%0','#{pane_bottom}'))
  top,height=map(int,command('display','-pt',panel,'#{pane_top} #{pane_height}').split())
  assert top==bottom+2 and height==expected_height, 'Expected the recorder directly below Codex'
  for button,position in ((64,1),(65,0)):
   key(f"\x1b[<{button};12;3M".encode())
   read_for(.35)
   assert f'Chat position {position}' in command('capture-pane','-pt','%0'), text()[-300:]
   assert command('display','-p','#{pane_id}')==panel
  # A wheel over the controls must keep the keys responsive.
  key(f'\x1b[<64;12;{top+2}M'.encode())
  read_for(.25)
  assert command('display','-pt',panel,'#{pane_in_mode}')=='0'
  assert not srv.requests and not (D/'pane-input').exists()
 def long_recording():
  global buf
  print('31-minute synthetic recording',long_mode,'including two minutes of silence')
  key()
  wait('Stop and review',timeout=12)
  start=time.monotonic()
  checkpoint=60
  while not (D/'sent.sha').is_file():
   read_for(.35)
   buf=b''
   elapsed=time.monotonic()-start
   assert elapsed<1930 and not srv.requests
   if elapsed>=checkpoint:
    assert 'Stop and review' in command('capture-pane','-p')
    print('Recording',int(elapsed),'seconds, no requests')
    if checkpoint in (60,840,1800):scroll()
    checkpoint+=60
  read_for(.65)
  if long_mode=='--continuous':assert time.monotonic()-start>=1859
  key(b'\r')
  wait('Audio only',timeout=10)
  read_for(1)
  assert '31:00' in command('capture-pane','-p') and not srv.requests
  assert (D/'sent.sha').read_bytes()==(D/'captured.sha').read_bytes()
  print('Capture matched the full source byte for byte. Testing A on loopback.')
  key(b'a')
  start=time.monotonic()
  previous=''
  while not srv.requests:
   read_for(.35)
   buf=b''
   # The recorder can close as soon as Codex accepts turn/start. The
   # local provider may still be receiving the multi-megabyte request.
   panel=command('capture-pane','-p')
   assert 'No automatic retry' not in panel and time.monotonic()-start<525,panel[:300]
   status=next((line.strip() for line in panel.splitlines() if 'Encoding clip' in line),'')
   if status and status!=previous:
    print(status)
    previous=status
  read_for(2)
  verify_long(srv)
  assert command('display','-p','#{window_layout}')==layout
  assert not (D/'pane-input').exists() and not command('list-buffers')
 try:
  wait('ready')
  assert command('display','-p','#{pane_current_command}')=='codex'
  layout=command('display','-p','#{window_layout}')
  if long_mode:
   long_recording()
   sys.exit(0)
  key()
  wait('Stop and review')
  scroll()
  print('A bottom pane keeps keyboard focus while the chat above scrolls in both directions')
  read_for(1.15)
  assert len(srv.requests)==0
  key(b'\x1b')
  wait_layout('#{window_layout}',layout)
  assert len(srv.requests)==0
  assert command('display','-p','#{window_layout}')==layout
  assert command('display','-p','#{pane_id}')=='%0'
  print('Esc discards during recording')
  command('resize-window','-x','32','-y','12')
  assert command('display','-p','#{pane_width} #{pane_height}')=='32 12'
  key()
  wait('Stop and review')
  scroll(6)
  key(b'\r')
  wait('Audio only')
  scroll(6)
  menu=command('capture-pane','-p')
  assert all(label in menu for label in ('Play','Discard','Send transcript','Audio + transcript','Audio only')),menu
  key(b'\x1b')
  wait_layout('#{window_panes}','1')
  command('resize-window','-A')
  assert command('display','-p','#{window_layout}')==layout
  print('At 32x12 all five choices fit below a scrollable chat during review')
  side=command('split-window','-hdP','-F','#{pane_id}','sleep 120')
  assert re.fullmatch(r'%\d+',side)
  command('resize-pane','-Z','-t','%0')
  fmt='#{window_layout} #{pane_id} #{window_zoomed_flag}'
  zoomed=command('display','-p',fmt)
  assert zoomed.endswith(' %0 1')
  key()
  wait('Stop and review')
  scroll()
  key(b'\x1b')
  wait_layout(fmt,zoomed)
  command('kill-pane','-t',side)
  print('A zoomed Codex pane regains its original layout, zoom and focus')
  key()
  wait('Stop and review')
  read_for(1.0)
  key()
  wait('Confirm and send')
  scroll()
  print('Scrolling during review preserves the captured audio and controls')
  read_for(1.0)
  assert not srv.requests
  key(b' ')
  wait('Confirm and send')
  read_for(1.15)
  assert (D/'replay.raw').read_bytes()==pcm and not srv.requests
  print('F8 to stop, local replay intact, no request')
  key(b'\x1b')
  wait_layout('#{window_layout}',layout)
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
  wait_layout('#{window_layout}',layout)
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
  wait_layout('#{window_layout}',layout)
  key()
  wait('Stop and review')
  read_for(.8)
  key(b'a')
  read_for(.5)
  assert len(srv.requests)==3 and 'Stop and review' in command('capture-pane','-p')
  key(b'\r')
  wait('Confirm and send')
  read_for(.8)
  assert len(srv.requests)==3
  key(b'A')
  wait('received your audio',timeout=12)
  read_for(1.3)
  assert len(srv.requests)==4, 'Audio only must send a single request'
  last=[x for x in srv.requests[-1]['input'] if x.get('role')=='user'][-1]['content']
  assert [x['text'] for x in last if 'text' in x]==['Voice message ('+voice.stamp(len(pcm)/voice.BPS)+')']
  assert voice.DIRECT_REQUEST not in json.dumps(last)
  assert voice.encode(pcm,False)['url'] in json.dumps(last)
  assert not (D/'pane-input').exists() and not command('list-buffers')
  print('A during recording did nothing. A at review sent one message with duration and audio only.')

  # Two windows, one project. Open the second Codex without a resume ID.
  # Neither the second window nor its recorder can access the real server.
  import hashlib
  model=watch.read(tid)['model']
  other=watch.call('thread/start',dict(cwd=where,ephemeral=False,model=model,modelProvider='loopback',
                                        approvalPolicy='never',sandbox='read-only'))['thread']['id']
  for cid,name in ((tid,'Notes'),(other,'Notes today')):
   watch.call('thread/name/set',dict(threadId=cid,name=name))
  command('select-pane','-t','%0','-T','Notes | '+D.name)
  buf=b''
  new=command('new-window','-P','-F','#{pane_id}','exec '+chat)
  assert re.fullmatch(r'%\d+',new) and new!='%0'
  wait('ready')
  command('select-pane','-t',new,'-T','Unknown title')
  key()
  wait('No unique pane match')
  key(b'\r')
  read_for(.6)
  assert 'No unique pane match' in command('capture-pane','-p')
  key(b'\x1b')
  wait_layout('#{window_panes}','1')
  assert command('display','-p','#{pane_id}')==new and len(srv.requests)==4
  # A unique legacy title should also work immediately.
  command('select-pane','-t',new,'-T','⠋ Notes today | '+D.name)
  key()
  wait('Stop and review')
  assert 'Notes today' in command('capture-pane','-p')
  key(b'\x1b')
  wait_layout('#{window_panes}','1')
  watch.call('thread/name/set',dict(threadId=other,name='Notes'))
  def tagged(cid):
   return 'Notes | '+D.name+' | '+cid[:29]+'...'
  command('select-pane','-t','%0','-T',tagged(tid))
  command('select-pane','-t',new,'-T',tagged(other))
  key()
  wait('Stop and review')
  assert other[-8:] in command('capture-pane','-p')
  read_for(.8)
  key(b'\r')
  wait('Confirm and send')
  assert other[-8:] in command('capture-pane','-p')
  # Simulate /resume in the original process during review. Same name,
  # directory and model. Delivery must be blocked before a provider call.
  command('select-pane','-t',new,'-T',tagged(tid))
  read_for(.8)
  key(b'a')
  wait('The target changed')
  key(b'\x1b')
  wait_layout('#{window_panes}','1')
  assert len(srv.requests)==4
  command('select-pane','-t',new,'-T',tagged(other))
  key()
  wait('Stop and review')
  read_for(.8)
  key(b'\r')
  wait('Confirm and send')
  assert other[-8:] in command('capture-pane','-p')
  read_for(.6)
  key(b'a')
  wait('received your audio',timeout=12)
  read_for(1.2)
  assert len(srv.requests)==5 and not (D/'pane-input').exists()
  turns=watch.call('thread/read',dict(threadId=other,includeTurns=True))['thread']['turns']
  assert len(turns)==1 and any(item['type']=='userMessage' for item in turns[0]['items'])
  path=D/'.local/state/codex-dictation/events.jsonl'
  events=[json.loads(line) for line in path.read_text().splitlines()]
  latest=[r for r in events if r['pid']==events[-1]['pid']]
  assert [r['event'] for r in latest]==['opened','selected','review','confirmed','sending','accepted']
  assert latest[-2]['background'] is False
  assert latest[1]['route']=='id' and latest[3]['mode']=='a'
  assert latest[-1]['pane']==new and latest[-1]['destination']==hashlib.sha256(other.encode()).hexdigest()[:12]
  assert all(s not in path.read_text() for s in (tid,other,'Notes','Checking a test','data:audio',where))
  print('Same names in two windows. F8 followed the pane ID, blocked a chat switch and sent only to the second chat.')

  def switch_while_encoding(mode,replace_chat=False):
   # Both chats have the same name and directory. Switching windows alone
   # must preserve the destination. Changing the original chat must block it.
   count=len(srv.requests)
   (D/'hold-encoding').touch()
   key()
   wait('Stop and review')
   read_for(.7)
   key(b'\r')
   wait('Confirm and send')
   read_for(.55)
   key(mode)
   end=time.monotonic()+6
   while not (D/'encoding').exists():
    assert time.monotonic()<end
    read_for(.1)
   (D/'encoding').unlink()
   command('previous-window')
   assert command('display','-p','#{pane_id}')=='%0'
   if replace_chat:
    command('select-pane','-t',new,'-T',tagged(tid))
   (D/'hold-encoding').unlink()
   end=time.monotonic()+14
   while True:
    entries=[json.loads(line) for line in path.read_text().splitlines()]
    last=[e for e in entries if e['pid']==entries[-1]['pid']]
    if last[-1]['event'] in ('accepted','blocked','interrupted','error'):break
    assert time.monotonic()<end,last
    read_for(.12)
   if replace_chat:
    assert [e['event'] for e in last[-2:]]==['target_changed','blocked'],last
    assert len(srv.requests)==count
   else:
    assert [e['event'] for e in last[-2:]]==['sending','accepted'],last
    assert last[-2]['background'] and last[-1]['destination']==latest[-1]['destination']
    read_for(1.3)
    assert len(srv.requests)==count+1
    content=[x for x in srv.requests[-1]['input'] if x.get('role')=='user'][-1]['content']
    assert (voice.DIRECT_REQUEST in json.dumps(content))==(mode==b'd')
    assert voice.encode(pcm,False)['url'] in json.dumps(content)
   assert command('display','-p','#{pane_id}')=='%0', 'Background send stole focus'
   command('next-window')
   if replace_chat:
    key(b'\x1b')
    command('select-pane','-t',new,'-T',tagged(other))
   wait_layout('#{window_panes}','1')
  switch_while_encoding(b'a')
  switch_while_encoding(b'd')
  switch_while_encoding(b'a',replace_chat=True)
  turns=watch.call('thread/read',dict(threadId=other,includeTurns=True))['thread']['turns']
  assert len(turns)==3 and len(srv.requests)==7 and not (D/'pane-input').exists()
  print('Tab switches during A and D delivered once to the original chat. A replaced chat blocked delivery.')
  command('kill-window','-t',new)
  assert command('display','-p','#{pane_id}')=='%0'
  key()
  wait('Stop and review')
  assert tid[-8:] in command('capture-pane','-p')
  assert command('display','-p','#{window_panes}')=='2'
  recorder=command('display','-p','#{pane_id}')
  assert recorder.startswith('%') and recorder!='%0'
  command('select-pane','-t','%0')
  assert command('display','-p','#{pane_id}')=='%0'
  key()
  # F8 starts an asynchronous helper. Wait for the original recorder on busy VMs.
  end=time.monotonic()+6
  while True:
   active=command('display','-p','#{pane_id} #{window_panes}')
   if active==recorder+' 2':break
   assert active=='%0 2', ('Unexpected pane or duplicate recorder',active)
   assert time.monotonic()<end, 'F8 did not refocus the original recorder'
   read_for(.1)
  command('detach-client','-s','test')
  p.wait(timeout=5)
  end=time.monotonic()+4
  while time.monotonic()<end and command('display','-p','#{window_panes}')!='1':
   time.sleep(.1)
  assert command('display','-p','#{window_panes}')=='1'
  assert command('display','-p','#{window_layout}')==layout
  assert len(srv.requests)==7 and not (D/'pane-input').exists()
  assert json.loads(path.read_text().splitlines()[-1])['reason']=='client_detached'
  print('F8 refocuses a single recorder. Detach discards unconfirmed audio and restores the layout.')
 finally:
  command('kill-server')
  p.wait(timeout=3)
  os.close(slave);os.close(master)
