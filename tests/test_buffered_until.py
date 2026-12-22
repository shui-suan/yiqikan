"""Local playback reports, using mpv IPC without a player, network or personal files."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge, _buffer_end
from yqk.config import Config
from yqk.mpvipc import MpvIpc
from yqk.plugins.sync import SyncPlugin


def cache(*spans):
    return {"seekable-ranges": [{"start": start, "end": end} for start, end in spans],
            "cache-end": 600, "private": "local diagnostic"}


class Ranges(unittest.TestCase):
    def test_only_the_contiguous_part_covering_playback_counts(self):
        state = cache((60, 90), (22, 30), (17, 22), (0, 5), (9, 20))
        self.assertEqual(_buffer_end(state, 10, 100), 30)
        self.assertEqual(_buffer_end(state, 10, 26), 26)
        self.assertIsNone(_buffer_end(state, 6, 100))
        self.assertIsNone(_buffer_end(state, 30, 100))

    def test_unavailable_or_unreliable_means_unknown(self):
        for state in [None, 2, {}, {"cache-end": 80}, {"seekable-ranges": [None, {}, 5]},
                      cache((True, 65), (0, float("inf")), (0, 10**500), (0, "120")),
                      cache(*[(0, 50)] * 257)]:
            with self.subTest(state=state):
                self.assertIsNone(_buffer_end(state, 10, 100))


class LocalBuffer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.b = b = Bridge("", Config({}), data_dir=root.name)
        b.queue = asyncio.Queue()
        b.control = Mock()
        b.control.listening.side_effect = lambda topic: topic == "playback"
        b.entry, b.pos, b.frame_ready = 1, 10, True
        b.m.update(path="https://example.org/watch?token=private", duration=100, pause=False, vid=2)
        self.props = {"time-pos": 10, "demuxer-cache-state": cache((1, 34.1234))}
        b.mpv.get = AsyncMock(side_effect=self.props.get)

    async def publish(self):
        await self.b._buffer_probe
        _, fn, args = self.b.queue.get_nowait()
        await fn(*args)
        self.assertIsNone(self.b._buffer_probe)
        return self.b.playback_state()["buffered_until"]

    async def test_one_scalar_per_tick_only_for_local_playback(self):
        b = self.b
        self.assertIsNone(b.snapshot()["playback"]["buffered_until"])
        await b._on_tick()
        self.assertEqual(await self.publish(), 34.123)
        self.assertEqual(b.mpv.get.await_args_list, [call("time-pos"), call("demuxer-cache-state")])
        playback = b.snapshot()["playback"]
        b.control.broadcast.assert_called_once()
        kind, sent = b.control.broadcast.call_args.args
        self.assertEqual((kind, sent["buffered_until"]), ("playback.updated", 34.123))
        self.assertEqual(playback["buffered_until"], sent["buffered_until"])
        for secret in ("seekable-ranges", "local diagnostic", "token=private"):
            self.assertNotIn(secret, str(sent))
        room = SyncPlugin()
        await room.on_enable(Mock(bridge=b))
        room.net = Mock(connected=True)
        room.joined = room.synced = True
        room.current = room.loaded_item = 7
        room.items = [dict(kind="url", id=7, uri=b.m["path"])]
        room._report(b.pos)
        report = room.net.send.call_args.args[0]
        self.assertEqual(report["pos"], 10)
        self.assertNotIn("buffered_until", report)
        self.assertNotIn("token=private", str(report))

    async def test_no_extra_queries_for_idle_unready_live_or_no_subscriber(self):
        b = self.b
        for duration, ready, listening in [(None, True, True), (100, False, True), (100, True, False)]:
            b.m["duration"], b.frame_ready = duration, ready
            b.control.listening.side_effect = None
            b.control.listening.return_value = listening
            await b._on_tick()
        b.m["path"] = None
        await b._on_tick()
        self.assertEqual(b.mpv.get.await_args_list, [call("time-pos")] * 3)
        self.assertIsNone(b._buffer_probe)

    async def test_seek_clears_until_restart_and_drops_queued_results(self):
        b = self.b
        await b._on_tick()
        self.assertEqual(await self.publish(), 34.123)
        await b._on_tick()
        await b._buffer_probe
        _, late, args = b.queue.get_nowait()
        await b._on_mpv({"event": "seek"})
        self.assertIsNone(b.control.broadcast.call_args.args[1]["buffered_until"])
        await late(*args)
        self.assertIsNone(b.snapshot()["playback"]["buffered_until"])
        await b._on_tick()
        self.assertIsNone(b._buffer_probe)
        self.props["time-pos"] = 80
        await b._on_mpv({"event": "playback-restart"})
        await b._on_tick()
        self.assertIsNone(await self.publish())

    async def test_change_track_or_file_cannot_reuse_an_old_range(self):
        b = self.b
        await b._on_tick()
        self.assertEqual(await self.publish(), 34.123)
        await b._on_mpv({"event": "property-change", "name": "vid", "data": 3})
        self.assertIsNone(b.playback_state()["buffered_until"])
        b._quality.entry, b._quality.active = 1, 3
        b._playback_tick()
        self.assertIsNone(b._buffer_probe)
        b._quality.reset()
        await b._on_tick()
        self.assertEqual(await self.publish(), 34.123)
        await b._on_mpv({"event": "start-file", "playlist_entry_id": 2})
        self.assertIsNone(b.playback_state()["buffered_until"])

    async def test_silent_ipc_does_not_block_ticks_or_leak_pending_requests(self):
        b = self.b
        ipc = MpvIpc("")
        ipc.writer, ipc.closed = Mock(), asyncio.Event()
        written = asyncio.Event()
        ipc.writer.write.side_effect = lambda _: written.set()

        async def get(name):
            return self.props[name] if name == "time-pos" else await ipc.get(name)

        b.mpv.get = get
        b.emit = AsyncMock()
        await b._on_tick()
        b.emit.assert_awaited_once_with("tick.1s", {})
        b._playback_tick()
        self.assertIsNone(await asyncio.wait_for(self.publish(), 1))
        ipc.writer.write.assert_called_once()
        self.assertFalse(ipc._pending)
        self.assertIsNone(b.control.broadcast.call_args.args[1]["buffered_until"])

        written.clear()
        await b._on_tick()
        await asyncio.wait_for(written.wait(), 1)
        pending = b._buffer_probe
        await b._on_mpv({"event": "seek"})
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertFalse(ipc._pending)
        self.assertTrue(b.queue.empty())


if __name__ == "__main__":
    unittest.main()
