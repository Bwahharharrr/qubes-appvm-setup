"""macOS-only F8 installation. No shell, workspace, desktop or clipboard setup."""
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import stat
import subprocess
import sys
import tempfile


BREW = ("/opt/homebrew/bin", "/usr/local/bin")
XCRUN = "/usr/bin/xcrun"
INFO = plistlib.dumps({
    "CFBundleIdentifier": "local.codex.voice.audio",
    "CFBundleName": "Codex Voice",
    "NSMicrophoneUsageDescription": "Record audio locally for review before sending to Codex.",
})


def candidates(name):
    for folder in BREW:
        path = Path(folder) / name
        if path.is_file() and os.access(path, os.X_OK):
            yield str(path)


def select_python(setup):
    for python in candidates("python3"):
        if not setup.ok(python, "-I", "-B", "-c", "import sys; sys.exit(sys.version_info < (3, 10))"):
            continue
        if not os.path.samefile(sys.executable, python):
            os.execv(python, [python, "-I", "-B", str(setup.ROOT / "setup"), *sys.argv[1:]])
        setup.PYTHON = python
        return
    raise SystemExit("macOS needs Python 3.10+ in /opt/homebrew/bin or /usr/local/bin.")


def probe(*cmd):
    return subprocess.run(cmd, text=True, capture_output=True, timeout=10)


def audio_test(path):
    test = probe(str(path), "self-test")
    if test.returncode or json.loads(test.stdout).get("ok") is not True:
        raise SystemExit("The macOS audio self-test failed. No microphone was opened.")


def build_audio(source, folder):
    info = folder / "Info.plist"
    info.write_bytes(INFO)
    binary = folder / "macos_audio"
    subprocess.run([XCRUN, "swiftc", "-O", "-module-cache-path", str(folder / "cache"),
                    str(source), "-o", str(binary),
                    "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT",
                    "-Xlinker", "__info_plist", "-Xlinker", str(info)], check=True)
    audio_test(binary)
    return binary.read_bytes()


def binding(text):
    # Compare tmux's re-quoted list-keys representation with the entire
    # checked-in bind command, not a substring such as "voice.py --open".
    return shlex.split(text[text.index("bind-key"):].strip())


class Recorder:
    def __init__(self, setup):
        self.s = setup
        self.voice = setup.VOICE
        self.endpoint = self.voice / "ssh_audio.py"
        self.audio = self.voice / "macos_audio"
        self.source = setup.ASSETS / "voice/macos_audio.swift"
        self.fragment = self.voice / "tmux.conf"
        self.main = setup.tmux_config()
        self.tmux = next(candidates("tmux"), "")
        self.ffmpeg = next(candidates("ffmpeg"), "")
        self.loader = 'source-file "' + str(self.fragment) + '"'
        self.expected = (setup.ASSETS / "voice/tmux.conf").read_text().replace(
            "/usr/bin/python3", setup.PYTHON).replace("/home/user", str(setup.HOME))

    def safe(self, path, directory=False):
        home = self.s.HOME
        if ".." in path.parts or not path.is_relative_to(home) or path == home:
            raise SystemExit("Review the destination. Only files under this home are supported.")
        current = home
        for part in path.relative_to(home).parts:
            current /= part
            if current.is_symlink():
                raise SystemExit("Review linked destination before installing: " + str(current))
            if current.exists():
                mode = current.stat()
                kind = stat.S_ISDIR if current != path or directory else stat.S_ISREG
                if not kind(mode.st_mode) or mode.st_uid != os.getuid():
                    raise SystemExit("Review file type and owner: " + str(current))

    def doctor(self):
        print("macOS F8 recorder only")
        ready = True

        def check(label, passed):
            nonlocal ready
            ready = ready and bool(passed)
            print(("[ok]   " if passed else "[need] ") + label)

        check("Python 3.10+ " + self.s.PYTHON, sys.version_info >= (3, 10))
        check("tmux " + self.tmux, self.tmux and self.s.ok(self.tmux, "-V"))
        check("Existing Codex CLI", next(candidates("codex"), None) or self.s.executable("codex"))
        encoders = probe(self.ffmpeg, "-hide_banner", "-encoders") if self.ffmpeg else None
        check("FFmpeg with libopus " + self.ffmpeg,
              encoders and not encoders.returncode and re.search(r"\blibopus\b", encoders.stdout))
        check("Apple Swift compiler", os.access(XCRUN, os.X_OK) and self.s.ok(XCRUN, "--find", "swiftc"))
        check("Checked-in voice and audio sources", self.source.is_file())
        self.safe(self.voice / "lib", directory=True)
        if (self.voice / "lib").exists():
            check("Private websockets==16.1.1", self.s.dependency_ready(self.voice / "lib"))
        else:
            check("pip for private websockets==16.1.1",
                  self.s.ok(self.s.PYTHON, "-I", "-B", "-m", "pip", "--version"))
        if not ready:
            raise SystemExit("Check macOS prerequisites. No configuration files changed.")

    def mux(self, *cmd):
        return probe(self.tmux, "-N", *cmd)

    def query(self, *cmd):
        result = self.mux(*cmd)
        if result.returncode:
            raise SystemExit("Could not verify tmux " + cmd[0] + ". Check the active server.")
        return result.stdout.strip()

    def live(self, *, allow_previous=False):
        if not self.tmux:
            raise SystemExit("A trusted tmux is required to check the active binding.")
        server = self.mux("list-sessions", "-F", "#{pid}")
        if server.returncode:
            if ("No such file or directory" in server.stderr or
                    server.stderr.startswith("no server running on ")):
                return None
            raise SystemExit("Cannot inspect the running tmux server safely.")
        pid = server.stdout.splitlines()[0]
        result = self.mux("list-keys", "-T", "root", "F8")
        if result.returncode:
            if result.stderr.strip() != "unknown key: F8":
                raise SystemExit("Could not verify the active tmux F8 binding.")
        elif binding(result.stdout) != binding(self.expected):
            # Permit an upgrade only from the exact previously installed binding.
            if (not allow_previous or not self.fragment.is_file()
                    or self.s.signature(self.fragment) != self.s.last_installed(self.fragment)
                    or binding(result.stdout) != binding(self.fragment.read_text())):
                raise SystemExit("Active tmux F8 conflict. Review the existing binding first.")
        # Ask tmux for flags only. Never retrieve pane contents or commands.
        fmt = ("#{m:*--qubes-voice-panel*,#{pane_start_command}} "
               "#{==:#{pane_current_command},codex} #{mouse} #{alternate_on} "
               "#{mouse_any_flag} #{synchronize-panes} #{pane_in_mode} #{pane_width} #{pane_height}")
        panes = self.query("list-panes", "-a", "-F", fmt)
        for row in panes.splitlines():
            panel, codex, mouse, alt, tracking, sync, mode, width, height = row.split()
            if panel == "1":
                raise SystemExit("Finish or cancel the open voice recorder before continuing.")
            if codex == "1" and ((mouse, alt, tracking, sync, mode) != ("1", "1", "1", "0", "0")
                                 or int(width) < 32 or int(height) < 12):
                print("[warn] Check Codex mouse tracking, alternate screen, sync and pane size.")
        return dict(pid=pid, mouse=self.query("show-options", "-gv", "mouse"),
                    bound=result.returncode == 0)

    def require_live(self, before):
        if before is None:
            print("No tmux server running. F8 will load on the next normal launch.")
            return
        active = self.live()
        if not active or active["pid"] != before["pid"] or not active["bound"] or active["mouse"] != "on":
            raise SystemExit("Active tmux settings differ. Check F8 and mouse before continuing.")
        print("[ok] Live F8 and mouse verified. No restart needed.")

    def snapshot(self):
        """Do not replace user edits made while compiling or installing a wheel."""
        current = {}
        for path in (self.s.tmux_config(), self.s.BACKUPS / "latest",
                     self.audio, self.fragment, self.voice / "voice.py", self.endpoint, self.s.SSH_CLIENT):
            self.safe(path)
            current[path] = None
            if path.exists():
                st = path.stat()
                current[path] = (st.st_dev, st.st_ino, st.st_mode, self.s.signature(path))
        return current

    def files(self):
        old = self.main.read_bytes() if self.main.exists() else b""
        lines = old.decode().splitlines()
        for line in lines:
            if line.lstrip().startswith("#") or line == self.loader:
                continue
            if re.search(r"\bF8\b|codex-dictation/.+conf|\bmouse\s+(?:off|0)\b", line):
                raise SystemExit("Review conflicting F8, recorder or mouse settings in " + str(self.main))
        if lines.count(self.loader) > 1:
            raise SystemExit("Remove duplicate recorder loaders before installing.")
        if self.loader not in lines:
            marker = "# qubes-vm-setup macOS F8\n" + self.loader + "\n"
            old += (b"\n" if old and not old.endswith(b"\n") else b"") + marker.encode()
        mode = self.main.stat().st_mode & 0o777 if self.main.exists() else 0o600
        voice = (self.s.ASSETS / "voice/voice.py").read_bytes()
        compile(voice, "voice.py", "exec")
        endpoint = (self.s.ASSETS / "voice/ssh_audio.py").read_bytes().replace(
            b"#!/usr/bin/python3 -I", b"#!" + self.s.PYTHON.encode() + b" -I", 1)
        compile(endpoint, "ssh_audio.py", "exec")
        return {self.voice / "voice.py": (voice, 0o600), self.fragment: (self.expected.encode(), 0o600),
                self.endpoint: (endpoint, 0o700),
                self.s.SSH_CLIENT: (self.s.launcher(), 0o700),
                self.main: (old, mode)}

    def changes(self, args):
        files = self.files()
        saved = self.s.pointer()
        info = {}
        if saved:
            self.safe(saved / "manifest.json")
            record = json.loads((saved / "manifest.json").read_bytes())
            info = record.get("macos", record.get("ssh_client", {}))
        audio_key = self.s.digest(INFO + self.source.read_bytes())
        exact = (self.audio.is_file() and info.get("audio") == audio_key and
                 self.s.signature(self.audio) == self.s.last_installed(self.audio))
        files[self.audio] = (self.audio.read_bytes() if exact else None, 0o700)
        changed = {}
        for path, (data, mode) in files.items():
            if path.exists():
                if data == path.read_bytes() and path.stat().st_mode & 0o777 == mode:
                    continue
                if (path != self.main and self.s.signature(path) != self.s.last_installed(path)
                        and not args.replace):
                    raise SystemExit("Review before replacement: " + str(path))
            changed[path] = (data, mode)
        return changed, audio_key

    def restore_live(self, before, installed):
        active = self.live(allow_previous=True)
        if not active or not active["bound"]:
            return
        if not installed:
            self.query("unbind-key", "-T", "root", "F8")
            if before and before["pid"] == active["pid"] and before["mouse"] == "off":
                self.query("set-option", "-g", "mouse", "off")

    def rollback(self):
        s = self.s
        self.safe(s.BACKUPS / "latest")
        saved = s.pointer()
        if not saved:
            raise SystemExit("No previous macOS F8 backup.")
        self.safe(saved / "manifest.json")
        record = json.loads((saved / "manifest.json").read_bytes())
        previous = record["macos"]["live"]
        allowed = {self.main, self.fragment, self.audio, self.voice / "voice.py", self.endpoint, s.SSH_CLIENT}
        for name, item in record["items"].items():
            path = s.HOME / name
            self.safe(path)
            if path not in allowed or ("saved" in item and not item["saved"].isdecimal()):
                raise SystemExit("Unrecognised macOS rollback target.")
            if "saved" in item:
                self.safe(saved / item["saved"])
        self.live()
        # Never source a user's earlier or subsequently modified fragment.
        # For upgrades the verified binding itself remains valid.
        if record["previous"] and self.s.signature(self.fragment) != self.s.last_installed(self.fragment):
            raise SystemExit("Review later edits to the installed F8 fragment before rollback.")
        s.undo(saved)
        self.restore_live(previous, bool(s.last_installed(self.fragment)))
        print("macOS F8 files restored. No session restarted. The private dependency remains.")

    def install(self, args):
        self.doctor()
        original = self.snapshot()
        changes, audio_key = self.changes(args)
        before = self.live(allow_previous=args.action == "install")
        lib = self.voice / "lib"
        if args.action == "check":
            if changes or not lib.exists():
                raise SystemExit("Installed files differ or are missing. Review ./setup install --dry-run.")
            audio_test(self.audio)
            status = json.loads(self.query_audio_status())
            permission = status["permission"]
            if permission not in {"authorized", "denied", "restricted", "notDetermined", "unknown"}:
                raise SystemExit("Unexpected macOS microphone permission status.")
            print("Microphone permission:", permission, "(no audio recorded)")
            if not status["input"] or not status["output"]:
                print("[warn] Check the default sound input and output before recording.")
            self.require_live(before)
            print("[ok] Installed F8 recorder matches. Test recording and delivery manually.")
            return
        for path in changes:
            print("Would update", path)
        if not lib.exists():
            print("Would install private websockets==16.1.1 in", lib)
        if args.dry_run:
            print("Would reload only the managed F8 fragment." if before else "Settings load at next launch.")
            print("Preview only. No configuration files written.")
            return
        self.voice.mkdir(parents=True, exist_ok=True)
        if self.audio in changes and changes[self.audio][0] is None:
            with tempfile.TemporaryDirectory(dir=self.voice) as temp:
                changes[self.audio] = (build_audio(self.source, Path(temp)), 0o700)
        self.s.dependency()
        if self.live(allow_previous=True) != before or self.snapshot() != original:
            raise SystemExit("A file or active tmux setting changed during preparation. Review and retry.")
        folder = self.s.backup(changes, macos=dict(audio=audio_key, live=before)) if changes else None
        try:
            for path, (data, mode) in changes.items():
                self.s.atomic(path, data, mode)
            if before:
                self.query("source-file", "-n", str(self.fragment))
                self.query("source-file", str(self.fragment))
            else:
                # Parse in a disposable server with no sessions, clients or user config.
                with tempfile.TemporaryDirectory(prefix="f8-", dir="/tmp") as d:
                    if probe(self.tmux, "-S", d + "/s", "-f", "/dev/null", "start-server", ";",
                             "source-file", "-n", str(self.fragment)).returncode:
                        raise SystemExit("Invalid F8 tmux fragment.")
            self.require_live(before)
            if folder:
                self.s.atomic(self.s.BACKUPS / "latest", folder.name.encode(), 0o600)
        except BaseException:
            if folder:
                self.s.undo(folder, partial=True)
                self.restore_live(before, bool(before and before["bound"]))
            raise
        print("Backup: " + str(folder) if folder else "Configuration already current.")

    def query_audio_status(self):
        result = probe(str(self.audio), "status")
        if result.returncode:
            raise SystemExit("Could not check audio device status.")
        return result.stdout


def main(setup, args):
    recorder = Recorder(setup)
    try:
        if args.action == "doctor":
            recorder.doctor()
        elif args.action == "rollback":
            recorder.rollback()
        else:
            recorder.install(args)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
        raise SystemExit("macOS F8 setup could not safely complete (" + type(exc).__name__ + ").") from None
