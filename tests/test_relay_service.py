"""Local TLS regression tests for the standalone opaque room relay, no app client."""
import asyncio
import base64
import contextlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import room_relay as relay


class Operators(unittest.TestCase):
    def test_random_file_round_trip_and_invalid_not_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.key"
            code = relay.load_code(path)
            self.assertEqual(len(code), 43)
            self.assertEqual(relay.load_code(path), code)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                relay.load_code(path)
            self.assertEqual(relay.probe_key(path), "invalid")
            self.assertEqual(path.read_bytes(), b"invalid")

    def test_alias_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.key"
            relay.load_code(path)
            try:
                os.link(path, Path(d) / "other.key")
            except OSError:
                self.skipTest("hard links unavailable")
            self.assertEqual(relay.probe_key(path), "invalid")
            with self.assertRaises(ValueError):
                relay.load_code(path)

    def test_unsafe_parents_and_damaged_records(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            key = root / "private.key"
            original = relay.load_code(key)
            for raw in (b"", b"\xff", b"A" * 4096, b" " + original.encode(),
                        b"A" * 42 + b"B", original.encode() + b"\x00"):
                key.write_bytes(raw)
                self.assertEqual(relay.probe_key(key), "invalid")
                with self.assertRaises(ValueError):
                    relay.load_code(key)
                self.assertEqual(key.read_bytes(), raw)
            key.write_bytes(original.encode() + b"\r\n")
            self.assertEqual(relay.probe_key(key), "valid")
            self.assertEqual(relay.probe_key(root / "missing" / "key"), "unavailable")
            self.assertEqual(relay.probe_key(key / "other"), "unavailable")
            with patch.object(os, "access", return_value=False):
                self.assertEqual(relay.probe_key(root / "new"), "unavailable")
            with patch.object(relay, "_linked", return_value=True):
                self.assertEqual(relay.probe_key(root / "new"), "unavailable")
                with self.assertRaises(OSError):
                    relay.load_code(root / "new")
            if os.name == "nt":
                self.assertEqual(relay.probe_key(str(key) + ":stream"), "unavailable")
            else:
                key.chmod(0o644)
                self.assertEqual(relay.probe_key(key), "invalid")
            self.assertEqual(list(root.iterdir()), [key])

    def test_strict_keys_and_limits(self):
        code = secrets.token_urlsafe(32)
        for bad in (code + "=", 123, "/" * 43, "A" * 42 + "B"):
            with self.assertRaises(ValueError):
                relay.RelayService(bad)
        for bad in (False, 1.2, -1, 0, 257):
            with self.assertRaises(ValueError):
                relay.RelayService(code, bad)


class Diagnostics(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.key = self.root / "private-probe.key"
        self.command = [sys.executable, "-B", "-X", "utf8", relay.__file__]

    def probe(self, *options, rc=0):
        command = [*self.command, "--key-file", str(self.key), *options]
        result = subprocess.run(command, cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, rc)
        self.assertFalse(result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertNotIn(self.key.name.encode(), result.stdout)
        return json.loads(result.stdout)

    def test_handshake_only_never_touches_config_or_listener(self):
        status = dict(status="ready", python313=True, tls13_psk=True)
        self.assertEqual(self.probe("--check", "--listen", "invalid.domain"), status)
        self.assertFalse(list(self.root.iterdir()))
        self.key.write_bytes(b"corrupt")
        self.assertEqual(self.probe("--check"), status)
        self.assertEqual(self.key.read_bytes(), b"corrupt")
        with patch.object(socket, "socket", side_effect=AssertionError("network")):
            self.assertTrue(relay.probe_tls())
        with patch.object(ssl, "HAS_PSK", False):
            self.assertFalse(relay.probe_tls())

    def test_bind_in_use_then_released_new_and_existing_codes(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            params = ("--preflight", "--port", str(port), "--max-rooms", "256")
            in_use = self.probe(*params, "--json", rc=1)
            self.assertIn(in_use["bind"], ("in_use", "denied"))
            self.assertEqual(in_use["status"], "unavailable")
        ready = dict(status="ready", python313=True, tls13_psk=True, key_file="new",
                     bind="ready", max_rooms=256)
        self.assertEqual(self.probe(*params), ready)
        self.assertFalse(list(self.root.iterdir()))
        code = relay.load_code(self.key)
        modified = self.key.stat().st_mtime_ns
        self.assertEqual(self.probe(*params, "--json"), {**ready, "key_file": "valid"})
        self.assertEqual(self.key.stat().st_mtime_ns, modified)
        self.assertEqual(self.key.read_bytes(), code.encode() + b"\n")
        with socket.socket() as released:
            released.bind(("127.0.0.1", port))

    def test_invalid_input_has_only_safe_fields(self):
        for args in (("--check", "--preflight"), ("--json",), ("--check", "--secret-flag"),
                     ("--preflight", "--port", "private-text"), ("--preflight", "--max-rooms", "bad")):
            self.assertEqual(self.probe(*args, rc=2), {"status": "invalid_arguments"})
        self.assertFalse(list(self.root.iterdir()))
        damaged = b"private-text" * 8
        self.key.write_bytes(damaged)
        report = self.probe("--preflight", "--json", "--listen", "private.invalid", "--max-rooms", "257", rc=1)
        self.assertEqual(report, dict(status="unavailable", python313=True, tls13_psk=True,
                                      key_file="invalid", bind="invalid", max_rooms=None))
        self.assertEqual(self.key.read_bytes(), damaged)

    def test_missing_ssl_no_traceback(self):
        self.command[4:4] = ["-c", "import sys,runpy;sys.modules['ssl']=None;"
                             "sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')"]
        self.assertEqual(self.probe("--check", rc=1),
                         dict(status="unavailable", python313=True, tls13_psk=False))

    def test_literal_only_and_no_outbound_traffic(self):
        with patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")), \
                patch.object(socket, "socket", side_effect=AssertionError("socket")):
            for host, port in (("localhost", 80), ("fake.invalid", 8080), ("[::1]", 8080),
                               ("ff02::1", 80), ("fe80::1%2", 80), ("127.0.0.1", 0), ("::", 65536)):
                self.assertEqual(relay.probe_bind(host, port), "invalid")
        with patch.object(socket, "socket", side_effect=PermissionError("private")):
            self.assertEqual(relay.probe_bind("::", 8080), "denied")
        with patch.object(socket, "socket", side_effect=OSError("private")):
            self.assertEqual(relay.probe_bind("::", 8080), "unavailable")


async def until(test):
    async with asyncio.timeout(3):
        while not test():
            await asyncio.sleep(.01)


async def expect_eof(reader):
    async with asyncio.timeout(2):
        try:
            data = await reader.read(1)
        except ConnectionError:
            return
        if data:
            raise AssertionError("unexpected application data")


class Channels(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.code = secrets.token_urlsafe(32)
        self.operator = base64.urlsafe_b64decode(self.code + "=")
        self.guest = secrets.token_bytes(32)
        self.key = secrets.token_bytes(16)
        self.service = relay.RelayService(self.code, 1)
        await self.service.start("127.0.0.1", 0)
        self.endpoint = ("127.0.0.1", self.service.port)
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        await self.service.stop()
        for writer in self.writers:
            with contextlib.suppress(OSError):
                await writer.wait_closed()
        self.assertFalse(self.service._workers)
        self.assertFalse(self.service._routes)
        self.assertFalse(self.service._tickets)
        self.assertEqual(self.service._pending, 0)

    async def connect(self, mode, route, psk, identity="yiqikan-relay-1", fragment=False):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False
        ctx.set_psk_client_callback(lambda hint: (identity, psk))
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setblocking(False)
        try:
            async with asyncio.timeout(3):
                await loop.sock_connect(sock, self.endpoint)
                header = mode + route
                if fragment:
                    await loop.sock_sendall(sock, header[:11])
                    await asyncio.sleep(.01)
                    header = header[11:]
                await loop.sock_sendall(sock, header)
                r, w = await asyncio.open_connection(sock=sock, ssl=ctx, server_hostname="relay")
        except BaseException:
            sock.close()
            raise
        self.writers.append(w)
        self.assertEqual(w.get_extra_info("ssl_object").version(), "TLSv1.3")
        return r, w

    async def host(self):
        r, w = await self.connect(b"YRH1", self.key, self.operator, fragment=True)
        w.write(self.guest)
        self.assertEqual(await asyncio.wait_for(r.readexactly(1), 2), b"+")
        return r, w

    async def join(self, owner):
        peer = await self.connect(b"YRG1", self.key, self.guest)
        message = await asyncio.wait_for(owner.readexactly(17), 2)
        self.assertEqual(message[:1], b"J")
        return peer, message[1:]

    async def pair(self, owner):
        peer, ticket = await self.join(owner)
        data = await self.connect(b"YRD1", ticket, self.operator)
        async with asyncio.timeout(2):
            for r, _ in (peer, data):
                self.assertEqual(await r.readexactly(1), b"+")
        return peer, data

    async def rejected(self, *args):
        try:
            r, _ = await self.connect(*args)
        except (ConnectionError, ssl.SSLError, asyncio.IncompleteReadError):
            return
        await expect_eof(r)

    async def test_parallel_isolation_ping_and_route_disconnect(self):
        owner, control = await self.host()
        control.write(b"P")
        self.assertEqual(await owner.readexactly(1), b"P")
        pairs = [await self.pair(owner) for _ in range(3)]
        for (peer, pw), (data, dw) in pairs:
            a, b = secrets.token_bytes(80000), secrets.token_bytes(78000)
            pw.write(a)
            dw.write(b)
            async with asyncio.timeout(3):
                self.assertEqual(await peer.readexactly(len(b)), b)
                self.assertEqual(await data.readexactly(len(a)), a)
        control.close()
        for pair in pairs:
            for r, _ in pair:
                await expect_eof(r)
        await until(lambda: not self.service._workers)

    async def test_wrong_key_identity_single_use_and_expiry(self):
        await self.rejected(b"YRH1", self.key, self.guest)
        await self.rejected(b"YRH1", self.key, self.operator, "other")
        owner, _ = await self.host()
        await self.rejected(b"YRG1", self.key, self.operator)
        await self.rejected(b"YRG1", secrets.token_bytes(16), self.guest)
        self.assertFalse(self.service._tickets)
        (peer, pw), ticket = await self.join(owner)
        await self.rejected(b"YRD1", ticket, self.guest)
        data, _ = await self.connect(b"YRD1", ticket, self.operator)
        async with asyncio.timeout(2):
            self.assertEqual(await peer.readexactly(1), b"+")
            self.assertEqual(await data.readexactly(1), b"+")
        await self.rejected(b"YRD1", ticket, self.operator)
        pw.close()
        await expect_eof(data)
        with patch.object(relay, "TICKET_TIMEOUT", .12):
            (reader, _), old = await self.join(owner)
            await expect_eof(reader)
        await self.rejected(b"YRD1", old, self.operator)

    async def test_duplicate_room_limits_and_bad_control(self):
        owner, control = await self.host()
        for key in (self.key, secrets.token_bytes(16)):
            r, w = await self.connect(b"YRH1", key, self.operator)
            w.write(self.guest)
            await expect_eof(r)
        with patch.object(relay, "MAX_GUESTS", 1):
            (pending, _), _ = await self.join(owner)
            await self.rejected(b"YRG1", self.key, self.guest)
            control.write(b"X")
            await expect_eof(pending)
            await expect_eof(owner)
        await until(lambda: not self.service._routes)

    async def test_disconnected_pending_guest_cannot_be_paired(self):
        owner, _ = await self.host()
        (_, peer), expired = await self.join(owner)
        peer.close()
        await until(lambda: not self.service._tickets)
        await self.rejected(b"YRD1", expired, self.operator)

    async def test_stop_with_working_pairs_and_pending_tickets(self):
        owner, _ = await self.host()
        pairs = [await self.pair(owner) for _ in range(2)]
        pending, _ = await self.join(owner)
        await self.service.stop()
        for pair in pairs:
            for reader, _ in pair:
                await expect_eof(reader)
        await expect_eof(pending[0])
        self.assertFalse(any(t.get_coro().__name__ == "_copy" for t in asyncio.all_tasks()))

    async def test_operator_cannot_reuse_key_for_guests(self):
        r, w = await self.connect(b"YRH1", self.key, self.operator)
        w.write(self.operator)
        await expect_eof(r)
        self.assertFalse(self.service._routes)

    async def test_stalled_preamble_handshake_heartbeat_and_idle_pair(self):
        with patch.object(relay, "HANDSHAKE_TIMEOUT", .15):
            for packet in (b"Y", b"YRH1" + self.key, b"FAKE" + self.key):
                r, w = await asyncio.open_connection(*self.endpoint)
                self.writers.append(w)
                w.write(packet)
                await expect_eof(r)
        with patch.object(relay, "CONTROL_TIMEOUT", .2):
            r, _ = await self.host()
            await expect_eof(r)
        with patch.object(relay, "IDLE_TIMEOUT", .1):
            r, _ = await self.host()
            for reader, _ in await self.pair(r):
                await expect_eof(reader)

    async def test_rate_limit_and_stop_while_negotiating(self):
        owner, control = await self.host()
        control.write(b"P" * 6)
        self.assertEqual(await owner.readexactly(4), b"P" * 4)
        await expect_eof(owner)
        reader, w = await asyncio.open_connection(*self.endpoint)
        self.writers.append(w)
        w.write(b"YRH1")
        await until(lambda: self.service._pending == 1)
        with patch.object(relay, "MAX_PENDING", 1):
            r, w = await asyncio.open_connection(*self.endpoint)
            self.writers.append(w)
            await expect_eof(r)
        await self.service.stop()
        await expect_eof(reader)

    async def test_two_shutdown_requests_then_restart(self):
        owner, _ = await self.host()
        pending, _ = await self.join(owner)
        await asyncio.gather(self.service.stop(), self.service.stop())
        await expect_eof(pending[0])
        self.assertFalse(self.service._workers or self.service._routes or self.service._tickets)
        await self.service.start("127.0.0.1", 0)
        self.endpoint = ("127.0.0.1", self.service.port)
        await self.host()

    async def test_cancel_before_first_worker_step_releases_slot(self):
        create = asyncio.create_task

        def cancel_new_worker(coro):
            task = create(coro)
            if coro.__name__ == "_client":
                task.cancel()
            return task

        with patch.object(asyncio, "create_task", cancel_new_worker):
            reader, w = await asyncio.open_connection(*self.endpoint)
            self.writers.append(w)
            await expect_eof(reader)
        self.assertEqual(self.service._pending, 0)
        self.assertFalse(self.service._workers)
        await self.host()


if __name__ == "__main__":
    unittest.main()
