"""Local TLS regression tests for the standalone opaque room relay, no app client."""
import asyncio
import base64
import contextlib
import os
from pathlib import Path
import secrets
import socket
import ssl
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
            self.assertEqual(path.read_bytes(), b"invalid")

    def test_alias_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.key"
            relay.load_code(path)
            try:
                os.link(path, Path(d) / "other.key")
            except OSError:
                self.skipTest("hard links unavailable")
            with self.assertRaises(ValueError):
                relay.load_code(path)

    def test_strict_keys_and_limits(self):
        code = secrets.token_urlsafe(32)
        for bad in (code + "=", 123, "/" * 43, "A" * 42 + "B"):
            with self.assertRaises(ValueError):
                relay.RelayService(bad)
        for bad in (False, 1.2, -1, 0, 257):
            with self.assertRaises(ValueError):
                relay.RelayService(code, bad)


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


if __name__ == "__main__":
    unittest.main()
