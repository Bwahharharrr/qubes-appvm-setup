"""Install the connecting end only. No desktop, shell, SSH or tmux reconfiguration."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main(s, args):
    sys.path.insert(0, str(s.ASSETS / "voice"))
    import ssh_client

    client = s.SSH_CLIENT
    mac = sys.platform == "darwin"
    paths = [client]
    if mac:
        import macos_setup

        paths.append(ssh_client.MAC_HELPER)

    def safe(path):
        if not path.is_relative_to(s.HOME) or ".." in path.parts:
            raise SystemExit("Unsafe client path.")
        for current in (path, *path.parents):
            if current == s.HOME:
                break
            if current.is_symlink() or current.exists() and current.stat().st_uid != os.getuid():
                raise SystemExit("Check the owner or linked path before installing: " + str(current))

    for path in [*paths, s.BACKUPS / "latest"]:
        safe(path)
        if path.exists() and not path.is_file():
            raise SystemExit("Expected a file at " + str(path))

    saved = s.pointer()
    meta = {}
    if saved:
        safe(saved / "manifest.json")
        record = json.loads((saved / "manifest.json").read_text())
        meta = record.get("macos", record.get("ssh_client", {}))
    if args.action == "rollback":
        if not saved or "ssh_client" not in record:
            raise SystemExit("The last installation was not a standalone SSH client.")
        for name, item in record["items"].items():
            if s.HOME / name not in paths or ("saved" in item and not item["saved"].isdecimal()):
                raise SystemExit("Unexpected client backup target.")
            if "saved" in item:
                safe(saved / item["saved"])
        s.undo(saved)
        return

    if sys.version_info < (3, 10):
        raise SystemExit("F8 needs Python 3.10 or later.")
    if not os.access(ssh_client.SSH, os.X_OK) or not s.ok(ssh_client.SSH, "-V"):
        raise SystemExit("Install the OpenSSH client.")
    files = {client: s.launcher()}
    if mac:
        audio = ssh_client.MAC_HELPER
        source = s.ASSETS / "voice/macos_audio.swift"
        fingerprint = s.digest(macos_setup.INFO + source.read_bytes())
        if (
            audio.is_file()
            and meta.get("audio") == fingerprint
            and s.signature(audio) == s.last_installed(audio)
        ):
            files[audio] = audio.read_bytes()
        else:
            if not os.access(macos_setup.XCRUN, os.X_OK) or not s.ok(macos_setup.XCRUN, "--find", "swiftc"):
                raise SystemExit("Install Apple's Command Line Tools for the local audio helper.")
            files[audio] = None
        meta = {"audio": fingerprint}
    else:
        ssh_client.devices()  # Presence only. Never start a microphone during installation.
    print("[ok] SSH client prerequisites. No microphone opened.")
    if args.action == "doctor":
        return

    changes = {}
    for path, data in files.items():
        if path.exists():
            if path.read_bytes() == data and path.stat().st_mode & 0o777 == 0o700:
                continue
            if s.signature(path) != s.last_installed(path) and not args.replace:
                raise SystemExit("Review before replacement: " + str(path))
        changes[path] = (data, 0o700)
        print("Would update", path)
    if args.dry_run:
        print("Preview only. No files written.")
        return
    if args.action == "check" and changes:
        raise SystemExit("Run ./setup install --client-only to update the SSH client.")
    if mac and files[audio] is None:
        before = {path: s.signature(path) for path in paths}
        with tempfile.TemporaryDirectory(prefix="f8-build-") as temp:
            changes[audio] = (macos_setup.build_audio(source, Path(temp)), 0o700)
        for path in paths:
            safe(path)
            if s.signature(path) != before[path]:
                raise SystemExit("Client files changed during build. Review and retry.")

    folder = s.backup(changes, ssh_client=meta) if changes else None
    try:
        for path, (data, mode) in changes.items():
            s.atomic(path, data, mode)
        subprocess.run([client, "--check"], check=True, timeout=15)
        if folder:
            s.atomic(s.BACKUPS / "latest", folder.name.encode(), 0o600)
            print("Backup:", folder)
    except BaseException:
        if folder:
            s.undo(folder, partial=True)
        raise
    print("Connect with", client, "user@host")
