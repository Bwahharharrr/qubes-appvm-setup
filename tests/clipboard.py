#!/usr/bin/python3 -I
"""Exercise the clipboard inside a private nested X display and isolated tmux."""

import os
import runpy
import secrets
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = "Selection check — 12345"
READ = """import gi,sys
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
assert Gtk.init_check([])[0]
for a in (Gdk.SELECTION_CLIPBOARD,Gdk.SELECTION_PRIMARY):
    if Gtk.Clipboard.get(a).wait_for_text()!=sys.argv[1]:
        sys.exit(1)
"""


@contextmanager
def nested_display(h):
    # Keep synthetic data away from both selections on the real display.
    auth = h / "xauth"
    auth.touch(mode=0o600)
    number = next(
        n
        for n in range(180, 245)
        if not Path(f"/tmp/.X11-unix/X{n}").exists()
        and not Path(f"/tmp/.X{n}-lock").exists()
        and os.getenv("DISPLAY", "").split(".")[0] != f":{n}"
    )
    display = f":{number}"
    subprocess.run(
        ["xauth", "-f", str(auth), "source", "-"],
        input="add " + display + " MIT-MAGIC-COOKIE-1 " + secrets.token_hex(16) + "\n",
        text=True,
        check=True,
    )
    server = (
        ["Xvfb", display, "-screen", "0", "480x240x24"]
        if shutil.which("Xvfb")
        else [
            "Xephyr",
            display,
            "-no-host-grab",
            "-screen",
            "320x160",
            "-title",
            "Local clipboard test",
        ]
    )
    proc = subprocess.Popen(
        server + ["-nolisten", "tcp", "-auth", str(auth), "-noreset"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    env = dict(
        HOME=str(h),
        DISPLAY=display,
        XAUTHORITY=str(auth),
        PATH="/usr/bin:/bin",
        TERM="xterm-256color",
        LANG="C.UTF-8",
        GDK_BACKEND="x11",
        TMUX_TMPDIR=str(h),
        NO_AT_BRIDGE="1",
    )
    sock = h / "test.sock"
    try:
        for _ in range(80):
            assert proc.poll() is None, "Nested X server failed"
            if subprocess.run(["xdpyinfo"], env=env, capture_output=True).returncode == 0:
                break
            time.sleep(0.06)
        else:
            raise RuntimeError("No isolated display")
        yield env, sock
    finally:
        if sock.exists():
            subprocess.run(["tmux", "-S", str(sock), "kill-server"], env=env, capture_output=True)
        proc.terminate()
        proc.wait(timeout=8)


def verify(h):
    with nested_display(h) as (env, sock):
        helper = h / ".local/libexec/tmux-x11-copy"
        helper.parent.mkdir(parents=True)
        shutil.copy2(ROOT / "assets/tmux-x11-copy", helper)
        conf = h / "test.conf"
        conf.write_text(
            (ROOT / "assets/tmux.conf.in")
            .read_text()
            .split("# F8")[0]
            .replace("__PAGE_KEYS__", runpy.run_path(str(ROOT / "setup"))["page_bindings"](""))
            .replace("__HOME__", str(h))
            .replace("__TMUX__", shutil.which("tmux"))
        )

        def mux(*args, data=None):
            subprocess.run(
                [shutil.which("tmux"), "-S", str(sock), "-f", str(conf), *args],
                input=data,
                text=True,
                check=True,
                env=env,
                cwd=h,
                timeout=8,
            )

        def match():
            return (
                subprocess.run(
                    ["/usr/bin/python3", "-I", "-B", "-c", READ, SAMPLE],
                    env=env,
                    timeout=6,
                    capture_output=True,
                ).returncode
                == 0
            )

        mux("new-session", "-d", "-s", "test", "sleep 60")
        mux("load-buffer", "-w", "-", data=SAMPLE)
        for _ in range(14):
            if match():
                break
            time.sleep(0.12)
        else:
            raise AssertionError("Expected sample missing")
        mux("load-buffer", "-b", "internal", "-", data="private fixture")
        mux("load-buffer", "-", data="internal fixture")
        time.sleep(0.3)
        assert match(), "A non-clipboard write changed an X selection"
        print(
            "PASS both X selections received explicit text. Ordinary and named buffers stayed private."
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="qubes-x-", dir="/tmp") as d:
        verify(Path(d))
