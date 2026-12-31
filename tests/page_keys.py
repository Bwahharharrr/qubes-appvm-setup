#!/usr/bin/python3 -I
"""Exercise actual terminal escape sequences on disposable Linux tmux panes."""
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from ssh_tmux import Terminal, wait

UP, DOWN = b"\x1b[5~", b"\x1b[6~"
SHIFT_UP, SHIFT_DOWN = b"\x1b[5;2~", b"\x1b[6;2~"
# Provide a process with an exact kernel name and a private key log.
# A separate process group simulates a background SSH job on that same tty.
READER = """import os,sys,tty,subprocess
from pathlib import Path
tty.setraw(0)
if sys.argv[1]=='local':
    subprocess.Popen(['./ssh','-c','import time; time.sleep(90)'],preexec_fn=os.setpgrp)
os.write(1,b'line\\r\\n'*150)
with Path(sys.argv[1]+".log").open('wb',buffering=0) as f:
    while True:
        data=os.read(0,4096)
        if not data: break
        f.write(data)
"""


def test(home):
    bindings = runpy.run_path(str(ROOT / "setup"))["page_bindings"]
    custom = bindings("bind -T root S-PPage display custom\nunbind-key -n S-PageDown\n")
    assert "bind-key -n S-" not in custom and "bind-key -n PageDown" in custom
    conf = home / "test.conf"
    conf.write_text(bindings("") + "\n")
    (home / "reader.py").write_text(READER)
    for name in ("ssh", "f8-ssh", "ssh-agent", "shell"):
        (home / name).symlink_to(sys.executable)
    env = dict(HOME=str(home), SHELL="/bin/sh", PATH="/usr/bin:/bin", TERM="xterm-256color")
    cmd = ["/usr/bin/tmux", "-S", str(home / "private.sock"), "-f", str(conf)]

    def mux(*args):
        return subprocess.check_output([*cmd, *args], env=env, cwd=home, text=True, timeout=4).strip()

    def display(fmt):
        return mux("display-message", "-pt", "main:", fmt)

    def press(keys, log, expected):
        path = home / (log + ".log")
        before = path.read_bytes()
        terminal.key(keys + b"!")
        wait(lambda: len(path.read_bytes()) > len(before) and path.read_bytes().endswith(b"!"))
        assert path.read_bytes()[len(before):] == expected + b"!", (log, path.read_bytes()[len(before):])

    mux("new-session", "-d", "-s", "main", "-n", "ssh", "./shell", "reader.py", "local")
    terminal = Terminal([*cmd, "attach", "-t", "main"], env, home)
    try:
        wait(lambda: (home / "local.log").exists() and display("#{session_attached}") == "1")
        mux("select-pane", "-t", "main:", "-T", "f8-ssh")
        press(UP + DOWN, "local", b"")
        press(SHIFT_UP + SHIFT_DOWN, "local", SHIFT_UP + SHIFT_DOWN)
        print("PASS SSH-like names and background SSH do not trigger forwarding", flush=True)
        mux("new-session", "-ds", "other", "sleep 90")
        mux("new-window", "-dt", "other:", "sleep 90")
        for name in ("ssh-agent", "ssh", "f8-ssh"):
            pane = mux("split-window", "-t", "main:", "-P", "-F", "#{pane_id}",
                       "./" + name, "reader.py", name)
            wait(lambda: (home / (name + ".log")).exists())
            remote = name != "ssh-agent"
            press(UP + DOWN, name, UP + DOWN if remote else b"")
            press(SHIFT_UP + SHIFT_DOWN, name, UP + DOWN if remote else SHIFT_UP + SHIFT_DOWN)
            if remote:
                press((UP + DOWN) * 25, name, (UP + DOWN) * 25)
                mux("set-window-option", "-t", pane, "synchronize-panes", "on")
                # Only the trailing marker should reach the synchronized panes.
                press(UP + DOWN, name, b"")
                wait(lambda: (home / "local.log").read_bytes().endswith(b"!"))
                before_copy = (home / (name + ".log")).read_bytes()
                mux("set-window-option", "-t", pane, "synchronize-panes", "off")
                mux("copy-mode", "-t", pane)
                terminal.key(UP)
                wait(lambda: int(display("#{scroll_position}") or 0) > 0)
                terminal.key(DOWN)
                wait(lambda: int(display("#{scroll_position}") or 0) == 0)
                mux("send-keys", "-t", pane, "-X", "cancel")
                assert (home / (name + ".log")).read_bytes() == before_copy
                for _ in range(5):
                    mux("new-window", "-dt", "main:8", "sleep 90")
                    terminal.key(DOWN)
                    wait(lambda: display("#{window_index}") == "8")
                    terminal.key(UP)
                    wait(lambda: display("#{pane_id}") == pane)
                    press(SHIFT_DOWN + SHIFT_UP, name, DOWN + UP)
                    mux("kill-window", "-t", "main:8")
                    press(DOWN + UP, name, DOWN + UP)
                print("PASS", name, "split pane, bursts, copy mode and five 1→2→1 cycles", flush=True)
            mux("kill-pane", "-t", pane)
            press(UP + DOWN, "local", b"")
        assert (home / "local.log").read_bytes() == b"!" + SHIFT_UP + SHIFT_DOWN + b"!!!!!!"
        print("PASS other panes and sessions unaffected, local keys restored after SSH exits")
    finally:
        mux("kill-server")
        terminal.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="page-keys-") as tmp:
        test(Path(tmp))
