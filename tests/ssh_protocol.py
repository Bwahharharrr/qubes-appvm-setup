#!/usr/bin/env -S python3 -I -B
"""Hardware-free protocol, consent, failure and platform checks for F8."""

import contextlib
import select
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets/voice"))
import ssh_audio as protocol
import ssh_client as client

PY = [sys.executable, "-I", "-B", "-c"]
PCM = b"XY" * 16000
TUPLE = "192.0.2.1 12000 192.0.2.2 22"
TTY = "/dev/pts/7"


class Routes(unittest.TestCase):
    def resolve(self, env):
        with patch.object(protocol, "_environment", return_value=env):
            return protocol.route("123", TTY)

    def test_local_and_remote(self):
        self.assertIsNone(self.resolve(b"HOME=/tmp\0SSH_AUTH_SOCK=/tmp/agent\0"))
        env = b"SSH_TTY=/dev/pts/7\0SSH_CONNECTION=" + TUPLE.encode() + b"\0"
        self.assertEqual(self.resolve(env + b"SSH_CLIENT=192.0.2.1 12000 22\0"), protocol.endpoint(TUPLE))
        self.assertNotEqual(self.resolve(env), self.resolve(env.replace(b"12000", b"12001")))
        self.assertLess(len(str(protocol.endpoint("::1 1122 2001:db8::12 22"))), 104)
        for invalid in (
            b"",
            b"HOME=/tmp",
            b"SSH_CLIENT=something\0",
            env + env,
            env.replace(b"12000", b"0"),
            env.replace(b"pts/7", b"pts/8"),
            env.replace(b"192.0.2.1", b"../host"),
            env + b"SSH_CLIENT=192.0.2.1 25 22\0",
        ):
            with self.assertRaises(protocol.Unavailable):
                self.resolve(invalid)
        with patch.object(protocol, "_environment", side_effect=PermissionError):
            with self.assertRaises(protocol.Unavailable):
                protocol.route("123", TTY)

    def test_mac_kernel_arguments_are_not_environment(self):
        data = (3).to_bytes(
            4, "little"
        ) + b"/opt/homebrew/bin/tmux\0\0tmux\0attach\0SSH_CONNECTION=bogus\0HOME=/tmp\0"
        self.assertIsNone(self.resolve(protocol._mac_env_bytes(data)))
        remote = data + b"SSH_TTY=/dev/pts/7\0SSH_CONNECTION=" + TUPLE.encode() + b"\0"
        self.assertEqual(self.resolve(protocol._mac_env_bytes(remote)), protocol.endpoint(TUPLE))
        for wrong in (b"", data[:22], data.replace(b"/tmux", b"/other")):
            with self.assertRaises(ValueError):
                protocol._mac_env_bytes(wrong)

    def test_setup_accepts_only_a_private_socket_path(self):
        path = str(protocol.endpoint(TUPLE))
        response = f"F8/1 {path}\n".encode()
        for wire in (response, response[:-1], response + b"junk", b"F8/1 /tmp/other\n", b"x" * 130):
            server, peer = socket.socketpair()
            with server, peer:
                server.sendall(wire)
                server.shutdown(socket.SHUT_WR)
                if wire == response:
                    self.assertEqual(client.remote_path(peer, Path.cwd()), path)
                else:
                    with self.assertRaises(SystemExit):
                        client.remote_path(peer, Path.cwd())
        server, peer = socket.socketpair()
        with server, peer, patch.object(client.time, "monotonic", side_effect=(0, 16)):
            with self.assertRaises(SystemExit):
                client.remote_path(peer, Path.cwd())

    def test_device_commands_use_defaults(self):
        with (
            patch.object(sys, "platform", "linux"),
            patch.object(client.shutil, "which", side_effect=["parec", "pacat"]),
        ):
            capture, replay = client.devices()
            self.assertEqual((capture[0], replay[0]), ("parec", "pacat"))
            for command in (capture, replay):
                self.assertNotIn("device", str(command))
                self.assertIn("--rate=16000", command)
                self.assertIn("--format=s16le", command)
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "platform", "darwin"):
            helper = Path(tmp) / "macos_audio"
            helper.touch(mode=0o700)
            with patch.object(client, "MAC_HELPER", helper):
                self.assertEqual(client.devices(), ([str(helper), "record"], [str(helper), "play"]))
                helper.chmod(0o755)
                with self.assertRaises(SystemExit):
                    client.devices()

    def test_reject_insecure_or_stale_socket(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
            path = Path(tmp) / "audio"
            listener.bind(str(path))
            listener.listen(1)
            path.chmod(0o666)
            with self.assertRaises(protocol.Unavailable):
                protocol.Link(path)
            path.chmod(0o600)
            alias = Path(tmp) / "alias"
            alias.symlink_to(path)
            with self.assertRaises(protocol.Unavailable):
                protocol.Link(alias)
            with patch.object(protocol, "endpoint", return_value=path):
                with self.assertRaises(FileExistsError):
                    protocol.session()
            self.assertTrue(path.is_socket())
            self.assertFalse(select.select([listener], [], [], 0.01)[0])


class Consent(unittest.TestCase):
    def test_fragmentation_paste_and_expiry(self):
        keys = client.Keys()
        for byte in client.PASTE + client.F8 + client.END_PASTE:
            keys.observe(bytes([byte]))
        self.assertFalse(keys.take(protocol.HELLO))
        for data in (b"x" + client.F8, client.F8 + b"x", client.PASTE + client.F8 + client.END_PASTE):
            keys.observe(data)
            self.assertFalse(keys.take(protocol.HELLO))
        for byte in client.F8:
            keys.observe(bytes([byte]))
        self.assertTrue(keys.take(protocol.HELLO))
        self.assertFalse(keys.take(protocol.HELLO))
        with patch.object(client.time, "monotonic", side_effect=(0, protocol.STALE)):
            keys.observe(client.F8)
            self.assertFalse(keys.take(protocol.HELLO))
        keys.change(b"C")
        keys.observe(b"D")
        self.assertFalse(keys.take(b"d"))
        keys.observe(b"\r")
        keys.change(b"R")
        self.assertFalse(keys.take(b"t"))
        keys.observe(client.PASTE)
        keys.observe(b"a")
        keys.observe(client.END_PASTE)
        self.assertFalse(keys.take(b"a"))
        keys.observe(b"d")
        self.assertFalse(keys.take(b"a"))
        self.assertFalse(keys.take(b"d"))


@contextlib.contextmanager
def device(mic=None, *, limit=protocol.LIMIT, arm=True, play=None):
    """Use actual pipes and AF_UNIX with a synthetic recording process only."""
    commands = (
        [*PY, mic or "import os,time;os.write(1,b'XY'*16000);time.sleep(20)"],
        [*PY, play or "import sys;sys.stdin.buffer.read()"],
    )
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = Path(tmp) / "s"
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(1)
        closed = threading.Event()
        keys = client.Keys()
        errors = []

        def serve():
            try:
                with listener.accept()[0] as conn:
                    client.audio(conn, keys, commands, closed, limit=limit)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        try:
            if arm:
                keys.observe(client.F8)
            link = protocol.Link(path)
            try:
                yield keys, link
            finally:
                link.close()
        finally:
            closed.set()
            worker.join(timeout=3)
            if errors:
                raise errors[0]
            if worker.is_alive():
                raise AssertionError("Device did not stop")


def capture(link, count=protocol.BPS):
    state = link.command(b"r", b"WCR")[0]
    until = time.monotonic() + 3
    while len(link) < count and state != b"R":
        if time.monotonic() > until:
            raise AssertionError("No synthetic audio")
        time.sleep(0.01)
        state = link.command(b".", b"WCR")[0]
    return state


class Transfers(unittest.TestCase):
    def test_no_arm_no_start(self):
        with patch.object(client.subprocess, "Popen") as spawn:
            with self.assertRaises(protocol.Unavailable), device(arm=False):
                self.fail("Unsolicited remote activation")
            spawn.assert_not_called()

    def test_confirm_once_after_review(self):
        for key, mode in ((b"D", "d"), (b"a", "a"), (b"\r", "enter")):
            with device() as (keys, link):
                self.assertEqual(capture(link), b"C")
                keys.observe(client.F8)
                link.command(b"s", b"R")
                self.assertFalse(select.select([link.sock], [], [], 0.03)[0])
                keys.observe(key)
                self.assertEqual(link.receive(mode, lambda _: None), PCM)
                with self.assertRaises(protocol.Unavailable):
                    link.receive(mode, None)

    def test_wrong_or_unguarded_action_cannot_start_replay_or_transfer(self):
        for key, op in ((b"\r", b"a"), (b"", b"p"), (b"", b"a"), (b"D", b"t")):
            with device() as (keys, link):
                capture(link)
                keys.observe(b"\r")
                link.command(b"s", b"R")
                keys.observe(key)
                with self.assertRaises(protocol.Unavailable):
                    link.command(op, b"PS")
                self.assertEqual(link.sock.recv(1), b"")

    def test_one_hour_cap_and_failed_replay(self):
        self.assertEqual(protocol.LIMIT, 3600 * 32000)
        with device(limit=10000, play="raise SystemExit(5)") as (keys, link):
            self.assertEqual(capture(link), b"R")
            keys.observe(b" ")
            state = link.command(b"p", b"PB")[0]
            deadline = time.monotonic() + 3
            while state == b"P":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
                state = link.command(b".", b"PB")[0]
            self.assertEqual(state, b"B")
            keys.observe(b"a")
            self.assertEqual(link.receive("a", None), PCM[:10000])

    def test_too_short_silent_denied_or_dropped(self):
        for value, count in (("b'X'*200", 200), ("bytes(10000)", 10000)):
            with device(f"import os,time;os.write(1,{value});time.sleep(20)") as (keys, link):
                capture(link, count)
                keys.observe(b"\r")
                with self.assertRaisesRegex(protocol.Unavailable, "No client microphone"):
                    link.command(b"s", b"R")
        for status, reason in ((3, "Allow microphone"), (4, "timed out"), (5, "unavailable")):
            with device(f"raise SystemExit({status})") as (_, link):
                with self.assertRaisesRegex(protocol.Unavailable, reason):
                    capture(link)

    def test_malformed_headers_and_short_or_extra_body(self):
        for state, size, db, flag in (
            (b"C", 0, 0, 0),
            (b"S", 8000, 1, 0),
            (b"S", 8000, 0, 2),
            (b"S", 8001, 0, 0),
            (b"S", protocol.LIMIT + 2, 0, 0),
            (b"S", 9000, 0, 0),
        ):
            with self.assertRaises(protocol.Unavailable):
                self.receive(protocol.STATUS.pack(state, size, db, flag))
        header = protocol.STATUS.pack(b"S", 8000, -30, 0)
        for broken in (header[:1], header + b"A" * 7999, header + b"A" * 8001, header + bytes(8000)):
            with self.assertRaises(protocol.Unavailable):
                self.receive(broken)

    @staticmethod
    def receive(wire):
        client_end, peer = socket.socketpair()
        with client_end, peer:
            link = protocol.Link.__new__(protocol.Link)
            link.sock, link.size, link.frozen = client_end, 8000, True
            peer.sendall(wire)
            peer.shutdown(socket.SHUT_WR)
            link.receive("d", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
