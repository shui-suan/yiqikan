"""Local network fault injection and bounded correction under repeated stalls."""
import asyncio
from contextlib import suppress
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.common import PROTO_VERSION, encode, now
from yqk.netclient import NetClient
from yqk.plugins.sync import SyncPlugin


class Desktop(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.t = 100.
        for module in ("plugins.sync", "netclient"):
            clock = patch("yqk." + module + ".now", new=lambda: self.t)
            clock.start()
            self.addCleanup(clock.stop)
        ctx = Mock()
        b = ctx.bridge
        b.mpv.path = ""
        b.mpv.command = AsyncMock()
        b.mpv.get = AsyncMock(return_value=20.)
        b.mpv.set = AsyncMock(return_value=True)
        b.m = dict(speed=1., pause=False, duration=3600, path="https://test.invalid/one")
        b.cfg.bool.return_value = b.trusted.return_value = b.sleep_timer.for_entry.return_value = False
        b.cfg.str.return_value = "guest"
        b.cfg.list.return_value = []
        b._quality.active = b.loading = None
        b.seek_stalled = b.live_window.live = False
        b.release_open = AsyncMock()
        b.entry = 9
        s = self.s = SyncPlugin()
        await s.on_enable(ctx)
        s._desktop = s.entered = s.joined = True
        s.net = NetClient("", 0, "", "", "", "", None, None)
        s.net.connected = True
        s.net.writer = Mock()
        s.net.offset = 0.
        s.items = [dict(kind="url", uri=b.m["path"], id=7)]
        s.current = s.loaded_item = 7
        s._room_session = "first"
        s.owner = "host"
        s._take_state(dict(pos=25, rev=2, paused=False, at=self.t))

    async def late_landing(self):
        s = self.s
        await s._apply_desktop("recovered", 20.)
        s.mpv.command.assert_awaited_once_with("seek", 25., "absolute")
        # A previous playback-restart notification is already queued.
        await s._on_restart()
        self.t += 4
        s.mpv.get.return_value = 25.
        await s._apply_desktop("recovered")
        self.assertEqual(s.mpv.command.await_count, 1)
        s.mpv.set.assert_awaited_with("speed", 1.25)

    async def test_slow_fetched_seek_does_not_rebuffer_while_progressing(self):
        await self.late_landing()
        s = self.s
        for sec in range(1, 17):
            self.t += 1
            await s._apply_desktop("sync", 25 + 1.25 * sec)
        self.assertEqual(s.mpv.command.await_count, 1)
        self.assertIsNone(s._landing)

    async def test_ignored_speed_change_retries_after_grace(self):
        await self.late_landing()
        self.t += 4
        await self.s._apply_desktop("sync", 29.)
        self.s.mpv.command.assert_awaited_with("seek", 33., "absolute")

    async def test_explicit_seek_and_pause_win_while_trimming(self):
        await self.late_landing()
        s = self.s
        await s._on_server(dict(t="state", cause="seek", at=self.t, paused=False, rev=3, pos=80))
        s.mpv.command.assert_awaited_with("seek", 80., "absolute")
        self.assertIsNone(s._landing)
        await s._on_server(dict(t="state", cause="pause", at=self.t, paused=True, rev=4, pos=80))
        self.assertIs(s.m["pause"], True)

    async def test_failed_seek_never_enters_grace(self):
        s = self.s
        await s._apply_desktop("sync", 20.)
        self.t += 7.
        await s._apply_desktop("sync", 20.)
        s.mpv.command.assert_awaited_with("seek", 32., "absolute")
        self.assertEqual(s.mpv.command.await_count, 2)

    async def test_policy_revocation_accepts_unmodified_revision_immediately(self):
        s = self.s
        self.assertTrue(s._send_ctl("seek", 60.))
        s._on_members(dict(owner="host", control_mode="host", members=[]))
        self.assertIsNone(s.pending_ctl)
        self.t += .25
        await s._on_server(dict(t="sync", paused=False, pos=25.25, at=self.t, rev=2))
        self.assertEqual(s._room_clock_at, self.t)
        s.mpv.command.assert_awaited_once_with("seek", 25.25, "absolute")
        self.assertEqual(s.net.writer.write.call_count, 1)

    async def test_pending_valid_owner_control_ignores_old_rev(self):
        s = self.s
        s._send_ctl("seek", 61.)
        s._on_members(dict(owner=s.my_name, control_mode="host", members=[]))
        await s._on_server(dict(t="sync", paused=False, pos=24, at=self.t, rev=2))
        s.mpv.command.assert_not_awaited()
        self.assertTrue(s.pending_ctl)
        await s._on_server(dict(t="sync", paused=False, pos=61., at=self.t, rev=3))
        self.assertIsNone(s.pending_ctl)
        s.mpv.command.assert_awaited_once_with("seek", 61., "absolute")

    async def test_disconnected_during_change_does_not_resurrect_old_selection(self):
        await self.late_landing()
        s = self.s
        old = s.net.writer
        s.loading, s.loaded_item = dict(id=7, deadline=9999), None
        s.net.writer, s.net.connected = None, False
        await s._on_net_status("disconnected", "test")
        self.assertIsNone(s._landing)
        s.net.writer, s.net.connected = Mock(), True
        next_item = dict(id=7, kind="url", uri="https://other.invalid/two")
        await s._from_socket(s.net, s.net.writer, dict(
            t="room", items=[next_item], current=7, state=dict(pos=0., paused=True, rev=0, at=self.t)))
        await s._from_socket(s.net, old, dict(t="state", cause="seek", pos=84., rev=99, at=self.t, paused=False))
        self.assertIsNone(s.loading)
        self.assertEqual(s.pending_untrusted["uri"], next_item["uri"])
        self.assertEqual(s.rs["rev"], 0)
        self.assertEqual(s.mpv.command.await_count, 1)
        self.assertEqual((await s.on_call("room.diagnostics", {}))["reconnects"], 1)

    async def test_malformed_clocks_do_not_drive_player_or_reset_age(self):
        s = self.s
        self.t += 1
        for kind in ("state", "sync"):
            msg = dict(t=kind, cause="seek", pos=30., rev=3, paused=False, at=self.t)
            for update in (dict(at=float("nan")), dict(pos=float("inf")), dict(pos=-1),
                           dict(rev="42"), dict(rev=1), dict(rev=True), dict(paused="false")):
                await s._on_server({**msg, **update})
        self.assertEqual((s.rs["rev"], s._room_clock_at), (2, 100))
        s.mpv.command.assert_not_awaited()


class SocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_progressing_clock_can_keep_the_joined_room_alive(self):
        """Real TCP loopback. Only the silence timeout is compressed for CI."""
        writes = set()
        events = []
        rooms = []
        recovered = asyncio.Event()
        attempts = 0

        async def serve(reader, writer):
            nonlocal attempts
            writes.add(asyncio.current_task())
            attempts += 1
            index = attempts
            try:
                writer.write(encode(dict(t="welcome", v=PROTO_VERSION)))
                await reader.readline()
                state = dict(pos=10., paused=False, rev=7, at=now())
                writer.write(encode(dict(t="joined")) + encode(dict(t="room", current=index, state=state)))
                for i in range(150):
                    if index == 1:
                        writer.write(encode(dict(t="pong", c=now(), s=now())) + encode(dict(t="chat")) +
                                     encode(dict(t="sync", **state)) + encode(dict(t="sync", at=now())))
                    else:
                        writer.write(encode(dict(t="sync", pos=11., paused=True, rev=8, at=now())))
                    await writer.drain()
                    await asyncio.sleep(.025)
            except (OSError, ConnectionError):
                pass
            finally:
                writer.close()
                writes.discard(asyncio.current_task())

        def received(msg):
            if msg["t"] == "room":
                rooms.append(msg["current"])
                if len(rooms) == 2:
                    recovered.set()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        client = NetClient("127.0.0.1", server.sockets[0].getsockname()[1], "tests", "test-room",
                           "", "sample", received, lambda kind, text: events.append(kind))
        with patch("yqk.netclient.SILENCE_TIMEOUT", .35):
            task = asyncio.create_task(client.run())
            try:
                await asyncio.wait_for(recovered.wait(), 3)
                await asyncio.sleep(.50)
                self.assertEqual(rooms, [1, 2])
                self.assertEqual(events, ["connected", "disconnected", "connected"])
                self.assertTrue(client.connected)
            finally:
                client.stop()
                await asyncio.wait_for(task, 1)
                server.close()
                await server.wait_closed()
                for t in list(writes):
                    t.cancel()
                await asyncio.gather(*writes, return_exceptions=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
