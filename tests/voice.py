#!/usr/bin/python3 -I
"""Run the packaged UI against local test data and a disposable endpoint."""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
extra = parser.add_mutually_exclusive_group()
extra.add_argument("--continuous", action="store_true", help="Also record 31 minutes of synthetic speech in real time")
extra.add_argument("--accelerated", action="store_true", help="Also feed 31 minutes of synthetic audio as fast as possible")
args = parser.parse_args()
ROOT = Path(__file__).resolve().parents[1]
installed = Path.home() / ".local/opt/codex-dictation/direct"
fence = "```"
guide = (ROOT / "docs/codex-direct-voice-setup.md").read_text()
for name in ("tmux.conf", "voice.py", "tests/check.py", "tests/meter_test.py",
             "tests/trial.py", "tests/ui_test.py"):
    kind = "tmux" if name == "tmux.conf" else "python"
    marker = f"### {name}\n\n" + fence + kind + "\n"
    code = (ROOT / "assets/voice" / name).read_text()
    if guide.count(marker) != 1 or marker + code + fence + "\n" not in guide:
        raise SystemExit("Update the standalone voice guide to match " + name)
print("All six standalone voice guide files match the packaged files.", flush=True)

with tempfile.TemporaryDirectory(prefix="qubes-voice-") as temp:
    direct = Path(temp) / "direct"
    shutil.copytree(ROOT / "assets/voice", direct)
    (direct / "lib").symlink_to(installed / "lib", target_is_directory=True)
    for name in ("voice.py", "tmux.conf"):
        shutil.copy2(installed / name, direct / name)
    for test in ("meter_test.py", "check.py", "ui_test.py"):
        subprocess.run(
            ["/usr/bin/python3", "-I", "-B", "-u", str(direct / "tests" / test)], check=True
        )
    if args.continuous or args.accelerated:
        mode = "--continuous" if args.continuous else "--accelerated"
        subprocess.run(
            ["/usr/bin/python3", "-I", "-B", "-u", str(direct / "tests/ui_test.py"), mode],
            check=True,
        )
