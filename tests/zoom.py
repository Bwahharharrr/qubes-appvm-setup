#!/usr/bin/python3 -I
"""Check real XFCE grid changes and the next launch on a disposable X display."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from clipboard import nested_display


def wait(check):
    for _ in range(100):
        if check():
            return
        time.sleep(.1)
    raise AssertionError("Timed out waiting for zoom change")


def verify(home):
    with nested_display(home) as (env, socket):
        local = home / ".local/bin"
        local.mkdir(parents=True)
        saved = home / ".local/state/qubes-vm-setup/terminal-zoom"
        terminal = local / "qubes-terminal"
        terminal.write_text((ROOT / "assets/qubes-terminal").read_text().replace(
            "__TERMINAL__", shutil.which("xfce4-terminal")))
        terminal.chmod(0o700)
        conf = home / ".tmux.conf"
        hooks = (ROOT / "assets/tmux.conf.in").read_text().splitlines()
        conf.write_text("".join(line.replace("__HOME__", str(home)) + "\n"
                                for line in hooks if line.startswith("set-hook -g client-attached")))
        workspace = local / "qubes-workspace"
        workspace.write_text(f"#!/bin/sh\ntmux -S {socket} -f {conf} new-session -d -s main 'sleep 120' 2>/dev/null\nexec tmux -S {socket} attach -t main\n")
        workspace.chmod(0o700)

        def run(*args):
            return subprocess.check_output(args, env=env, text=True, timeout=8).strip()

        def launch():
            child = subprocess.Popen([terminal], env=env)
            window = run(
                "xdotool", "search", "--sync", "--onlyvisible", "--all", "--pid", str(child.pid),
                "--class", "xfce4-terminal")
            lock = saved.parent / f"zoom-{window}.lock"
            wait(lambda: lock.exists() and lock.read_text().strip() in
                 run("tmux", "-S", str(socket), "list-clients", "-F", "#{client_pid}").splitlines())
            run("xdotool", "windowfocus", window)
            return child, window

        def expect(level):
            wait(lambda: saved.exists() and saved.read_text().strip() == str(level))

        child, window = launch()
        expect(0)
        for key, level in [("ctrl+plus", 1), ("ctrl+plus", 2), ("ctrl+minus", 1),
                           ("ctrl+0", 0), ("ctrl+minus", -1), ("ctrl+0", 0), ("ctrl+plus", 1)]:
            run("xdotool", "key", key)
            expect(level)
            print("PASS", key, level, flush=True)
        run("xdotool", "windowsize", window, "920", "620")
        time.sleep(.8)
        expect(1)
        other = subprocess.Popen(["xfce4-terminal", "--disable-server", "-x", str(workspace)], env=env)
        time.sleep(2)
        expect(1)
        run("tmux", "-S", str(socket), "kill-server")
        child.wait(timeout=5)
        other.wait(timeout=5)
        for lock in saved.parent.glob("zoom-*.lock"):
            lock.unlink()
        child, window = launch()
        wait(lambda: "--zoom=1" in Path(f"/proc/{child.pid}/cmdline").read_bytes().decode())
        run("xdotool", "key", "ctrl+minus")
        expect(0)
        print("PASS resize, second client, restored +1 and reset to normal")
        run("tmux", "-S", str(socket), "kill-server")
        child.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="qvm-zoom-", dir="/tmp") as tmp:
        verify(Path(tmp))
