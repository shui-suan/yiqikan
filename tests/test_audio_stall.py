"""Offline mpv stall samples with a deterministic monotonic playback clock."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.config import Config
from yqk.mpvipc import MpvIpc


class AudioClock(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.b = b = Bridge("", Config({}), data_dir=root.name)
        b.queue = asyncio.Queue()
        b.control = Mock()
        b.control.listening.return_value = True
        b.entry, b.pos, b.frame_ready = 4, .083417, True
        b.m.update(path="clip", duration=3439.46, pause=False, aid=1, vid=1)
        self.props = {"time-pos": b.pos, "aid": 1, "audio-pts": .022, "current-ao": "wasapi",
                      "pause": False, "seeking": False, "paused-for-cache": False,
                      "eof-reached": False, "core-idle": False}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        b.mpv.command = AsyncMock()
        self.watch = b.audio_stall
        self.addCleanup(self.watch.reset)

    async def step(self, at):
        self.b.tick_sample_at = at
        self.watch.tick()
        if self.watch._probe:
            await self.watch._probe
            _, publish, args = self.b.queue.get_nowait()
            await publish(*args)
        return self.watch.stalled

    async def stalled(self):
        self.watch.reset()
        return [await self.step(i) for i in range(5)]

    async def test_stopped_audio_and_video_only_notify_on_transition(self):
        self.assertEqual(await self.stalled(), [False, False, False, True, True])
        self.b.control.broadcast.assert_called_once()
        self.props["audio-pts"] += .001
        self.assertFalse(await self.step(5))
        self.assertEqual(self.b.control.broadcast.call_count, 2)
        self.assertEqual(await self.stalled(), [False, False, False, True, True])
        self.b.pos += .001
        self.assertFalse(await self.step(5))
        self.b.mpv.command.assert_not_called()

    async def test_real_tick_and_playback_updates_do_not_leak_probe_data(self):
        b = self.b

        async def beat(at):
            with patch("yqk.bridge.now", return_value=at):
                await b._on_tick()
            await asyncio.gather(*(p for p in (self.watch._probe, b._buffer_probe) if p))
            while not b.queue.empty():
                _, fn, args = b.queue.get_nowait()
                await fn(*args)
            return b.playback_state().get("audio_stalled", False)

        self.assertEqual([await beat(i) for i in range(4)], [False, False, False, True])
        kind, playback = b.control.broadcast.call_args.args
        self.assertEqual(kind, "playback.updated")
        self.assertTrue(playback["audio_stalled"])
        for private in ("aid", "audio-pts", "current-ao", "wasapi"):
            self.assertNotIn(private, str(playback))
        self.props["time-pos"] += .01
        self.assertFalse(await beat(4))
        self.assertFalse(b.control.broadcast.call_args.args[1].get("audio_stalled"))

    async def test_player_events_clear_warning_without_waiting_for_next_tick(self):
        for name, data in (("pause", True), ("aid", 2), ("paused-for-cache", True)):
            self.assertTrue((await self.stalled())[-1])
            with patch.dict(self.b.m):
                await self.b._on_mpv({"event": "property-change", "name": name, "data": data})
                self.assertFalse(self.watch.stalled)
        self.assertTrue((await self.stalled())[-1])
        await self.b._on_mpv({"event": "seek"})
        self.assertFalse(self.watch.stalled)
        self.assertFalse(self.b.control.broadcast.call_args.args[1].get("audio_stalled"))
        await self.b._on_mpv({"event": "playback-restart"})
        self.assertTrue((await self.stalled())[-1])
        await self.b._on_mpv({"event": "start-file", "playlist_entry_id": 19})
        self.assertFalse(self.watch.stalled)

    async def test_audio_only_zero_position_and_negative_initial_pts(self):
        self.b.m["vid"] = False
        self.b.pos = self.props["time-pos"] = 0
        self.props["audio-pts"] = -.0405
        self.assertEqual(await self.stalled(), [False, False, False, True, True])

    async def test_progress_never_probes_even_on_backwards_jump(self):
        for i in range(90):
            self.b.pos = (i % 13) * .25
            self.assertFalse(await self.step(i))
        self.b.mpv.get.assert_not_called()

    async def test_long_still_frame_with_advancing_audio_is_not_stalled(self):
        for i in range(20):
            self.props["audio-pts"] = i * .25
            self.assertFalse(await self.step(i))
        self.assertEqual([await self.step(i) for i in (20, 21, 22)], [False, False, True])

    async def test_missing_malformed_or_disabled_clocks_do_not_probe(self):
        b = self.b
        for value in (None, False, -1, float("inf"), "0.0"):
            with patch.object(b, "pos", value):
                self.assertFalse(any(await self.stalled()))
        for key, value in (("pause", True), ("paused-for-cache", True), ("eof-reached", True),
                           ("path", None), ("aid", None), ("aid", False), ("aid", 0),
                           ("aid", "no"), ("aid", "auto")):
            with patch.dict(b.m, {key: value}):
                self.assertFalse(any(await self.stalled()))
        for name, value in (("loading", {}), ("frame_ready", False), ("_seek_started", 0),
                            ("entry", None), ("engine", "vlc"), ("control", None)):
            with patch.object(b, name, value):
                self.assertFalse(any(await self.stalled()))
        with patch.object(b._quality, "active", 2):
            self.assertFalse(any(await self.stalled()))
        with patch.object(b.live_window, "live", True):
            self.assertFalse(any(await self.stalled()))
        b.control.listening.return_value = False
        self.assertFalse(any(await self.stalled()))
        b.mpv.get.assert_not_called()

    async def test_native_changes_ahead_of_the_event_queue_and_invalid_samples(self):
        for name, value in (("pause", True), ("paused-for-cache", True), ("seeking", True),
                            ("eof-reached", True), ("core-idle", True), ("time-pos", .1),
                            ("aid", 2), ("current-ao", "null"), ("current-ao", None),
                            ("audio-pts", None), ("audio-pts", False), ("audio-pts", float("nan"))):
            with self.subTest(name=name, value=value), patch.dict(self.props, {name: value}):
                self.assertFalse(any(await self.stalled()))
        self.b.mpv.get.side_effect = OSError("private error detail")
        self.assertFalse(any(await self.stalled()))
        self.b.control.broadcast.assert_not_called()

    async def test_sampling_gap_and_change_of_track_or_entry_restart_the_window(self):
        for at in (0, 1, 2, 20, 21, 22):
            self.assertFalse(await self.step(at))
        self.b.entry += 1
        for at in (23, 24, 25):
            self.assertFalse(await self.step(at))
        self.b.m["aid"] = self.props["aid"] = 2
        for at in (26, 27, 28):
            self.assertFalse(await self.step(at))
        self.assertTrue(await self.step(29))

    async def test_late_probe_cannot_raise_alarm_after_reset_or_pause(self):
        for reset in (True, False):
            self.watch.reset()
            self.b.m["pause"] = False
            for at in range(3):
                self.assertFalse(await self.step(at))
            self.b.tick_sample_at = 3
            self.watch.tick()
            await self.watch._probe
            _, publish, args = self.b.queue.get_nowait()
            if reset:
                self.watch.reset()
            else:
                self.b.m["pause"] = True
            await publish(*args)
            self.assertFalse(self.watch.stalled)
        self.b.control.broadcast.assert_not_called()

    async def test_missing_ipc_reply_is_bounded_and_releases_pending_request(self):
        ipc = self.b.mpv = MpvIpc("")
        ipc.writer, ipc.closed = Mock(), asyncio.Event()
        await self.step(0)
        self.assertFalse(await asyncio.wait_for(self.step(1), 1))
        ipc.writer.write.assert_called_once()
        self.assertFalse(ipc._pending)


if __name__ == "__main__":
    unittest.main()
