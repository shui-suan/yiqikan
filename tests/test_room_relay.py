"""Encrypted room relay integration using strictly loopback, no network services."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "yiqikan"))
sys.path.insert(0, str(ROOT / "tools"))
import room_relay as node
from yqk import room_relay as relay, room_transport as tr
from yqk.common import BridgeError


class Invitation(unittest.TestCase):
    def test_separate_keys_and_random_routes(self):
        operator, inner = tr.new_key(), tr.new_key()
        a, b = (relay.Link.create("localhost:19090", operator) for _ in range(2))
        invitation = a.invitation(inner, "周末 一起看")
        guest, key, room = relay.Link.read(invitation)
        self.assertEqual((key, room), (inner, "周末 一起看"))
        self.assertNotIn(operator, invitation)
        self.assertEqual(guest.invitation(inner, room), invitation)
        self.assertNotEqual(a._route, b._route)
        self.assertNotEqual(a._guest_key, b._guest_key)
        self.assertEqual(guest._guest_key, a._guest_key)
        self.assertFalse(guest.host)
        with self.assertRaises(BridgeError):
            tr.read_invite(invitation)  # no plaintext/legacy interpretation

    def test_invalid_input_does_not_disclose_tokens(self):
        code = tr.new_key()
        text = relay.Link.create("localhost:19090", code).invitation(tr.new_key(), "夜场")
        tag, addr, route, guest, inner, name = text.split()
        for bad in (text + " payload", text[:60], text.replace(inner, guest), text.replace(inner, "bad"),
                    text.replace(guest, "bad"), text.replace(route, "z" * 32), text.replace(tag, "YQK4"),
                    text.replace(addr, "https://user:pw@localhost:80"), text.replace(addr, "169.254.12.34:80"),
                    text.replace(name, tr._pack(b"x\ny")), text.replace(name, "!!!")):
            with self.assertRaises(BridgeError) as e:
                relay.Link.read(bad)
            self.assertEqual(e.exception.code, "BAD_INVITATION")
            self.assertNotIn(inner, str(e.exception))

    def test_broken_encoding_and_boundary_lengths(self):
        invitation = relay.Link.create("localhost:19090", tr.new_key()).invitation(tr.new_key(), "幕" * 64)
        fields = invitation.split()
        self.assertEqual(relay.Link.read(invitation)[2], "幕" * 64)
        for ix, value in ((1, "localhost:65536"), (2, "0" * 31), (2, "0" * 33),
                          (3, fields[3] + "="), (4, "_" * 43), (5, "A"), (5, "a" * 345),
                          (5, tr._pack(b"\xff")), (5, tr._pack(("幕" * 65).encode()))):
            with self.subTest(field=ix):
                bad = fields.copy()
                bad[ix] = value
                with self.assertRaises(BridgeError) as result:
                    relay.Link.read(" ".join(bad))
                self.assertEqual(result.exception.code, "BAD_INVITATION")


class RealTLS(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.code, self.key = tr.new_key(), tr.new_key()
        self.node = node.RelayService(self.code)
        await self.node.start("127.0.0.1", 0)
        self.addr = "127.0.0.1:%d" % self.node.port
        self.addAsyncCleanup(self.node.stop)
        self.accepted = 0
        self.live = set()

        async def echo(reader, writer):
            self.live.add(writer)
            self.accepted += 1
            try:
                while data := await reader.read(8192):
                    writer.write(data)
                    await writer.drain()
            except OSError:
                pass
            finally:
                writer.close()
                self.live.remove(writer)

        self.server = await asyncio.start_server(echo, "127.0.0.1", 0, ssl=tr.context(self.key, server=True))
        self.host = relay.Link.create(self.addr, self.code)
        self.status = asyncio.Queue()
        self.host.publish(self.server.sockets[0].getsockname()[1], self.status.put_nowait)
        self.addAsyncCleanup(self.host.close)
        self.assertEqual(await asyncio.wait_for(self.status.get(), 3), "relayed")
        self.guest, _, _ = relay.Link.read(self.host.invitation(self.key, "观影"))
        self.addAsyncCleanup(self.guest.close)

    async def asyncTearDown(self):
        await self.guest.close()
        await self.host.close()
        self.server.close()
        for w in list(self.live):
            w.close()
        await self.server.wait_closed()
        await self.node.stop()
        self.assertFalse(self.node._routes or self.node._tickets or self.node._workers)
        self.assertFalse(self.host._tasks or self.guest._tasks)

    async def test_only_encrypted_bytes_at_node(self):
        captured = bytearray()
        send = node._send

        async def inspect(writer, data):
            captured.extend(data)
            await send(writer, data)

        msg = b"this is the private payload for the test cinema" * 1024
        with patch.object(node, "_send", inspect):
            r, w = await self.guest.connect(tr.context(self.key))
            try:
                channel = w.get_extra_info("ssl_object")
                self.assertEqual(channel.version(), "TLSv1.3")
                self.assertTrue(channel.session_reused)
                w.write(msg)
                await w.drain()
                self.assertEqual(await asyncio.wait_for(r.readexactly(len(msg)), 4), msg)
                self.assertGreater(len(captured), len(msg) * 2)
                for plain in (msg[:30], tr.key_bytes(self.key), tr.key_bytes(self.code)):
                    self.assertNotIn(plain, captured)
            finally:
                w.close()

    async def test_node_authorization_is_not_room_authorization(self):
        # A correct route key alone cannot authenticate to the host's room.
        with self.assertRaises(ConnectionError):
            await self.guest.connect(tr.context(tr.new_key()))
        self.assertEqual(self.accepted, 0)
        self.assertFalse(self.live)
        # A failed inner handshake must release the pump before the next attempt.
        _, w = await self.guest.connect(tr.context(self.key))
        w.close()

    async def test_simultaneous_guest_connects_reserve_one_stream(self):
        results = await asyncio.gather(*(self.guest.connect(tr.context(self.key))
                                         for _ in range(2)), return_exceptions=True)
        for stream in results:
            if isinstance(stream, tuple):
                stream[1].close()
        self.assertEqual(sum(isinstance(x, tuple) for x in results), 1)
        self.assertEqual(sum(isinstance(x, ConnectionError) for x in results), 1)

    async def test_leave_while_waiting_for_host_ack(self):
        # The TLS channel to the relay is up, but the host hasn't joined the ticket.
        started = asyncio.Event()

        async def stalled_forward(*args):
            started.set()
            await asyncio.Future()

        with patch.object(self.host, "_forward", stalled_forward):
            pending = asyncio.create_task(self.guest.connect(tr.context(self.key)))
            try:
                await asyncio.wait_for(started.wait(), 3)
                await asyncio.gather(self.guest.close(), self.guest.close())
                _, waiting = await asyncio.wait({pending}, timeout=.5)
                self.assertFalse(waiting)
                self.assertFalse(self.guest._tasks)
                async with asyncio.timeout(2):
                    while self.node._tickets:
                        await asyncio.sleep(.01)
            finally:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

    async def test_cancel_on_authenticated_stream_handoff(self):
        # A caller cancelled as the TLS handshake completes cannot own the writer.
        connect = self.guest._connect

        async def finish(tls):
            stream = await connect(tls)
            asyncio.get_running_loop().call_soon(pending.cancel)
            return stream

        with patch.object(self.guest, "_connect", finish):
            pending = asyncio.create_task(self.guest.connect(tr.context(self.key)))
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(pending, 3)
        async with asyncio.timeout(2):
            while self.guest._tasks or self.live:
                await asyncio.sleep(.01)

    async def test_truncated_control_frame_reconnects_without_stale_forward(self):
        route = self.node._routes[self.host._route]
        route.writer.write(b"Jshort")  # A ticket must contain exactly 16 bytes.
        route.writer.close()
        async with asyncio.timeout(5):
            for status in ("failed", "connecting", "relayed"):
                self.assertEqual(await self.status.get(), status)
            self.assertEqual(self.accepted, 0)
            self.assertIsNot(self.node._routes[self.host._route], route)
            reader, writer = await self.guest.connect(tr.context(self.key))
            try:
                writer.write(b"resumed")
                await writer.drain()
                self.assertEqual(await reader.readexactly(7), b"resumed")
            finally:
                writer.close()

    async def test_invalid_guest_never_dials_the_host(self):
        bad = relay.Link(self.addr, self.host._route, tr.key_bytes(tr.new_key()))
        with self.assertRaises(ConnectionError):
            await bad.connect(tr.context(self.key))
        self.assertEqual(self.accepted, 0)
        self.assertFalse(self.node._tickets)
        await bad.close()

    async def test_host_exit_revokes_invitation(self):
        await self.host.close()
        async with asyncio.timeout(2):
            while self.node._routes:
                await asyncio.sleep(.01)
        with self.assertRaises(ConnectionError):
            await self.guest.connect(tr.context(self.key))
        self.assertFalse(self.live)

    async def test_cancellation_during_authentication(self):
        await self.guest.close()
        with self.assertRaises(ConnectionError):
            await self.guest.connect(tr.context(self.key))
        other = relay.Link.create(self.addr, self.code)
        other.publish(self.server.sockets[0].getsockname()[1], lambda _: None)
        await asyncio.sleep(0)
        await other.close()
        self.assertFalse(other._tasks)


if __name__ == "__main__":
    unittest.main()
