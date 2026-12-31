#!/usr/bin/python3 -I
"""Offline macOS installer checks using a disposable HOME and tmux server.

No login, package installation, microphone access or real Codex session needed.
The dependency stub exercises the pin and location checks. The separate voice
tests exercise the actual network library against a local server.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def exercise(root):
    home = root / "home"
    home.mkdir()
    env = dict(HOME=str(home), TMPDIR=str(root), TMUX_TMPDIR=str(root),
               XDG_CONFIG_HOME=str(home / ".config"), PATH="/usr/bin:/bin",
               SHELL="/bin/sh", TERM="xterm-256color", PIP_NO_INDEX="1")
    tmux = next(p for p in ("/opt/homebrew/bin/tmux", "/usr/local/bin/tmux")
                if os.access(p, os.X_OK))
    exe = home / ".local/bin"
    exe.mkdir(parents=True)
    (exe / "codex").symlink_to("/usr/bin/false")
    # Anything launched from user-controlled PATH instead of an absolute
    # tool path would fail. No default tmux socket is ever used.
    for name in ("tmux", "ffmpeg", "python3", "swiftc", "xcrun"):
        (exe / name).symlink_to("/usr/bin/false")
    env["PATH"] = str(exe) + ":" + env["PATH"]

    def run(*argv, good=True):
        result = subprocess.run(argv, env=env, cwd=home, capture_output=True,
                                text=True, timeout=120)
        if good != (result.returncode == 0):
            raise AssertionError((argv, result.stdout[-1200:], result.stderr[-600:]))
        return result.stdout + result.stderr

    setup = ROOT / "setup"
    direct = home / ".local/opt/codex-dictation/direct"
    state = home / ".local/state/qubes-vm-setup/backups/macos"
    config = home / ".tmux.conf"
    shell = home / ".zshrc"
    shell.write_text("# unrelated local settings\n")
    original = ("set -g history-limit 7654\n"
                "set-hook -g after-load-buffer[72] 'display-message legacy'\n"
                "set -s copy-command 'echo unchanged'\n"
                "bind -n F9 display-message other\n"
                "set -g prefix C-a\n"
                "# user whitespace  \n\n")
    config.write_text(original)
    config.chmod(0o640)
    assert "macOS" in run(setup, "doctor")
    assert "Would" in run(setup, "install", "--dry-run")
    assert not direct.exists() and not state.exists() and config.read_text() == original
    for flag in (("--mic", "unused"), ("--start-dir", str(home)), ("--install-codex",)):
        run(setup, "install", "--dry-run", *flag, good=False)
    print("PASS read-only macOS doctor, dry run and rejection of AppVM options")

    # Pre-seed only a local stub, never download a wheel during this test.
    package = direct / "lib/websockets"
    (package / "sync").mkdir(parents=True)
    version = package / "__init__.py"
    version.write_text("__version__='0.0'\n")
    (package / "sync/client.py").write_text("unix_connect = None\n")
    run(setup, "install", good=False)
    assert not state.exists() and config.read_text() == original
    version.write_text("__version__='16.1.1'\n")
    custom = "bind -n F8 display-message LOCAL_PRIVATE_VALUE\n"
    config.write_text(original + custom)
    for args in (("install",), ("install", "--replace")):
        assert "LOCAL_PRIVATE_VALUE" not in run(setup, *args, good=False)
    assert config.read_text() == original + custom
    config.unlink()
    config.symlink_to(shell)
    run(setup, "install", "--replace", good=False)
    config.unlink()
    config.write_text(original)
    config.chmod(0o640)
    assert not state.exists()
    print("PASS wrong pin, linked target, binding conflict and private output")

    def mux(*args, good=True):
        return run(tmux, "-N", *args, good=good).strip()

    def snapshot():
        return [mux(*args) for args in (
            ("list-panes", "-a", "-F", "#{pid} #{pane_id} #{pane_pid}"),
            ("show-hooks", "-g", "after-load-buffer[72]"),
            ("show-options", "-sv", "copy-command"),
            ("show-options", "-gv", "prefix"), ("list-keys", "-T", "root", "F9"))]

    assert root.is_absolute() and root.name.startswith("mac-f8-")
    run(tmux, "-f", str(config), "new-session", "-d", "/bin/sleep 300")
    try:
        assert mux("display-message", "-p", "#{socket_path}").startswith(str(root) + "/")
        before = snapshot()
        mux("set-option", "-g", "mouse", "off")
        assert mux("show-options", "-gv", "mouse") == "off"
        mux("bind", "-n", "F8", "display-message", "OTHER_PRIVATE_VALUE")
        assert "OTHER_PRIVATE_VALUE" not in run(setup, "install", good=False)
        assert not state.exists()
        mux("unbind", "-n", "F8")
        # Force a configuration edit exactly while the installer is staging
        # Swift. No compiler race or modification to the real checkout needed.
        race = """
import runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent / 'assets'))
import macos_setup
def edit_during_build(*_):
    (Path.home() / '.tmux.conf').write_bytes(b'# edited during build')
    return b'not installed'
macos_setup.build_audio = edit_during_build
sys.argv = [sys.argv[1], 'install']
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        interpreter = next(p for p in ("/opt/homebrew/bin/python3", "/usr/local/bin/python3")
                           if os.access(p, os.X_OK))
        assert "changed during" in run(interpreter, "-I", "-B", "-c", race, setup, good=False)
        assert config.read_bytes() == b"# edited during build" and not state.exists()
        config.write_text(original)
        assert "Backup:" in run(setup, "install")
        run(setup, "check")
        loader = 'source-file "' + str(direct / "tmux.conf") + '"'
        assert config.read_text().startswith(original) and config.read_text().count(loader) == 1
        assert config.stat().st_mode & 0o777 == 0o640
        helper = direct / "macos_audio"
        voice = direct / "voice.py"
        assert helper.stat().st_mode & 0o777 == 0o700
        assert voice.read_bytes() == (ROOT / "assets/voice/voice.py").read_bytes()
        endpoint = direct / "ssh_audio.py"
        assert endpoint.read_bytes().splitlines()[1:] == (ROOT / "assets/voice/ssh_audio.py").read_bytes().splitlines()[1:]
        assert endpoint.stat().st_mode & 0o777 == 0o700
        assert (exe / "f8-ssh").stat().st_mode & 0o777 == 0o700
        assert "No microphone opened" in run(exe / "f8-ssh", "--check")
        assert "No microphone opened" in run(setup, "check", "--client-only")
        assert json.loads(run(helper, "self-test"))["ok"] is True
        live = mux("list-keys", "-T", "root", "F8")
        assert str(voice) + " --open #{pane_id} #{client_pid}" in live
        assert " -I -B " in live and "display-popup" not in live
        assert mux("show-options", "-gv", "mouse") == "on"
        assert before == snapshot()
        old = (state / "latest").read_bytes()
        untouched = (helper.stat().st_mtime_ns, helper.read_bytes())
        mux("unbind", "-n", "F8")
        run(setup, "check", good=False)
        assert "already current" in run(setup, "install")
        assert mux("list-keys", "-T", "root", "F8") == live
        assert untouched == (helper.stat().st_mtime_ns, helper.read_bytes())
        assert (state / "latest").read_bytes() == old
        assert before == snapshot()
        print("PASS real tmux activation, binary self-test, scoped reload and repeat install")

        # Upgrade just one asset. Detect later edits and leave everything else intact.
        update = root / "checkout"
        shutil.copytree(ROOT / "assets", update / "assets")
        alternate = shutil.copy2(setup, update / "setup")
        target = update / "assets/voice/voice.py"
        target.write_bytes(target.read_bytes() + b"\n# trial upgrade\n")
        run(alternate, "install")
        run(alternate, "check")
        assert (state / "latest").read_bytes() != old
        run(setup, "check", good=False)
        voice.write_bytes(b"# local edit")
        run(alternate, "rollback", good=False)
        run(alternate, "install", good=False)
        assert voice.read_bytes() == b"# local edit"
        voice.write_bytes(target.read_bytes())
        run(alternate, "rollback")
        run(setup, "check")
        saved = helper.read_bytes()
        helper.write_bytes(b"#!/bin/sh\nexit 0\n")
        run(setup, "check", good=False)
        run(setup, "install", good=False)
        run(setup, "rollback", good=False)
        helper.write_bytes(saved)
        mux("bind", "-n", "F8", "display-message", "OTHER_PRIVATE_VALUE")
        run(setup, "rollback", good=False)
        assert config.read_text().count(loader) == 1
        mux("unbind", "-n", "F8")
        run(setup, "install")
        run(setup, "rollback")
        assert config.read_text() == original and config.stat().st_mode & 0o777 == 0o640
        assert not voice.exists() and not helper.exists() and not (direct / "tmux.conf").exists()
        assert not endpoint.exists() and not (exe / "f8-ssh").exists()
        assert version.is_file() and shell.read_text() == "# unrelated local settings\n"
        assert not (home / ".bashrc").exists() and not (home / ".config/autostart").exists()
        assert not (exe / "qubes-workspace").exists()
        mux("list-keys", "-T", "root", "F8", good=False)
        assert mux("show-options", "-gv", "mouse") == "off" and before == snapshot()
        run(setup, "rollback", good=False)
        print("PASS file and binary tampering, stacked rollback, unchanged session and custom hooks")
    finally:
        # No kill-server. End only the disposable sleep session created here.
        mux("kill-session")

    # A new Mac may have no existing config or active server. Preserve any
    # reviewed custom helper, including its original mode, across --replace.
    config.unlink()
    voice.write_bytes(b"# old custom helper\n")
    voice.chmod(0o640)
    run(setup, "install", good=False)
    assert not config.exists() and voice.read_bytes() == b"# old custom helper\n"
    assert "No tmux server" in run(setup, "install", "--replace")
    assert config.read_text().count(loader) == 1 and config.stat().st_mode & 0o777 == 0o600
    assert voice.stat().st_mode & 0o777 == 0o600
    run(setup, "check")
    mux("list-sessions", "-F", "#{pid}", good=False)
    # A later launch loads the single managed binding from the default path.
    run(tmux, "new-session", "-d", "/bin/sleep 60")
    try:
        assert mux("display-message", "-p", "#{socket_path}").startswith(str(root) + "/")
        assert mux("list-keys", "-T", "root", "F8") == live
        run(setup, "check")
    finally:
        mux("kill-session")
    run(setup, "rollback")
    assert voice.read_bytes() == b"# old custom helper\n" and voice.stat().st_mode & 0o777 == 0o640
    assert not config.exists() and not helper.exists() and not (direct / "tmux.conf").exists()
    assert not (home / ".config").exists() and version.exists()
    mux("list-sessions", "-F", "#{pid}", good=False)
    print("PASS no-server install, first launch, reviewed replacement and original mode restored")


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("Run this test on macOS.")
    with tempfile.TemporaryDirectory(prefix="mac-f8-", dir="/private/tmp") as folder:
        exercise(Path(folder))
