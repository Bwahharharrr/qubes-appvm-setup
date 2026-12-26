#!/usr/bin/python3 -I
"""Run the packaged UI against local test data and a disposable endpoint."""

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
installed = Path.home() / ".local/opt/codex-dictation/direct"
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
