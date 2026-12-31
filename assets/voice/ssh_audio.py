#!/usr/bin/python3 -I
"""F8's SSH endpoint and bounded protocol. No login secrets or audio files."""

import contextlib
import hashlib
import ipaddress
import math
import os
import re
import socket
import stat
import struct
import sys
from pathlib import Path

BPS = 16000 * 2
LIMIT = 3600 * BPS
FLOOR = -54
# One command byte, one fixed-size response. Only a confirmed transfer is
# followed by PCM. Nothing in the protocol names a file, device or executable.
STATUS = struct.Struct("!cIbB")  # state, captured bytes, dBFS, no signal
SEND = {"enter": b"t", "a": b"a", "d": b"d"}
HELLO = b"1"
STALE = 6
MISSING = "SSH audio unavailable. Reconnect with f8-ssh."
ERRORS = {
    b"!": "Use F8 and the review keys in the originating terminal.",
    b"x": "Client microphone unavailable. Check the default input.",
    b"m": "Allow microphone access on the connecting computer.",
    b"n": "No client microphone signal. Nothing sent.",
    b"z": "Client audio timed out. Nothing sent.",
}


class Unavailable(Exception):
    """Only constant, display-safe explanations can reach the panel."""


def level(pcm):
    """RMS of the latest 100 ms of mono 16-bit PCM."""
    end = len(pcm) & ~1
    if not end:
        return FLOOR
    samples = memoryview(pcm)[max(0, end - BPS // 10) : end].cast("h")
    power = sum(v * v for v in samples) / len(samples)
    return max(FLOOR, 10 * math.log10(power / (32768**2))) if power else FLOOR


def endpoint(connection):
    # The no-PTY setup session and the interactive session share exactly one
    # OpenSSH transport. No SSH metadata is taken from a tmux pane or server.
    parts = connection.split()
    if len(parts) != 4:
        raise ValueError("Missing SSH transport")
    for host, port in (parts[:2], parts[2:]):
        ipaddress.ip_address(host)
        if not port.isdecimal() or not 0 < int(port) < 65536:
            raise ValueError("Invalid SSH transport")
    digest = hashlib.sha256(connection.encode("ascii")).hexdigest()[:32]
    return Path(f"/tmp/codex-f8-{os.getuid()}-{digest}/audio")


def private(path, kind):
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Unsafe SSH audio route")
    return info.st_dev, info.st_ino


def session():
    """Reserve an exclusive private directory before sshd binds its -R socket."""
    os.umask(0o077)
    path = endpoint(os.environ.get("SSH_CONNECTION", ""))
    folder = path.parent
    folder.mkdir(mode=0o700)  # Never reuse, unlink or adopt a pre-existing directory.
    identity = private(folder, stat.S_ISDIR)
    try:
        print("F8/1", path, flush=True)
        os.read(0, 1)  # EOF when the launcher finishes, even on an interrupted login.
    finally:
        with contextlib.suppress(OSError):
            if private(folder, stat.S_ISDIR) == identity:
                if path.exists():
                    private(path, stat.S_ISSOCK)
                    path.unlink()
                folder.rmdir()


def _mac_environment(pid):
    import ctypes as c

    mib = (c.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    buf = c.create_string_buffer(os.sysconf("SC_ARG_MAX"))
    length = c.c_size_t(len(buf))
    lib = c.CDLL("/usr/lib/libSystem.B.dylib")
    if lib.sysctl(mib, 3, buf, c.byref(length), None, 0) != 0:
        raise OSError("Cannot inspect the tmux client")
    return _mac_env_bytes(buf[: length.value])


def _mac_env_bytes(raw):
    # Skip all argv fields before interpreting environment names.
    argc = int.from_bytes(raw[:4], "little")
    executable, _, tail = raw[4:].partition(b"\0")
    if not 0 < argc <= len(raw) or executable.rsplit(b"/", 1)[-1] != b"tmux":
        raise ValueError("Invalid tmux client")
    fields = tail.lstrip(b"\0").split(b"\0", argc)
    if len(fields) != argc + 1:
        raise ValueError("Incomplete tmux environment")
    return fields[-1]


def _environment(pid, tty):
    if not pid.isdecimal() or not 0 < int(pid) < 2**31:
        raise ValueError("Invalid tmux PID")
    if not re.fullmatch(r"/dev/(?:pts/|ttys?)\d+", tty):
        raise ValueError("Invalid tmux terminal")
    device = os.stat(tty, follow_symlinks=False)
    if device.st_uid != os.getuid() or not stat.S_ISCHR(device.st_mode):
        raise PermissionError("Wrong terminal owner")
    if sys.platform == "darwin":
        return _mac_environment(int(pid))
    proc = Path("/proc") / pid
    if (
        proc.stat().st_uid != os.getuid()
        or not os.path.samestat((proc / "fd/0").stat(), device)
        or (proc / "exe").resolve(strict=True).name != "tmux"
    ):
        raise PermissionError("Wrong tmux process")
    return (proc / "environ").read_bytes()


def route(pid, tty):
    """Resolve only the live client. Never downgrade an incomplete SSH route to local."""
    try:
        markers = {}
        environment = _environment(pid, tty)
        if b"=" not in environment or not environment.endswith(b"\0"):
            raise ValueError("Incomplete tmux environment")
        for field in environment.split(b"\0"):
            key, _, value = field.partition(b"=")
            if key in (b"SSH_CONNECTION", b"SSH_TTY", b"SSH_CLIENT"):
                if key in markers:
                    raise ValueError("Ambiguous SSH route")
                markers[key] = value
        if not markers:
            return None
        if markers.get(b"SSH_TTY") != os.fsencode(tty) or not markers.get(b"SSH_CONNECTION"):
            raise Unavailable(MISSING)
        connection = markers[b"SSH_CONNECTION"].decode("ascii")
        if b"SSH_CLIENT" in markers:
            parts = connection.split()
            if len(parts) != 4 or markers[b"SSH_CLIENT"].decode("ascii").split() != parts[:2] + parts[3:]:
                raise Unavailable(MISSING)
        return endpoint(connection)
    except (OSError, ValueError, OverflowError):
        raise Unavailable("Cannot verify the tmux client. No microphone opened.") from None


class Link:
    """One panel, one connection, no reconnect, no fallback to local devices."""

    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(STALE)
        self.size = 0
        self.frozen = False
        try:
            parent = private(path.parent, stat.S_ISDIR)
            file = private(path, stat.S_ISSOCK)
            self.sock.connect(str(path))
            if private(path.parent, stat.S_ISDIR) != parent or private(path, stat.S_ISSOCK) != file:
                raise OSError("Route changed")
            self.command(HELLO, b"I")
        except (OSError, Unavailable) as exc:
            self.close()
            if isinstance(exc, Unavailable):
                raise
            raise Unavailable(MISSING) from None

    def close(self):
        self.sock.close()

    def __len__(self):
        return self.size

    def _receive(self, amount, check=None):
        data = bytearray()
        while len(data) < amount:
            if check:
                check(len(data))
            block = self.sock.recv(min(65536, amount - len(data)))
            if not block:
                raise Unavailable("SSH audio disconnected. Nothing sent to Codex.")
            data.extend(block)
        return data

    def command(self, key, expected):
        try:
            self.sock.sendall(key)
            state, size, db, quiet = STATUS.unpack(self._receive(STATUS.size))
        except OSError:
            raise Unavailable("SSH audio connection lost. Nothing sent to Codex.") from None
        if state in ERRORS:
            raise Unavailable(ERRORS[state])
        if (
            state not in expected
            or not self.size <= size <= LIMIT
            or not FLOOR <= db <= 0
            or quiet not in (0, 1)
            or state in b"RPBS"
            and (size < BPS // 4 or size % 2)
            or state in b"IW"
            and size
            or self.frozen
            and size != self.size
            or key in SEND.values()
            and not self.frozen
        ):
            raise Unavailable("Invalid SSH audio response. Nothing sent.")
        self.size = size
        if state == b"R":
            self.frozen = True
        return state, db, bool(quiet)

    def receive(self, mode, progress):
        """Called only after review, origin and destination checks."""
        self.command(SEND[mode], b"S")
        try:
            data = self._receive(self.size, progress)
            if self.sock.recv(1) or not any(data):
                raise Unavailable("Invalid client recording. Nothing sent.")
        except OSError:
            raise Unavailable("SSH audio transfer interrupted. Nothing sent to Codex.") from None
        return data


if __name__ == "__main__":
    if sys.argv[1:] != ["--session"]:
        raise SystemExit("Use f8-ssh from the computer with the microphone.")
    try:
        session()
    except (OSError, ValueError):
        raise SystemExit("Cannot reserve a private F8 route. Reconnect with f8-ssh.") from None
