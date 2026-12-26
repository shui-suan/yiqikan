"""Exercise reconnect, cancellation and clock changes against loopback endpoints."""
import asyncio
from contextlib import suppress
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import PROTO_VERSION, encode, decode, now
from yqk.netclient import NetClient


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.status = []
        self.received = []
        self.handlers = set()
        self.errors = []

    async def connect(self, handle):
        async def serve(reader, writer):
            self.handlers.add(asyncio.current_task())
            try:
                await handle(reader, writer)
            except (ConnectionError, OSError):
                pass
            except Exception as exc:
                self.errors.append(exc)
            finally:
                writer.close()
                with suppress(ConnectionError, OSError):
                    await writer.wait_closed()
                self.handlers.discard(asyncio.current_task())

        self.server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        def on_message(data):
            self.received.append((data["t"], self.net.offset, self.net.rtt))
        self.net = NetClient("127.0.0.1", port, "同看", "测试", "", "stable",
                             on_message, lambda kind, text: self.status.append((kind, now())))
        self.task = asyncio.create_task(self.net.run())

    async def asyncTearDown(self):
        if hasattr(self, "task"):
            self.net.stop()
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
            self.server.close()
            await self.server.wait_closed()
            for task in list(self.handlers):
                task.cancel()
            await asyncio.gather(*self.handlers, return_exceptions=True)
            if self.errors:
                raise self.errors[0]

    async def join(self, reader, writer):
        writer.write(encode({"t": "welcome", "v": PROTO_VERSION}))
        await writer.drain()
        data = await reader.readline()
        if not data:
            return False
        self.assertEqual(decode(data)["sid"], "stable")
        writer.write(encode({"t": "joined"}) + encode({"t": "room"}))
        await writer.drain()
        return True

    async def test_repeated_healthy_joins_reset_retry_and_clock(self):
        arrived = []
        ready = asyncio.Event()
        async def session(reader, writer):
            arrived.append(now())
            if await self.join(reader, writer):
                ping = decode(await reader.readline())
                writer.write(encode(dict(t="pong", c=ping["c"], s=now()+3600.0)))
                await writer.drain()
                await asyncio.sleep(.08)
                if len(arrived) == 3:
                    ready.set()
                    await reader.read()
        await self.connect(session)
        await asyncio.wait_for(ready.wait(), 6)
        pauses = [arrived[1]-arrived[0], arrived[2]-arrived[1]]
        print("two reconnects (s)", [round(n, 3) for n in pauses])
        self.assertTrue(all(.95 < pause < 1.8 for pause in pauses), pauses)
        rooms = [event[1:] for event in self.received if event[0] == "room"]
        self.assertEqual(rooms, [(None, None)] * 3)
        self.assertAlmostEqual(self.net.offset, 3600, delta=.3)
        self.net.stop()
        await asyncio.wait_for(self.task, 1)

    async def test_stop_before_welcome_does_not_send_late_hello(self):
        accepted, send_welcome = asyncio.Event(), asyncio.Event()
        seen = []
        async def session(reader, writer):
            accepted.set()
            await send_welcome.wait()
            writer.write(encode({"t": "welcome", "v": PROTO_VERSION}))
            await writer.drain()
            data = await reader.readline()
            if data:
                seen.append(decode(data)["t"])
        await self.connect(session)
        await asyncio.wait_for(accepted.wait(), 1)
        await asyncio.sleep(.05)
        self.net.stop()
        send_welcome.set()
        await asyncio.wait_for(self.task, .75)
        await asyncio.sleep(.04)
        self.assertEqual(seen, [])
        self.assertEqual(self.status, [])

    async def test_stop_during_retry_is_immediate(self):
        async def session(reader, writer):
            writer.close()
        await self.connect(session)
        for _ in range(100):
            if self.status:
                break
            await asyncio.sleep(.01)
        self.assertEqual(self.status[0][0], "disconnected")
        self.net.stop()
        await asyncio.wait_for(self.task, .4)

    async def test_failed_connects_keep_exponential_backoff(self):
        delays = []
        net = NetClient("127.0.0.1", 1, "", "", "", "", None, lambda *args: None)
        async def delay(seconds):
            delays.append(seconds)
            if len(delays) == 6:
                net.stop()
        with patch.object(net, "_session", new=AsyncMock(side_effect=ConnectionError())), \
             patch("yqk.netclient.asyncio.sleep", new=delay):
            await net.run()
        self.assertEqual(delays, [1, 2, 4, 8, 15, 15])

    async def test_pongs_cannot_keep_a_missing_room_snapshot_alive(self):
        attempts = []
        recovered = asyncio.Event()

        async def session(reader, writer):
            attempts.append(now())
            if len(attempts) == 1:
                writer.write(encode({"t": "welcome", "v": PROTO_VERSION, "live": True}))
                await writer.drain()
                await reader.readline()
                writer.write(encode({"t": "joined"}))
                # Keep the socket busy, without the required first snapshot.
                for _ in range(180):
                    writer.write(encode({"t": "pong", "c": now(), "s": now() + 900}))
                    await writer.drain()
                    await asyncio.sleep(.015)
            elif await self.join(reader, writer):
                recovered.set()
                await reader.read()

        with patch("yqk.netclient.SILENCE_TIMEOUT", .25):
            await self.connect(session)
            await asyncio.wait_for(recovered.wait(), 2.3)
            await asyncio.sleep(.03)
            self.assertEqual([s for s, _ in self.status], ["disconnected", "connected"])
            self.assertEqual(self.received, [("joined", None, None), ("room", None, None)])
            self.assertFalse(self.net.live_capable)
            self.assertEqual(len(attempts), 2)
            self.assertGreaterEqual(attempts[1] - attempts[0], 1.20)
            self.net.stop()

    async def test_disconnect_clears_timing_and_capabilities_during_backoff(self):
        async def session(reader, writer):
            if await self.join(reader, writer):
                msg = decode(await reader.readline())
                writer.write(encode(dict(t="pong", c=msg["c"], s=now()+100)))
                await writer.drain()
                await asyncio.sleep(.05)

        await self.connect(session)
        for _ in range(150):
            if any(status == "disconnected" for status, _ in self.status):
                break
            await asyncio.sleep(.01)
        self.assertEqual([k for k, _ in self.status], ["connected", "disconnected"])
        self.assertFalse(self.net.connected)
        self.assertIsNone(self.net.writer)
        self.assertIsNone(self.net.server_now())
        self.assertIsNone(self.net.rtt)
        self.assertFalse(self.net._samples)
        self.assertFalse(self.net.live_capable)
        self.assertFalse(self.net.send({"t": "ping"}))

    async def test_closing_room_before_snapshot_is_terminal(self):
        async def session(reader, writer):
            writer.write(encode({"t": "welcome", "v": PROTO_VERSION}))
            await writer.drain()
            await reader.readline()
            writer.write(encode({"t": "joined"}) + encode({"t": "bye"}))
            await writer.drain()
        await self.connect(session)
        await asyncio.wait_for(self.task, 1)
        self.assertEqual(self.received, [("bye", None, None)])
        self.assertFalse(self.status)
        self.assertFalse(self.net.connected)

    async def test_stop_while_waiting_for_initial_state_is_immediate(self):
        waiting = asyncio.Event()
        async def session(reader, writer):
            writer.write(encode({"t": "welcome", "v": PROTO_VERSION, "live": True}))
            await writer.drain()
            await reader.readline()
            writer.write(encode({"t": "joined"}))
            await writer.drain()
            waiting.set()
            await reader.read()
        await self.connect(session)
        await asyncio.wait_for(waiting.wait(), 1)
        await asyncio.sleep(.05)
        self.assertFalse(self.net.connected)
        self.assertFalse(self.net.live_capable)
        self.net.stop()
        await asyncio.wait_for(self.task, .5)
        self.assertFalse(self.received)
        self.assertFalse(self.status)

    def test_unusable_clock_sample_does_not_poison_following(self):
        net = NetClient("127.0.0.1", 1, "", "", "", "", None, None)
        net._on_pong(dict(c=now()-.05, s=now()+.25))
        best = net.offset, net.rtt
        for bad in (True, None, float("inf"), float("nan"), "3", 10 ** 500):
            net._on_pong(dict(c=now(), s=bad))
            net._on_pong(dict(c=bad, s=now()))
            self.assertEqual((net.offset, net.rtt), best)


if __name__ == "__main__":
    unittest.main(verbosity=2)
