#!/usr/bin/python3 -I
"""Exercise a real isolated tmux server with a disposable HOME and fake Codex."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TID = "11111111-1111-4444-8888-111111111111"
STUB = """#!/usr/bin/python3
import os, time, sys, json
from pathlib import Path
h=Path.home()
if len(sys.argv)==1:
    (h/'new').touch()
    os.execv(sys.argv[0],[sys.argv[0],'resume','THREAD'])
(h/'invocations').open('a').write(json.dumps([sys.argv[1:],os.getcwd()])+'\\n')
time.sleep(150)
""".replace("THREAD", TID)


def run_tests(h, display_env=None):
    env = dict(
        os.environ,
        HOME=str(h),
        SHELL="/bin/bash",
        TMUX_TMPDIR=str(h),
        CODEX_HOME=str(h / ".codex"),
        XDG_CONFIG_HOME=str(h / ".config"),
        PATH=str(h / ".local/bin") + ":/usr/bin:/bin",
        TERM="xterm-256color",
    )
    if display_env:
        env.update(
            {k: display_env[k] for k in ("DISPLAY", "XAUTHORITY", "GDK_BACKEND", "NO_AT_BRIDGE")}
        )
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)
    for k in ("TMUX", "TMUX_PANE", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "BASH_ENV"):
        env.pop(k, None)
    # Never talk to the user's actual tmux socket or actual Codex.
    assert str(h).startswith("/tmp/qubes-workspace-") and not (h / ".codex").exists()

    def run(*args, success=True):
        proc = subprocess.run(args, env=env, text=True, cwd=h, capture_output=True, timeout=60)
        if (proc.returncode == 0) != success:
            raise AssertionError((args, proc.stdout[-800:], proc.stderr[-800:]))
        return proc.stdout.strip()

    def mux(*args):
        return run("tmux", *args)

    def check_page_keys():
        for key, action, scroll in (("PageUp", "previous-window", "page-up"),
                                    ("PageDown", "next-window", "page-down")):
            binding = mux("list-keys", "-T", "root", key)
            assert action in binding and "#{session_windows}" in binding and "send-keys " + key in binding
            shifted = mux("list-keys", "-T", "root", "S-" + key)
            assert "send-keys " + key in shifted and "send-keys S-" + key in shifted
            for table in ("copy-mode", "copy-mode-vi"):
                assert mux("list-keys", "-T", table, key).endswith(" " + scroll)

    def wait(check, seconds=8):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if check():
                return
            time.sleep(0.15)
        raise AssertionError("timed out waiting for " + str(check))

    exe = h / ".local/bin"
    exe.mkdir(parents=True)
    # Exercise the Qubes layout with a user-local tmux, including on hosts
    # without /usr/bin/tmux. The isolated test PATH starts at this directory.
    (exe / "tmux").symlink_to(shutil.which("tmux"))
    # Use a Python interpreter alias so both /proc/comm and argv[0] are codex.
    (h / "stub").mkdir()
    (h / "stub/codex").symlink_to("/usr/bin/python3")
    (exe / "codex").write_text(STUB.replace("#!/usr/bin/python3", "#!" + str(h / "stub/codex")))
    (exe / "codex").chmod(0o700)
    app = exe / "qubes-workspace"
    setup = ROOT / "setup"
    state = h / ".local/state/qubes-vm-setup"
    initial = "set -g history-limit 7654\n"
    (h / ".tmux.conf").write_text(initial)
    (h / ".bashrc").write_text("export QUBE_TEST_FLAG=on\n")
    (h / ".bash_profile").write_text('source "$HOME/.bashrc"\n')
    wd = h / "work and $(touch bad)"
    wd.mkdir()
    # Optional cache for offline repeated testing. The normal path installs a fresh wheel.
    src = os.getenv("QVM_TEST_LIB")
    if src:
        shutil.copytree(src, h / ".local/opt/codex-dictation/direct/lib")
    # Legacy unindexed clipboard hooks survive adding the managed slot 72.
    config = h / ".tmux.conf"
    codex_config = h / ".codex/config.toml"
    codex_config.parent.mkdir(mode=0o700)
    original_codex = '# Keep this\n[tui] # local\ntheme = "test"\n[features]\nexample = false\n'
    codex_config.write_text(original_codex)
    config.write_text(initial + "set-hook -g after-load-buffer 'display-message legacy'\n")
    preview = run(setup, "install", "--dry-run", "--start-dir", wd)
    assert "Would update" in preview and "Review before replacement:" in preview
    assert "Unindexed after-load-buffer" in preview
    assert codex_config.read_text() == original_codex
    config.write_text(initial + "bind-key -n PageUp copy-mode -u\n")
    assert "Review before replacement:" in run(setup, "install", "--dry-run")
    config.write_text(initial)
    assert not app.exists()
    wrapper = exe / "f8-ssh"
    run(setup, "install", "--client-only", "--dry-run")
    assert not wrapper.exists()
    run(setup, "install", "--client-only")
    standalone = wrapper.read_bytes()
    assert not app.exists() and config.read_text() == initial and codex_config.read_text() == original_codex
    wrapper.write_bytes(b"local edit")
    run(setup, "rollback", "--client-only", success=False)
    assert wrapper.read_bytes() == b"local edit"
    wrapper.write_bytes(standalone)
    run(setup, "rollback", "--client-only")
    assert not wrapper.exists()
    run(setup, "install", "--start-dir", wd)
    assert wrapper.read_bytes() == standalone
    with zipfile.ZipFile(wrapper) as z:
        assert set(z.namelist()) == {"__main__.py", "ssh_audio.py"}
        assert z.read("__main__.py") == (ROOT / "assets/voice/ssh_client.py").read_bytes()
        assert z.read("ssh_audio.py") == (ROOT / "assets/voice/ssh_audio.py").read_bytes()
    assert wrapper.stat().st_mode & 0o777 == 0o700
    assert "No microphone opened" in run(wrapper, "--check")
    assert "No microphone opened" in run(setup, "check", "--client-only")
    run(setup, "rollback", "--client-only", success=False)
    print("PASS normal install includes an independent f8-ssh and keeps full profile rollback separate")
    if sys.version_info >= (3, 11):
        import tomllib
        contents = tomllib.loads(codex_config.read_text())
        assert contents["tui"].pop("terminal_title") == ["activity", "thread-name", "project-name", "thread-id"]
        assert contents == tomllib.loads(original_codex)
        installed_codex = codex_config.read_text()
        for custom in ('[tui]\nterminal_title = ["project-name"]\n', "tui.terminal_title = []\n"):
            codex_config.write_text(custom)
            assert str(codex_config) not in run(setup, "install", "--dry-run")
        codex_config.write_text(installed_codex)
        print("PASS default title adds a thread ID and existing custom titles are preserved")
    repeated = run(setup, "install")
    assert "already current" in repeated, repeated
    assert "on" == run("/bin/bash", "-ic", 'printf "%s" "$QUBE_TEST_FLAG"')
    assert not (h / "new").exists()
    run(setup, "check")
    print("PASS clean install, repeat install, shell guard and check")

    # An unrelated update can be newer than the last recorder install.
    # Test an upgrade on a private copy of the assets, never the checkout.
    update = h / "update"
    shutil.copytree(ROOT / "assets", update / "assets")
    installer = shutil.copy2(setup, update / "setup")
    source = update / "assets/voice/voice.py"
    source.write_text(source.read_text() + "\n# Synthetic recorder upgrade\n")
    recorder = h / ".local/opt/codex-dictation/direct/voice.py"
    original_recorder = recorder.read_bytes()
    run(setup, "install", "--start-dir", h)
    assert "Review before replacement" not in run(installer, "install", "--dry-run")
    run(installer, "install")
    assert b"Synthetic recorder upgrade" in recorder.read_bytes()
    # Even a match to an older version must be flagged after a local edit.
    upgraded = recorder.read_bytes()
    recorder.write_bytes(original_recorder)
    assert "Review before replacement" in run(installer, "install", "--dry-run")
    recorder.write_bytes(upgraded)
    run(installer, "rollback")
    run(setup, "rollback")
    assert recorder.read_bytes() == original_recorder
    run(setup, "check")
    print("PASS voice upgrade after a partial install, local edit detection and rollback")
    clients = []

    def launch(*args):
        client = subprocess.Popen(
            args, env=env, cwd=h, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        clients.append(client)

    try:
        if display_env:
            entry = (h / ".config/autostart/tmux.desktop").read_text()
            launch(
                *shlex.split(
                    next(line[5:] for line in entry.splitlines() if line.startswith("Exec="))
                )
            )
            wait(lambda: (h / "invocations").exists(), 15)
            launch("xfce4-terminal", "--disable-server", "--execute", "/bin/bash", "-i")
            wait(lambda: len(mux("list-clients", "-F", "#{session_name}").splitlines()) == 2)
            assert mux("list-clients", "-F", "#{session_name}").splitlines() == ["main", "main"]
            print("PASS two XFCE windows share main through the desktop command and Bash")
        else:
            run(app, "prepare")
        assert mux("display-message", "-p", "#{socket_path}").startswith(str(h) + "/")
        wait(lambda: (h / "invocations").exists())
        assert (h / "new").is_file()
        assert mux("show", "-gv", "history-limit") == "7654"
        assert mux("show", "-gv", "mouse") == "on"
        check_page_keys()
        highlight = "fg=colour231,bg=colour18,bold"
        assert mux("show", "-gwv", "window-status-current-style") == highlight
        assert mux("show", "-gwv", "window-status-style") == "default"
        mux("set", "-gw", "window-status-current-style", "fg=red")
        binding = "direct/voice.py --open #{pane_id} #{client_pid}"
        assert binding in mux("list-keys", "-T", "root", "F8")
        assert "tmux-x11-copy" in mux("show-hooks", "-g", "after-load-buffer")
        assert "send-keys -M" in mux("list-keys", "-T", "root", "MouseDrag1Pane")
        assert "copy-mode -e" in mux("list-keys", "-T", "root", "WheelUpPane")
        assert "codex" == mux("list-panes", "-F", "#{pane_current_command}")
        # Repair live drift without losing the session or replacing the pane process.
        identity = "#{pid} #{session_id} #{pane_pid}"
        before = mux("display-message", "-p", identity)
        mux("unbind-key", "-T", "root", "S-PageDown")
        mux("unbind-key", "-T", "root", "PageUp")
        mux("bind-key", "-T", "root", "PageDown", "next-window")  # legacy static binding
        mux("unbind-key", "-T", "root", "F8")
        drift = run(setup, "check", success=False)
        assert "Active tmux PageUp" in drift and "Active tmux PageDown" in drift, drift
        assert "Active tmux S-PageDown" in drift, drift
        assert "Active tmux F8" in drift, drift
        # A popup pointing to the correct path still blocks chat scrolling.
        mux("bind-key", "-T", "root", "F8", "display-popup", "-E",
            str(recorder) + " --open #{pane_id} #{client_pid}")
        assert binding in mux("list-keys", "-T", "root", "F8")
        assert "Active tmux F8" in run(setup, "check", success=False)
        assert "Live main preserved" in run(setup, "install")
        check_page_keys()
        print("PASS repaired Page Up and Page Down window switching and kept copy-mode scrolling")
        assert mux("show", "-gwv", "window-status-current-style") == "fg=red"
        print("PASS active window highlighted by default and custom style preserved on reload")
        active = mux("list-keys", "-T", "root", "F8")
        assert binding in active and "display-popup" not in active
        assert mux("display-message", "-p", identity) == before
        print("PASS detected missing and popup F8 bindings and repaired F8 without restarting tmux or Codex")
        run(app, "prepare")
        assert mux("list-windows", "-F", "#{window_index}") == "0"
        print("PASS Codex in first pane, scrolling, drag, voice and clipboard bindings")

        # Two Codex windows in the same folder. Only the final ID identifies a chat.
        other = "22222222-2222-4222-8222-222222222222"
        index = h / ".codex/session_index.jsonl"

        def record_name(tid, name):
            with index.open("a") as stream:
                stream.write(json.dumps(dict(id=tid, thread_name=name, updated_at=time.time())) + "\n")

        def label(target):
            return mux("display-message", "-pt", target, "#{window_name}")

        mux("new-window", "-d", "-t", "main:1", "-n", "Second", "-c", str(wd),
            str(h / "stub/codex"), "-c", "import time; time.sleep(60)")
        title = "⠋ Shared | work | " + TID[:29] + "..."
        mux("select-pane", "-t", "main:0", "-T", title)
        mux("select-pane", "-t", "main:1", "-T", "Shared | work | " + other)
        index.write_text("bad record\n")
        record_name(TID, "First")
        name = "Planning | Phase #2 #{pane_id};"
        record_name(TID, name)
        wait(lambda: label("main:0") == name)
        assert label("main:1") == "Second"
        assert mux("display-message", "-pt", "main:0", "#{pane_title}") == title
        mux("rename-window", "-t", "main:0", "Manual")
        record_name(other, "Other work")
        wait(lambda: label("main:1") == "Other work")
        assert label("main:0") == "Manual"
        assert mux("display-message", "-p", identity) == before
        record_name(TID, "Next name")
        wait(lambda: label("main:0") == "Next name")
        record_name(TID[:-1] + "2", "Ambiguous")
        record_name(TID, "Do not guess")
        record_name(other, "Updated")
        wait(lambda: label("main:1") == "Updated")
        assert label("main:0") == "Next name"
        print("PASS chat renames follow full and shortened IDs, preserve overrides and skip ambiguity")

        # A running chat predating setup has no title ID until it is reopened.
        # Its verified resume argument and exact visible name must agree.
        def legacy_title(name):
            mux("select-pane", "-t", "main:0", "-T", "⠋ " + name + " | " + wd.name)

        legacy_title("Trading UI")
        mux("select-pane", "-t", "main:1", "-T", "Trading UI | " + wd.name)
        record_name(TID, "Trading UI")
        wait(lambda: label("main:0") == "Trading UI")
        assert label("main:1") == "Updated"  # same title, no resume ID
        mux("rename-window", "-t", "main:0", "Keep me")
        record_name(TID, "Wrong chat")
        time.sleep(1)
        assert label("main:0") == "Keep me"
        # The name record can arrive before the pane title.
        record_name(TID, "Next | Name")
        time.sleep(1)
        legacy_title("Next | Name")
        wait(lambda: label("main:0") == "Next | Name")
        record_name(TID, "Late title")
        time.sleep(1)
        mux("rename-window", "-t", "main:0", "Manual override")
        legacy_title("Late title")
        time.sleep(1)
        assert label("main:0") == "Manual override"
        mux("select-pane", "-t", "main:0", "-T", "Unrelated | " + other)
        record_name(TID, "Unrelated")
        time.sleep(1)
        assert label("main:0") == "Manual override"  # explicit ID beats stale argv
        assert mux("display-message", "-p", identity) == before
        mux("kill-window", "-t", "main:1")
        print("PASS existing resumed pane follows renames without title ID and ignores mismatched chats")

        mux("split-window", "-h", "-c", str(h))
        mux("split-window", "-v", "-c", str(wd))
        mux("rename-window", "Review work")
        mux("new-window", "-t", "main:3", "-c", str(h))
        mux("select-window", "-t", "main:0")
        mux("select-pane", "-t", "main:0.1")
        mux("send-keys", "-t", "main:3.0", "echo SECRET_FIXTURE; sleep 100", "Enter")
        time.sleep(0.5)
        fmt = "#{window_index} #{pane_index} #{pane_active} #{pane_current_path} #{pane_width}x#{pane_height}"
        expected = mux("list-panes", "-s", "-F", fmt)
        run(app, "save")
        snapshot = state / "session.json"
        saved = snapshot.read_text()
        assert "SECRET_FIXTURE" not in saved and "sleep" not in saved
        assert TID in saved, saved
        assert snapshot.stat().st_mode & 0o777 == 0o600
        print("PASS snapshot saved the thread and layout without command text")
        wait(lambda: (state / "watch.ok").exists(), 17)
        assert "Recent good snapshot: True" in run(app, "status")
        # Verify an upgrade replaces the watcher only, even in an attached session.
        source = update / "assets/qubes-workspace"
        source.write_text(source.read_text() + "\n# Synthetic saver upgrade\n")
        assert "Retired the previous workspace saver" in run(installer, "install")
        assert set(mux("list-panes", "-s", "-F", "#{pane_in_mode}").splitlines()) == {"0"}
        assert mux("list-panes", "-s", "-F", fmt) == expected
        run(installer, "rollback")
        run(app, "save")
        saved = snapshot.read_bytes()
        beat = (state / "watch.ok").stat().st_mtime_ns
        voice = mux("split-window", "-P", "-F", "#{pane_id}", "-l", "6",
                    "/bin/sh", "-c", "exec sleep 45", "--qubes-voice-panel")
        assert "Keeping the previous workspace" in run(app, "save")
        wait(lambda: (state / "watch.ok").stat().st_mtime_ns > beat, 19)
        assert snapshot.read_bytes() == saved
        mux("kill-pane", "-t", voice)
        assert mux("list-panes", "-s", "-F", fmt) == expected
        print("PASS a temporary voice panel never replaces the saved layout")
        sock = h / ("tmux-" + str(os.getuid())) / "default"
        beat = (state / "watch.ok").stat().st_mtime_ns
        run("tmux", "-S", str(sock), "kill-server")
        time.sleep(0.6)
        if display_env:
            launch(
                *shlex.split(
                    next(line[5:] for line in entry.splitlines() if line.startswith("Exec="))
                )
            )
        else:
            run(app, "prepare")
        wait(lambda: len((h / "invocations").read_text().splitlines()) == 2)
        if display_env:
            time.sleep(0.8)
        actual = mux("list-panes", "-s", "-F", fmt)
        assert actual == expected, (actual, expected)
        assert "Review work" == mux("display-message", "-p", "#{window_name}")
        check_page_keys()
        assert mux("show", "-gwv", "window-status-current-style") == highlight
        assert "bash" == mux("display-message", "-p", "-t", "main:3.0", "#{pane_current_command}")
        assert json.loads((h / "invocations").read_text().splitlines()[-1]) == [
            ["resume", TID],
            str(wd),
        ]
        assert not (h / "bad").exists()
        print(
            "PASS cold start restored 2 windows, 4 panes, directories, focus, thread and no command replay"
        )
        run(setup, "check")
        assert mux("list-sessions", "-F", "#{session_name}") == "main"
        wait(lambda: (state / "watch.ok").stat().st_mtime_ns > beat, 18)
        print("PASS automatic saving active after cold start")
        run(setup, "rollback")
        assert (h / ".tmux.conf").read_text() == initial and not app.exists()
        assert not wrapper.exists() and not (recorder.parent / "ssh_audio.py").exists()
        assert (h / ".bashrc").read_text() == "export QUBE_TEST_FLAG=on\n"
        assert codex_config.read_text() == original_codex
        print("PASS rollback restored original configuration")
    finally:
        # Only this test's private socket is permitted here.
        sock = h / ("tmux-" + str(os.getuid())) / "default"
        if sock.exists():
            subprocess.run(["tmux", "-S", str(sock), "kill-server"], env=env, capture_output=True)

        for proc in clients:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="qubes-workspace-", dir="/tmp") as d:
        if "--desktop" in sys.argv:
            sys.path.insert(0, str(ROOT / "tests"))
            from clipboard import nested_display

            with nested_display(Path(d)) as (env, _):
                run_tests(Path(d), env)
        else:
            run_tests(Path(d))
