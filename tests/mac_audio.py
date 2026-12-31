#!/usr/bin/python3 -I
"""Mac-only tests. No microphone or Codex access. Optional real output of digital silence."""
import argparse
import base64
import ctypes
import io
import select
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import select
import stat
import subprocess
import sys
import tempfile
import time
import types
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

if sys.platform != "darwin":
    raise SystemExit("Run on macOS")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check-pane", help="also verify this foreground Codex pane (metadata only)")
parser.add_argument("--silent-replay", action="store_true",
                    help="also send digital zeros through the default Mac output device")
args = parser.parse_args()
src = Path(__file__).resolve().parents[1] / "assets/voice"
# Do not need an installation, credentials or a running app-server.
sys.modules["websockets.sync.client"] = types.SimpleNamespace(unix_connect=None)
spec = importlib.util.spec_from_file_location("voice", src / "voice.py")
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


def require(ok):
    if not ok:
        raise SystemExit("Mac voice check failed")


def refused(fn, message):
    try:
        fn()
    except voice.Problem as error:
        require(message in str(error))
        return
    raise SystemExit("Expected a safe refusal")


for executable in (voice.TMUX, voice.FFMPEG):
    require(Path(executable).parent in (Path("/opt/homebrew/bin"), Path("/usr/local/bin")))
require(voice.CAPTURE == [str(src / "macos_audio"), "record"])
require(voice.PLAY == [str(src / "macos_audio"), "play"])
if args.check_pane:
    identity = voice.target(args.check_pane)
    require(identity == voice.target(args.check_pane) and identity[1].isdecimal())
    require(identity[2])
    print("Foreground Codex identity stable (metadata only).", flush=True)

uid = b"01234567-89ab-cdef-0123-456789abcdef"
argv = b"/opt/example/codex\0\0codex\0resume\0" + uid + b"\0"
require(voice._mac_hint((3).to_bytes(4, "little") + argv) == uid.decode())
require(voice._mac_hint((2).to_bytes(4, "little") + argv) is None)
refused(lambda: voice._mac_hint(b"truncated"), "arguments")
for device in ("/dev/pts/1", "/dev/ttysx", "/dev/ttys01/.."):
    with patch.object(voice, "mux", return_value=f"codex|{device}|0|%1|1"):
        refused(lambda: voice.target("%1"), "pane")

# Exercise kernel snapshots without access to a real process or terminal.
class FakeKernel:
    changed = False
    fault = ""

    def proc_pidinfo(self, pid, mode, arg, buf, size):
        data = buf._obj
        data.pid = pid
        data.tdev = 101
        data.uid = data.ruid = os.getuid()
        data.tpgid = data.pgid = 7
        data.comm = b"codex"
        data.seconds = 10
        if pid == 7:
            if self.fault == "owner":
                data.uid += 1
            elif self.fault == "tty":
                data.tdev += 1
            elif self.fault == "background":
                data.tpgid += 1
            elif self.fault == "program":
                data.comm = b"other"
            elif self.fault == "reuse" and self.changed:
                data.micros += 1
        return size

    def sysctl(self, mib, count, buf, length, new, size):
        self.changed = True
        data = (3).to_bytes(4, "little") + argv
        buf.raw = data
        length._obj.value = len(data)
        return 0


kernel = FakeKernel()
tty = types.SimpleNamespace(st_uid=os.getuid(), st_rdev=101, st_mode=stat.S_IFCHR)
with patch.object(ctypes, "CDLL", return_value=kernel), patch.object(os, "stat", return_value=tty):
    require(voice._mac_foreground("tty", 2) == ("7", (10, 0), uid.decode()))
    for kernel.fault in ("owner", "tty", "background", "program", "reuse"):
        kernel.changed = False
        refused(lambda: voice._mac_foreground("tty", 2), "foreground")

# A synthetic failure must never lead to a review of partial audio.
with patch.object(voice, "size", return_value=(64, 7)), patch.object(voice, "paint") as paint:
    voice.recording_screen({"name": "test", "id": "synthetic"}, 5, -54, True)
    require("Mac input" in str(paint.call_args) and "qube" not in str(paint.call_args).lower())
with patch.object(voice, "show") as opening, patch.object(voice, "recording_screen"), patch.object(voice, "key", return_value=""):
    for status, reason in ((3, "permission"), (4, "timed out"), (5, "unavailable")):
        fake = [sys.executable, "-I", "-B", "-c",
                f"import os; os.write(1, b'X'*10000); os._exit({status})"]
        with patch.object(voice, "CAPTURE", fake):
            refused(lambda: voice.record({}), reason)
            require("Allow access if prompted" in str(opening.call_args))
    fake = [sys.executable, "-I", "-B", "-c", "import time; time.sleep(10)"]
    with patch.object(voice, "CAPTURE", fake), patch.object(voice.time, "monotonic",
            side_effect=[0., 60.] + [60.] * 200):
        refused(lambda: voice.record({}), "timed out")
print("Mac paths, argv bounds, exclusions and synthetic capture refusals passed.", flush=True)

# Run the real capture → review path with a short, non-buffer-aligned limit.
# Isolate the UI and the send boundary, including the recorder's terminal setup.
require((voice.RATE, voice.BPS, voice.LIMIT) == (16000, 32000, 3600 * 16000 * 2))


def cutoff(sample, decision, error=None):
    limit = 32002
    code = ("import sys,time; sys.stdout.buffer.write(" + repr(sample)
            + "*20000); sys.stdout.buffer.flush(); time.sleep(10)") if sample else "raise SystemExit(3)"
    command = [sys.executable, "-I", "-B", "-c", code]
    linger = iter(([0], []))  # Held Enter from the recording, then a quiet interval.

    def ready(read, write, exc, timeout):
        if len(read) == 2:
            return select.select(read[1:], write, exc, timeout)  # Synthetic pipe only.
        return next(linger) if timeout == .35 else [], [], []

    submit, review = Mock(return_value=False), Mock(wraps=voice.review)
    show, screen = Mock(), Mock()
    with patch.object(voice.ssh_audio, "route", return_value=None), \
            patch.object(voice, "target", return_value=(None,)), patch.multiple(
            voice, LIMIT=limit, CAPTURE=command, panel_state=None, Panel=Mock(),
            guard_controls=Mock(),
            sys=types.SimpleNamespace(platform="darwin", argv=["voice", "--qubes-voice-panel", "%1"]),
            resource=Mock(), tty=Mock(), termios=Mock(), select=types.SimpleNamespace(select=ready),
            choose=Mock(return_value={}), show=show,
            recording_screen=Mock(), review_screen=screen, key=Mock(side_effect=["enter", decision]),
            submit=submit, review=review), redirect_stdout(io.StringIO()):
        voice.main()
    if error:
        require(error in str(show.call_args))
        review.assert_not_called()
    else:
        expected = sample * (limit // 2)
        require(review.call_count == 1 and review.call_args.args == ({}, expected))
        screen.assert_called_once_with({}, limit / 32000)
        payload = voice.encode(review.call_args.args[1], False)["url"].split(",", 1)[1]
        with voice.wave.open(io.BytesIO(base64.b64decode(payload))) as wav:
            require(wav.getparams()[:4] == (1, 2, 16000, limit // 2))
            require(wav.readframes(limit // 2) == expected)
    if decision == "a" and not error:
        submit.assert_called_once_with("%1", (None,), {}, expected, "a")
    else:
        submit.assert_not_called()


cutoff(b"\x34\x81", "cancel")
cutoff(b"\x34\x81", "a")
cutoff(b"\0\0", "a", "No microphone signal")
cutoff(None, "a", "permission denied")
print("One-hour configuration, scaled PCM cutoff, review and no-send guards passed.", flush=True)

with tempfile.TemporaryDirectory(prefix="voice-audio-") as temp:
    root = Path(temp)
    helper = root / "macos_audio"
    plist = root / "Info.plist"
    plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "local.codex.voice.audio",
                                    "CFBundleName": "Codex Voice",
                                    "NSMicrophoneUsageDescription": "Record locally for review."}))
    subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", "-module-cache-path", str(root / "cache"),
                    str(src / "macos_audio.swift"), "-o", str(helper),
                    "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT",
                    "-Xlinker", "__info_plist", "-Xlinker", str(plist)], check=True)
    def check(mode):
        return json.loads(subprocess.check_output([helper, mode], timeout=8))
    before = check("status")
    require(before["permission"] in {"authorized", "denied", "restricted", "notDetermined", "unknown"})
    require(all(isinstance(before[k], bool) for k in ("input", "output")))
    require(check("self-test")["ok"] is True)
    require(check("status")["permission"] == before["permission"])
    require(subprocess.run([helper, "invalid"], timeout=3).returncode != 0)
    print("Native conversion and read-only status passed. No microphone opened.", flush=True)
    if args.silent_replay:
        require(before["output"])
        # One sample, partial and full buffers, a queue rollover, sustained playback
        # and odd-byte input while several buffers are still playing.
        for size in (16000, 2, 3202, 9600, 96000, 0, 9601):
            start = time.monotonic()
            result = subprocess.run([helper, "play"], input=bytes(size), timeout=10, capture_output=True)
            elapsed = time.monotonic() - start
            expected = 5 if size % 2 else 0
            if result.returncode != expected:
                raise SystemExit(f"Silent replay of {size} bytes returned {result.returncode}, expected {expected}")
            require(not result.stdout)
            if not expected:
                require(elapsed >= size / voice.BPS - 0.1)
            print(f"Silent replay {size} bytes, exit {expected}, {elapsed:.2f}s", flush=True)
        require(check("status")["permission"] == before["permission"])
