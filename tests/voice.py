#!/usr/bin/python3 -I
"""Run the packaged UI against local test data and a disposable endpoint."""

import argparse
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

mac = sys.platform == "darwin"
if mac:
    python = next((path for path in ("/opt/homebrew/bin/python3", "/usr/local/bin/python3")
                   if os.access(path, os.X_OK)), None)
    if python is None:
        raise SystemExit("Homebrew Python 3 is required for the installed recorder.")
    if not os.path.samefile(sys.executable, python):
        os.execv(python, [python, "-I", "-B", *sys.argv])

parser = argparse.ArgumentParser(description=__doc__)
extra = parser.add_mutually_exclusive_group()
extra.add_argument("--continuous", action="store_true", help="Also record 31 minutes of synthetic speech in real time")
extra.add_argument("--accelerated", action="store_true", help="Also feed 31 minutes of synthetic audio as fast as possible")
args = parser.parse_args()
ROOT = Path(__file__).resolve().parents[1]
installed = Path.home() / ".local/opt/codex-dictation/direct"
fence = "```"
guide = (ROOT / "docs/codex-direct-voice-setup.md").read_text()
for name in ("tmux.conf", "voice.py", "ssh_audio.py", "tests/check.py", "tests/meter_test.py",
             "tests/trial.py", "tests/ui_test.py"):
    kind = "tmux" if name == "tmux.conf" else "python"
    marker = f"### {name}\n\n" + fence + kind + "\n"
    code = (ROOT / "assets/voice" / name).read_text()
    if guide.count(marker) != 1 or marker + code + fence + "\n" not in guide:
        raise SystemExit("Update the standalone voice guide to match " + name)
print("All seven standalone voice guide files match the packaged files.", flush=True)

with tempfile.TemporaryDirectory(prefix="qubes-voice-") as temp:
    direct = Path(temp) / "direct"
    shutil.copytree(ROOT / "assets/voice", direct)
    (direct / "lib").symlink_to(installed / "lib", target_is_directory=True)
    files = ["voice.py", "tmux.conf", "ssh_audio.py"]
    if mac:
        files.append("macos_audio")
    for name in files:
        shutil.copy2(installed / name, direct / name)
    tests = direct / "tests"
    python = [sys.executable, "-I", "-B", "-u"]
    subprocess.run([*python, str(tests / "meter_test.py")], check=True)
    # Use the very same CLI that passed the shared-server schema check.
    checked = runpy.run_path(str(tests / "check.py"))
    env = dict(os.environ, PATH=str(checked["codex"].parent) + os.pathsep + os.environ["PATH"])
    ui = [*python, str(tests / "ui_test.py")]
    subprocess.run(ui, env=env, check=True)
    if args.continuous or args.accelerated:
        mode = "--continuous" if args.continuous else "--accelerated"
        subprocess.run([*ui, mode], env=env, check=True)
