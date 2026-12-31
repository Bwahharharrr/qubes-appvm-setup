"""Local half of F8 over SSH. Requires no Codex installation or credentials."""

import argparse
import contextlib
import fcntl
import os
import pty
import re
import resource
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
from pathlib import Path

from ssh_audio import BPS, FLOOR, HELLO, LIMIT, SEND, STALE, STATUS, level, private

SSH = "/usr/bin/ssh"
SESSION = 'exec "$HOME/.local/opt/codex-dictation/direct/ssh_audio.py" --session'
MAC_HELPER = Path.home() / ".local/opt/codex-dictation/direct/macos_audio"
F8 = b"\x1b[19~"
PASTE, END_PASTE = b"\x1b[200~", b"\x1b[201~"


def devices():
    """Use the local audio server's defaults anew on every recording and replay."""
    if sys.platform == "darwin":
        try:
            private(MAC_HELPER, stat.S_ISREG)
        except OSError:
            raise SystemExit("Check the local macOS audio helper with ./setup check.") from None
        if not os.access(MAC_HELPER, os.X_OK):
            raise SystemExit("Run ./setup install to build the macOS audio helper.")
        return [str(MAC_HELPER), "record"], [str(MAC_HELPER), "play"]
    if not sys.platform.startswith("linux"):
        raise SystemExit("The F8 audio client supports Linux and macOS.")
    capture, replay = (shutil.which(tool, path=os.defpath) for tool in ("parec", "pacat"))
    if not capture or not replay:
        raise SystemExit("Install pulseaudio-utils (PulseAudio or PipeWire with Pulse support).")
    raw = ["--raw", "--rate=16000", "--format=s16le", "--channels=1", "--client-name=Codex F8"]
    return [capture, "--latency-msec=70", *raw], [replay, "--playback", "--latency-msec=100", *raw]


class Keys:
    """Single-use local consent. Never trust the remote socket to start or send on its own."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = b""
        self.ticket = None
        self.escape = b""
        self.pasting = False

    def change(self, state):
        with self.lock:
            if self.state != state:
                self.state, self.ticket = state, None

    def observe(self, data):
        # Forward all terminal input unchanged. Retain only a possible F8 or
        # bracketed paste delimiter and a short-lived action, never typed text.
        with self.lock:
            key = None
            if self.escape or b"\x1b" in data:
                sequence = self.escape + data
                self.escape = b""
                if not self.pasting and (sequence == F8 or data == F8):
                    key = F8
                else:
                    self.ticket = None
                    for marker in re.finditer(rb"\x1b\[20[01]~", sequence):
                        self.pasting = marker[0] == PASTE
                    tail = sequence[sequence.rfind(b"\x1b") :]
                    if any(s.startswith(tail) and tail != s for s in (F8, PASTE, END_PASTE)):
                        self.escape = tail
            elif not self.pasting and len(data) == 1:
                key = data.lower()
            if self.pasting or not key:
                return
            action = None
            if not self.state and key == F8:
                action = HELLO
            elif self.state == b"C" and key in (b"\r", b"\n", F8):
                action = b"s"
            elif self.state == b"R":
                if key in (b"\r", b"\n"):
                    action = b"t"
                elif key in (b"a", b"d"):
                    action = key
                elif key in (b" ", b"r"):
                    action = b"p"
            if action:
                self.ticket = (action, time.monotonic())

    def take(self, action):
        with self.lock:
            ticket, self.ticket = self.ticket, None
            return bool(ticket and ticket[0] == action and time.monotonic() - ticket[1] < STALE)


def stop(proc):
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=0.6)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    for stream in (proc.stdin, proc.stdout):
        if stream:
            stream.close()


def visible(*, allow_hidden=False):
    """A local tmux may keep SSH alive after its own window is hidden or detached."""
    if not os.environ.get("TMUX"):
        return True
    pane = os.environ.get("TMUX_PANE", "")
    if not re.fullmatch(r"%\d+", pane):
        return False
    paths = (
        ("/opt/homebrew/bin", "/usr/local/bin")
        if sys.platform == "darwin"
        else (str(Path.home() / ".local/bin"), "/usr/bin", "/bin")
    )
    tmux = shutil.which("tmux", path=os.pathsep.join(paths))
    if not tmux:
        return False
    fmt = "#{pane_id} #{pane_tty} #{session_attached} #{window_active} #{window_zoomed_flag} #{pane_active}"
    try:
        result = subprocess.check_output(
            [tmux, "-N", "display-message", "-pt", pane, fmt],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1,
        )
        current, device, attached, active, zoomed, focused = result.split()
        return (
            current == pane
            and device == os.ttyname(0)
            and int(attached) > 0
            and (allow_hidden or active == "1")
            and (zoomed == "0" or focused == "1")
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def audio(conn, keys, commands, closed, *, limit=LIMIT, visibility=None):
    """Serve one review. Audio stays in this process until the user confirms."""
    pcm = bytearray()
    mic = player = None
    offset = 0
    state = b""
    last_request = last_read = last_signal = time.monotonic()
    started = None
    next_check = 0

    def reply(code):
        db = round(level(pcm)) if code == b"C" else FLOOR
        conn.sendall(STATUS.pack(code, len(pcm), db, int(time.monotonic() - last_signal > 4)))

    def device_failure(code):
        # A failing device can exit between polls. Close it immediately, but
        # reply to the next request before closing the forwarded connection.
        # Otherwise the sender sees a broken pipe instead of e.g. permission denied.
        stop(mic)
        if conn.recv(1):
            reply(code)

    def captured():
        nonlocal state, mic
        stop(mic)
        mic = None
        # A short pipe read may cut a sample at the boundary of the stop key.
        if len(pcm) % 2:
            pcm.pop()
        if len(pcm) < BPS // 4 or not any(pcm):
            return False
        state = b"R"
        return True

    try:
        conn.settimeout(STALE)
        while not closed.is_set():
            now = time.monotonic()
            if now - last_request > (300 if state == b"I" else STALE if state != b"R" else 3600):
                return
            if visibility and state and now >= next_check:
                if not visibility(allow_hidden=state != b"I"):
                    return
                next_check = now + 0.75
            readers = [conn]
            writers = []
            if mic is not None:
                if mic.poll() is not None:
                    device_failure({3: b"m", 4: b"z"}.get(mic.returncode, b"x"))
                    return
                if now - last_read > (4 if pcm else 35):
                    device_failure(b"z")
                    return
                if started and now - started >= 3600:
                    if not captured():
                        device_failure(b"n")
                        return
                else:
                    readers.append(mic.stdout)
            if player is not None:
                if player.poll() is not None or now - started > len(pcm) / BPS + 5:
                    failed = player.returncode != 0 or offset < len(pcm)
                    stop(player)
                    player = None
                    state = b"B" if failed else b"R"
                elif offset < len(pcm):
                    writers.append(player.stdin)
            rd, wr, _ = select.select(readers, writers, [], 0.1)
            if mic and mic.stdout in rd:
                block = os.read(mic.stdout.fileno(), min(16384, limit - len(pcm)))
                if not block:
                    try:
                        mic.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        pass
                    device_failure({3: b"m", 4: b"z"}.get(mic.returncode, b"x"))
                    return
                last_read = time.monotonic()
                if not pcm:
                    started = last_signal = last_read
                    state = b"C"
                if any(block):
                    last_signal = last_read
                pcm.extend(block)
                if len(pcm) >= limit and not captured():
                    device_failure(b"n")
                    return
            if wr:
                try:
                    offset += os.write(player.stdin.fileno(), memoryview(pcm)[offset : offset + 16384])
                    if offset == len(pcm):
                        player.stdin.close()
                except BlockingIOError:
                    pass
                except BrokenPipeError:
                    stop(player)
                    player = None
                    state = b"B"
            if conn not in rd:
                continue
            op = conn.recv(1)
            if not op:
                return
            last_request = time.monotonic()
            # Keep an existing clip while away, but require the SSH tab
            # to be visible for each new user action, including transfer.
            if visibility and (op in (b"s", b"p") or op in SEND.values()) and not visibility():
                return
            if op == HELLO and not state and keys.take(HELLO):
                state = b"I"  # The chat picker can run without opening the microphone.
            elif op == b"r" and state == b"I":
                if visibility and not visibility():
                    return
                try:
                    mic = subprocess.Popen(
                        commands[0],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        bufsize=0,
                    )
                except OSError:
                    reply(b"x")
                    return
                state, last_read = b"W", time.monotonic()
            elif op == b"." and state in (b"W", b"C", b"R", b"P", b"B"):
                pass
            elif op == b"s" and state == b"C" and keys.take(b"s"):
                if not captured():
                    reply(b"n")
                    return
            elif op == b"s" and state == b"R" and len(pcm) == limit:
                pass
            elif op == b"p" and state == b"R" and keys.take(b"p"):
                try:
                    player = subprocess.Popen(
                        commands[1],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        bufsize=0,
                    )
                    os.set_blocking(player.stdin.fileno(), False)
                    state, started, offset = b"P", time.monotonic(), 0
                except OSError:
                    stop(player)
                    player = None
                    state = b"B"
            elif op == b"b" and state in (b"P", b"B", b"R"):
                stop(player)
                player = None
                state = b"R"
            elif op in SEND.values() and state == b"R" and keys.take(op):
                keys.change(b"S")
                reply(b"S")
                for start in range(0, len(pcm), 65536):
                    if closed.is_set():
                        break
                    conn.sendall(memoryview(pcm)[start : start + 65536])
                return
            else:
                reply(b"!")
                return
            if state == b"B":
                keys.change(b"R")
                reply(state)
                state = b"R"
            else:
                keys.change(state)
                reply(state)
    finally:
        stop(mic)
        stop(player)
        keys.change(b"")


def listen(listener, keys, commands, closed):
    while not closed.is_set():
        if not select.select([listener], [], [], 0.15)[0]:
            continue
        with listener.accept()[0] as conn:
            try:
                audio(conn, keys, commands, closed, visibility=visible)
            except OSError:
                pass  # Disconnect and discard. Never retry a transfer.


def _size(slave):
    size = fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8))
    fcntl.ioctl(slave, termios.TIOCSWINSZ, size)


def terminal(command, keys, master):
    """OpenSSH owns terminal output, the pty and SSH escape handling. No output parsing."""
    original = termios.tcgetattr(0)
    reader, slave = pty.openpty()
    winch = signal.getsignal(signal.SIGWINCH)
    child = None
    try:
        termios.tcsetattr(slave, termios.TCSANOW, original)
        _size(slave)
        os.set_blocking(reader, False)
        child = subprocess.Popen(command, stdin=slave)

        def resize(*_):
            with contextlib.suppress(OSError):
                _size(slave)
                os.kill(child.pid, signal.SIGWINCH)

        signal.signal(signal.SIGWINCH, resize)
        tty.setraw(0, termios.TCSANOW)
        data = b""
        while child.poll() is None and master.poll() is None:
            rd, wr, _ = select.select([] if data else [0], [reader] if data else [], [], 0.1)
            if rd:
                data = os.read(0, 8192)
                if not data:
                    break
                keys.observe(data)
            if wr:
                with contextlib.suppress(BlockingIOError):
                    data = data[os.write(reader, data) :]
        return child.returncode if child.returncode is not None else 1
    finally:
        signal.signal(signal.SIGWINCH, winch)
        with contextlib.suppress(termios.error):
            termios.tcsetattr(0, termios.TCSANOW, original)
        os.close(reader)
        os.close(slave)
        stop(child)


def remote_path(stream, control):
    """Allow interactive authentication, then bound the setup reply in time and size."""
    line = bytearray()
    deadline = None
    while len(line) < 128 and b"\n" not in line:
        if deadline is None and (line or control.exists()):
            deadline = time.monotonic() + 15
        if deadline is not None and time.monotonic() >= deadline:
            break
        if select.select([stream], [], [], 0.25)[0]:
            block = os.read(stream.fileno(), 128 - len(line))
            if not block:
                break
            line.extend(block)
    match = re.fullmatch(rb"F8/1 (/tmp/codex-f8-\d{1,10}-[0-9a-f]{32}/audio)\n", line)
    if not match:
        raise SystemExit("F8 setup failed. Check SSH login and the recorder installation on the host.")
    return match[1].decode("ascii")


def connect(options, host, commands):
    """One dedicated OpenSSH transport per terminal, two channels, no TCP audio ports."""
    with (
        tempfile.TemporaryDirectory(prefix="f8-", dir="/tmp") as temp,
        socket.socket(socket.AF_UNIX) as listener,
    ):
        path = str(Path(temp) / "audio")
        listener.bind(path)
        listener.listen(1)
        control_path = Path(temp) / "control"
        control = [SSH, "-S", str(control_path), "-o", "ControlPersist=no"]
        # Authenticate normally before touching terminal input. Disable sharing
        # with an existing master, even when the user's host alias specifies one.
        master = subprocess.Popen(
            [
                *control,
                "-M",
                "-T",
                "-o",
                "ClearAllForwardings=yes",
                "-o",
                "RemoteCommand=none",
                "-o",
                "ForwardAgent=no",
                "-o",
                "ForwardX11=no",
                "-o",
                "ServerAliveInterval=10",
                "-o",
                "ServerAliveCountMax=2",
                *options,
                host,
                SESSION,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        try:
            remote = remote_path(master.stdout, control_path)
            keys = Keys()
            closed = threading.Event()
            worker = threading.Thread(target=listen, args=(listener, keys, commands, closed), daemon=True)
            worker.start()
            try:
                return terminal(
                    [
                        *control,
                        "-o",
                        "ControlMaster=no",
                        "-o",
                        "ProxyCommand=false",
                        "-o",
                        "ExitOnForwardFailure=yes",
                        "-R",
                        remote + ":" + path,
                        "-tt",
                        *options,
                        host,
                    ],
                    keys,
                    master,
                )
            finally:
                closed.set()
                worker.join(timeout=2)
        finally:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                master.stdin.close()
                master.wait(timeout=2)
            stop(master)


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description="SSH into your usual tmux login with F8 audio.")
    parser.add_argument("--check", action="store_true", help="Check the client without opening the mic")
    for name in ("F", "p", "i", "l"):
        parser.add_argument(
            "-" + name, metavar={"F": "config", "p": "port", "i": "identity", "l": "user"}[name]
        )
    parser.add_argument("host", nargs="?", help="SSH host alias or user@host")
    args = parser.parse_args()
    if not os.access(SSH, os.X_OK):
        parser.error("Install OpenSSH.")
    commands = devices()
    if args.check:
        if sys.platform == "darwin":
            subprocess.run([str(MAC_HELPER), "self-test"], stdout=subprocess.DEVNULL, check=True)
        print("F8 client tools ready. No microphone opened.")
        return
    if (
        not args.host
        or args.host.startswith("-")
        or not args.host.isprintable()
        or any(c.isspace() for c in args.host)
    ):
        parser.error("Specify one SSH host alias or user@host.")
    if not os.isatty(0) or not os.isatty(1):
        parser.error("Connect from an interactive terminal.")
    options = []
    for flag in ("F", "p", "i", "l"):
        value = getattr(args, flag)
        if value is not None:
            options.extend(("-" + flag, value))

    def leave(*_):
        raise SystemExit(1)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, leave)
    try:
        return connect(options, args.host, commands)
    except KeyboardInterrupt:
        return 130
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("F8 SSH connection ended. Check the SSH host and forwarding settings.") from None


if __name__ == "__main__":
    raise SystemExit(main())
