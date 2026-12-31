#!/usr/bin/python3 -I
"""Linux integration test. Disposable OpenSSH, tmux, Codex provider and synthetic devices."""

import contextlib
import fcntl
import getpass
import os
import pty
import re
import runpy
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets/voice"
F8 = b"\x1b[19~"
PY = [sys.executable, "-I", "-B"]
TMUX = "/usr/bin/tmux"


def wait(check, seconds=8):
    until = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= until:
            raise AssertionError("Timed out waiting for synthetic test condition")
        time.sleep(0.05)


@contextlib.contextmanager
def daemon(work, attach):
    # StrictModes checks the whole path back to HOME. Use a fresh private
    # directory there, never an existing key, known_hosts entry or sshd config.
    with tempfile.TemporaryDirectory(prefix=".test-f8-", dir=Path.home()) as name:
        root = Path(name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            for key in ("server", "client"):
                subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", root / key], check=True)
            (root / "hosts").write_text(f"[127.0.0.1]:{port} " + (root / "server.pub").read_text())
            (root / "config").write_text(f"""Host f8-test
 HostName 127.0.0.1
 Port {port}
 User {getpass.getuser()}
 BatchMode yes
 IdentityFile {root}/client
 IdentitiesOnly yes
 StrictHostKeyChecking yes
 UserKnownHostsFile {root}/hosts
 GlobalKnownHostsFile /dev/null
 ConnectTimeout 3
""")
            (root / "sshd").write_text(f"""ListenAddress 127.0.0.1
Port {port}
HostKey {root}/server
PidFile {root}/pid
AuthorizedKeysFile {root}/client.pub
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
UsePAM no
PermitRootLogin no
AllowUsers {getpass.getuser()}
AllowStreamLocalForwarding remote
AllowTcpForwarding remote
PermitListen none
AllowAgentForwarding no
X11Forwarding no
ForceCommand /usr/bin/python3 -I -B {attach}
""")
        child = subprocess.Popen(
            ["/usr/sbin/sshd", "-D", "-e", "-f", root / "sshd"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            wait(lambda: (root / "pid").exists() or child.poll() is not None)
            assert child.poll() is None, "Unable to start isolated, unprivileged sshd"
            yield ["-F", str(root / "config"), "f8-test"]
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
            child.stderr.close()
            for path in work.glob("route-*"):
                wait(lambda path=path: not Path(path.read_text()).parent.exists())


class Terminal:
    def __init__(self, cmd, env, work):
        self.fd, self.slave = pty.openpty()
        self.old = termios.tcgetattr(self.slave)
        self.resize(120, 32)
        self.proc = subprocess.Popen(
            cmd,
            stdin=self.slave,
            stdout=self.slave,
            stderr=self.slave,
            env=env,
            cwd=work,
            start_new_session=True,
        )
        self.reader = threading.Thread(target=self.drain, daemon=True)
        self.reader.start()

    def drain(self):
        # Prevent terminal backpressure. The test inspects its own disposable
        # tmux socket only, never a real SSH connection or a live Codex pane.
        with contextlib.suppress(OSError):
            while os.read(self.fd, 16384):
                pass

    def key(self, key):
        assert self.proc.poll() is None
        assert os.write(self.fd, key) == len(key)

    def resize(self, width, height):
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(timeout=6)
        finally:
            os.close(self.slave)
            os.close(self.fd)
            self.reader.join(timeout=1)


def run(direct):
    sys.path[:0] = [str(direct / "tests"), str(direct)]
    import ssh_client
    from trial import server, verify_clips, voice

    with server() as (where, provider, watch, tid):
        work = Path(where)
        sock = work / "only.sock"
        env = dict(
            PATH="/usr/bin:/bin",
            HOME=where,
            SHELL="/bin/sh",
            CODEX_HOME=where,
            TERM="xterm-256color",
            LANG="C.UTF-8",
        )
        # No capture/play process in this test can use a physical device.
        (work / "device.py").write_text("""import sys,os,time
from pathlib import Path
base=Path(sys.argv[1])
if sys.argv[2]=="play":
    base.with_suffix(".replay").write_bytes(sys.stdin.buffer.read())
    time.sleep(.3)
else:
    base.with_suffix(".started").write_text(str(os.getpid()))
    while (base.parent/"stream").exists():
        os.write(1,(b"B" if (base.parent/"away").exists() else b"A")*3200)
        time.sleep(.1)
    for _ in range(3601 if sys.argv[3]=="H" else 1):
        os.write(1,sys.argv[3].encode()*32000)
    time.sleep(35)
""")
        (work / "codex").symlink_to(sys.executable)
        (work / "dummy.py").write_text("""import os,tty
tty.setraw(0)
os.write(1,b'\\033[?1049h\\033[?1002h\\033[?1006hready')
while os.read(0,65536):pass
""")
        (work / "attach.py").write_text(f"""import sys,os
from pathlib import Path
sys.path.insert(0,{str(direct)!r})
import ssh_audio
d=Path({where!r})
cmd=os.environ.get("SSH_ORIGINAL_COMMAND","")
if cmd=={ssh_client.SESSION!r}:
    path=ssh_audio.endpoint(os.environ["SSH_CONNECTION"])
    (d/("route-"+str(os.getpid()))).write_text(str(path))
    os.execv(sys.executable,[sys.executable,"-I","-B",str(Path({str(direct)!r})/"ssh_audio.py"),"--session"])
assert not cmd and os.isatty(0)
env={env!r}
for key in ("SSH_TTY","SSH_CONNECTION","SSH_CLIENT"):
    env[key]=os.environ[key]
os.execve({TMUX!r},[{TMUX!r},"-S",str(d/"only.sock"),"attach","-t","test"],env)
""")
        subprocess.run([ROOT / "setup", "install", "--client-only"], cwd=work, env=env, check=True)
        launcher = work / ".local/bin/f8-ssh"
        (work / "terminal.py").write_text(f"""import runpy,sys
from unittest.mock import patch
sys.path.insert(0,{str(launcher)!r})
main=runpy.run_path({str(launcher)!r},run_name="test_client")["main"]
def commands():
    base=[sys.executable,"-I","-B",{str(work / "device.py")!r},{where!r}+"/"+ident]
    return [*base,"record",ident],[*base,"play"]
ident=sys.argv.pop(1)
with patch.dict(main.__globals__,devices=commands):
    raise SystemExit(main())
""")
        (work / "panel.py").write_text(f"""import sys,os
from pathlib import Path
sys.path.insert(0,{str(direct)!r})
import voice
d=Path({where!r})
assert Path(os.environ["TMUX"].split(",")[0]).samefile(d/"only.sock")
assert voice.SOCKET.samefile(d/"probe.sock")
base=[sys.executable,"-I","-B",str(d/"device.py"),str(d/"L")]
voice.CAPTURE=[*base,"record","L"]
voice.PLAY=[*base,"play"]
voice.main()
""")
        # Install the checked-in binding against this dummy foreground Codex, only.
        config, count = re.subn(
            r'/[^\s";]*/direct/voice[.]py', str(work / "panel.py"), (direct / "tmux.conf").read_text()
        )
        assert count == 1 and "voice.py" not in config
        bindings_for = runpy.run_path(str(ROOT / "setup"))["page_bindings"]
        (work / "test.conf").write_text(config + "\n" + bindings_for("") + "\n")
        command = [TMUX, "-S", str(sock), "-f", str(work / "test.conf")]

        def mux(*args):
            return subprocess.check_output(
                [*command, *args], env=env, cwd=work, text=True, stderr=subprocess.DEVNULL, timeout=3
            ).strip()

        def clients(n):
            wait(lambda: len(mux("list-clients", "-F", "#{client_pid}").splitlines()) == n)

        def screen(text, session="test"):
            wait(lambda: text in mux("capture-pane", "-pt", session + ":"))

        def idle():
            wait(lambda: mux("display", "-pt", "test:", "#{window_panes} #{pane_id}") == "1 %0")

        def recording(term, ident, session="test"):
            (work / f"{ident}.started").unlink(missing_ok=True)
            term.key(F8)
            screen("Stop and review", session)
            wait(lambda: (work / f"{ident}.started").exists())
            time.sleep(0.2)

        def review(term, key=b"\r", session="test"):
            term.key(key)
            screen("Confirm and send", session)
            time.sleep(0.55)

        def replay(term, ident, session="test"):
            (work / f"{ident}.replay").unlink(missing_ok=True)
            term.key(b" ")
            wait(lambda: (work / f"{ident}.replay").is_file())
            screen("Confirm and send", session)
            assert (work / f"{ident}.replay").read_bytes() == ident.encode() * 32000
            time.sleep(0.55)

        subprocess.run(
            [
                *command,
                "new-session",
                "-d",
                "-s",
                "test",
                str(work / "codex"),
                "-I",
                "-B",
                str(work / "dummy.py"),
                "resume",
                tid,
            ],
            env=env,
            cwd=work,
            check=True,
        )
        try:
            assert Path(mux("display", "-p", "#{socket_path}")).samefile(sock)
            mux("select-pane", "-t", "%0", "-T", "Synthetic | " + tid)
            with daemon(work, work / "attach.py") as target, contextlib.ExitStack() as stack:

                def attach(args):
                    term = Terminal(args, env, work)
                    stack.callback(term.close)
                    return term

                local = attach([*command, "attach", "-t", "test"])
                clients(1)
                # A normal AppVM installation can also have a local tmux around SSH.
                # Exercise its checked-in F8 pass-through on a second, isolated server.
                outer = [TMUX, "-S", str(work / "outer.sock"), "-f", str(work / "test.conf")]
                first = attach(
                    [*outer, "new-session", "-s", "outer", *PY, str(work / "terminal.py"), "X", *target]
                )
                stack.callback(subprocess.run, [*outer, "kill-server"], env=env, stderr=subprocess.DEVNULL)
                clients(2)
                second = attach([*PY, str(work / "terminal.py"), "Y", *target])
                clients(3)
                ordinary = [TMUX, "-S", str(work / "plain.sock"), "-f", str(work / "test.conf")]
                plain = attach([*ordinary, "new-session", "-s", "plain", "/usr/bin/ssh", "-tt", *target])
                stack.callback(subprocess.run, [*ordinary, "kill-server"], env=env, stderr=subprocess.DEVNULL)
                clients(4)
                print(
                    "PASS local, plain SSH, nested tmux + SSH and direct SSH on one existing window",
                    flush=True,
                )
                second.resize(115, 31)
                second.proc.send_signal(signal.SIGWINCH)
                fmt = "#{client_tty} #{client_width} #{client_height}"
                wait(lambda: " 115 31" in mux("list-clients", "-F", fmt))
                (second_tty,) = [
                    s.split()[0] for s in mux("list-clients", "-F", fmt).splitlines() if s.endswith(" 115 31")
                ]
                print("PASS window resize propagated to the correct attached client", flush=True)

                plain.key(F8)
                screen("f8-ssh")
                plain.key(b"\x1b")
                idle()
                assert not list(work.glob("*.started"))
                print("PASS plain SSH fails closed before local or client capture", flush=True)
                mux("bind-key", "-r", "-T", "root", "N", "display-message", "custom")
                bindings = mux("list-keys", "-T", "root")
                for term, ident in ((first, "X"), (local, "L"), (second, "Y")):
                    recording(term, ident)
                    other = second if term is first else first
                    other.key(F8)
                    time.sleep(0.25)
                    assert "Stop and review" in mux("capture-pane", "-p")
                    review(term, F8 if term is second else b"\r")
                    term.key(b"\x1b[200~a\rd\x1b[201~")
                    time.sleep(0.3)
                    assert "Confirm and send" in mux("capture-pane", "-p")
                    other.key(b"xad\r")
                    time.sleep(0.3)
                    assert "Confirm and send" in mux("capture-pane", "-p")
                    replay(term, ident)
                    assert not provider.requests
                    term.key(b"\x1b")
                    idle()
                    assert mux("list-keys", "-T", "root") == bindings
                print("PASS origin-specific capture, replay and discard with no model requests", flush=True)
                # A second window on the same server, with independent focus.
                mux(
                    "new-session",
                    "-d",
                    "-s",
                    "side",
                    str(work / "codex"),
                    "-I",
                    "-B",
                    str(work / "dummy.py"),
                    "resume",
                    tid,
                )
                mux("select-pane", "-t", "side:", "-T", "Synthetic | " + tid)
                mux("switch-client", "-c", second_tty, "-t", "side")
                recording(first, "X")
                recording(second, "Y", "side")
                review(second, F8, "side")
                review(first)
                replay(first, "X")
                first.key(b"\x1b")
                idle()
                assert "@voice_client" in mux("list-keys", "-T", "root", "Enter")
                replay(second, "Y", "side")
                second.key(b"\x1b")
                wait(lambda: mux("display", "-pt", "side:", "#{window_panes}") == "1")
                assert mux("list-keys", "-T", "root") == bindings and not provider.requests
                mux("switch-client", "-c", second_tty, "-t", "test")
                mux("kill-session", "-t", "side")
                print("PASS two concurrent recorders keep distinct audio, keys and cleanup", flush=True)

                def outside(*args):
                    return subprocess.check_output(
                        [*outer, *args], env=env, cwd=work, text=True, timeout=3
                    ).strip()

                # Three remote windows distinguish both directions from wrapping.
                initial = mux("display", "-p", "#{window_id}")
                for name in ("middle", "last"):
                    mux("new-window", "-d", "-n", name, "sleep 120")
                for term in (first, plain):
                    for suffix in (b"~", b";2~"):
                        for number, dest in ((5, "last"), (5, "middle"), (6, "last"), (6, None)):
                            term.key(b"\x1b[" + str(number).encode() + suffix)
                            if dest:
                                wait(lambda: mux("display", "-p", "#{window_name}") == dest)
                            else:
                                wait(lambda: mux("display", "-p", "#{window_id}") == initial)
                mux("kill-window", "-t", ":middle")
                mux("kill-window", "-t", ":last")
                print("PASS one local window forwards both directions and Shift over ssh and f8-ssh", flush=True)

                for run in (mux, outside):
                    run("new-window", "-d", "-n", "away", "sleep 120")

                def excursion(term, run, shifted=False):
                    original = run("display", "-p", "#{window_id}")
                    suffix = b";2~" if shifted else b"~"
                    term.key(b"\x1b[6" + suffix)
                    wait(lambda: run("display", "-p", "#{window_name}") == "away")
                    (work / "away").touch()
                    term.key(b"ad \r")
                    time.sleep(1.65)
                    assert run("display", "-p", "#{window_name}") == "away"
                    (work / "away").unlink()
                    term.key(b"\x1b[5" + suffix)
                    wait(lambda: run("display", "-p", "#{window_id}") == original)
                    time.sleep(.4)

                for term, ident, run in ((local, "L", mux), (first, "X", outside), (first, "X", mux)):
                    before = len(provider.requests)
                    (work / "stream").touch()
                    recording(term, ident)
                    excursion(term, run, term is first and run is mux)
                    combined = term is first and run is mux
                    if combined:
                        excursion(term, outside)
                    screen("Stop and review")
                    review(term, F8)
                    (work / "stream").unlink()
                    excursion(term, run, term is first and run is mux)
                    screen("Confirm and send")
                    path = work / f"{ident}.replay"
                    path.unlink(missing_ok=True)
                    term.key(b" ")
                    wait(lambda: path.is_file() and path.stat().st_size > 0)
                    screen("Confirm and send")
                    time.sleep(.55)
                    clip = path.read_bytes()
                    pattern = b"A+B+A+B+A+" if combined else b"A+B+A+"
                    assert re.fullmatch(pattern, clip), "Missing samples before, during or after switch"
                    assert len(provider.requests) == before
                    if run is outside:
                        term.key(b"\x1b")
                        idle()
                        assert len(provider.requests) == before
                    else:
                        term.key(b"a")
                        idle()
                        wait(lambda: len(provider.requests) == before + 1)
                        sent = [x for x in provider.requests[-1]["input"] if x.get("role") == "user"][-1]
                        assert voice.encode(clip, False)["url"] in str(sent)
                        watch.confirm(tid)
                    clients(4)
                    print("PASS recording and review across tab switches", ident, run.__name__, flush=True)
                # Drop back to one local window during a recording, without
                # reconnecting. Plain Page now reaches the remote session.
                (work / "stream").touch()
                recording(first, "X")
                outside("kill-window", "-t", ":away")
                before = len(provider.requests)
                excursion(first, mux)
                screen("Stop and review")
                review(first)
                (work / "stream").unlink()
                excursion(first, mux)
                screen("Confirm and send")
                first.key(b"\x1b")
                idle()
                assert len(provider.requests) == before
                mux("kill-window", "-t", ":away")
                print("PASS closing the other local tab changes routing mid-recording and review", flush=True)
                assert mux("list-keys", "-T", "root") == bindings
                for term, ident, key in ((second, "Y", b"d"), (first, "X", b"a"), (first, "X", b"\r")):
                    before = len(provider.requests)
                    recording(term, ident)
                    review(term)
                    assert len(provider.requests) == before
                    term.key(key)
                    if key == b"\r":
                        screen("Full text follows")
                    idle()
                    count = before + (2 if key == b"\r" else 1)
                    wait(lambda count=count: len(provider.requests) == count)
                    sent = [x for x in provider.requests[before]["input"] if x.get("role") == "user"][-1][
                        "content"
                    ]
                    assert voice.encode(ident.encode() * 32000, False)["url"] in str(sent)
                    assert (voice.DIRECT_REQUEST in str(sent)) == (key == b"d")
                    # Drain the synthetic observer, as an attached Codex UI would do.
                    watch.confirm(tid)
                    if key == b"\r":
                        # The working chat has history from previous direct sends.
                        last = [x for x in provider.requests[-1]["input"] if x.get("role") == "user"][-1]
                        assert "input_audio" not in str(last)
                        assert "Checking a test voice message" in str(last)
                print("PASS confirmed D, A and Enter via SSH to the isolated provider", flush=True)
                before = len(provider.requests)
                recording(second, "Y")
                second.proc.terminate()
                clients(3)
                idle()
                assert len(provider.requests) == before
                assert termios.tcgetattr(second.slave) == second.old
                print(
                    "PASS detach discards, restores terminal settings and leaves other clients connected",
                    flush=True,
                )
                second = attach([*PY, str(work / "terminal.py"), "Z", *target])
                clients(4)
                recording(second, "Z")
                review(second)
                replay(second, "Z")
                second.key(b"\x1b")
                idle()
                assert mux("list-keys", "-T", "root") == bindings and len(provider.requests) == before
                print("PASS reconnect gets a fresh route and keeps the original tmux window", flush=True)
                # The outer server keeps SSH alive after the local terminal goes away.
                # The recorder must still discard the hidden clip and leave SSH usable.
                (work / "stream").touch()
                recording(first, "X")
                outside("new-window", "-n", "hidden", "sleep 30")
                time.sleep(1.6)
                screen("Stop and review")
                outside("detach-client", "-s", "outer")
                idle()
                (work / "stream").unlink()
                clients(4)
                assert len(provider.requests) == before
                assert mux("list-keys", "-T", "root") == bindings
                print("PASS hidden SSH capture discarded on outer detach while SSH stayed connected", flush=True)
                if sys.argv[1:] == ["--accelerated"]:
                    hour = attach([*PY, str(work / "terminal.py"), "H", *target])
                    clients(5)
                    hour.key(F8)
                    wait(lambda: "Confirm and send" in mux("capture-pane", "-p"), 45)
                    time.sleep(0.6)
                    assert "60:00" in mux("capture-pane", "-p") and len(provider.requests) == before
                    print("PASS accelerated one-hour cap reached review without a send", flush=True)
                    hour.key(b"a")
                    wait(lambda: len(provider.requests) == before + 1, 180)
                    idle()
                    assert len(provider.requests) == before + 1
                    verify_clips(provider.requests[-1], "60:00", [900] * 4)
                    watch.confirm(tid)
                    print("PASS one confirmed SSH transfer and four complete 15-minute clips", flush=True)
        except Exception:
            # This is a synthetic-only private session.
            print(mux("capture-pane", "-p")[:450], file=sys.stderr)
            raise
        finally:
            with contextlib.suppress(subprocess.CalledProcessError):
                mux("kill-server")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] not in ([], ["--accelerated"]):
        raise SystemExit("Use --accelerated to add the one-hour synthetic transfer.")
    if sys.platform != "linux" or os.getuid() == 0 or not Path("/usr/sbin/sshd").is_file():
        raise SystemExit("Run as a Linux user with OpenSSH server binaries installed.")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="f8-client-") as folder:
        direct = Path(folder) / "direct"
        shutil.copytree(SOURCE, direct)
        (direct / "lib").symlink_to(Path.home() / ".local/opt/codex-dictation/direct/lib")
        run(direct)
