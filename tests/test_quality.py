"""Check desktop stream priorities and privacy without network or a user profile."""
import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.quality import QualitySwitch
from yqk.common import BridgeError
from yqk.mpvipc import MpvIpc, MpvError


class QualityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bridge = b = Bridge.__new__(Bridge)
        b._quality = QualitySwitch(b)
        b.pos = 7.0
        b.toast = Mock()
        b.entry = 29
        b.loading = None
        b.m = {"path": "test.mkv"}
        b._seek_started = None
        b.post = Mock()
        self.tracks = [
            {"type": "video", "id": 7, "demux-h": 1080, "demux-w": 1920, "demux-fps": 30,
             "hls-bitrate": 5000000, "selected": True, "title": "private title"},
            {"type": "video", "id": 8, "demux-h": 1080, "demux-w": 1920, "demux-fps": 60,
             "hls-bitrate": 4500000, "external-filename": "private source"},
            {"type": "video", "id": 9, "demux-h": 1280, "demux-w": 720, "demux-fps": 60},
            {"type": "video", "id": 10, "demux-h": 1080, "demux-w": 1920, "demux-fps": 60,
             "hls-bitrate": 4900000},
            {"type": "audio", "id": 5, "selected": True},
            {"type": "video", "id": 1, "image": True, "demux-h": 4096},
        ]
        self.values = values = {"track-list": self.tracks, "playlist-pos": 0, "playlist/0/id": 29}
        b.mpv = SimpleNamespace(get=AsyncMock(side_effect=values.get), command=AsyncMock())

    async def test_priority_and_redaction(self):
        self.bridge.m["path"] = "https://www.bilibili.com/video/BV1GJ411x7h7/"
        data = await self.bridge._qualities()
        self.assertTrue(data["bilibili"])
        self.assertEqual([r["id"] for r in data["tracks"]], [10, 8, 7, 9])
        self.assertTrue(data["tracks"][2]["selected"])
        self.assertNotIn("private", str(data))
        self.assertNotIn("BV1GJ411x7h7", str(data))
        self.bridge.m["path"] = "https://bilibili.com.example.invalid/file"
        self.assertFalse((await self.bridge._qualities())["bilibili"])

    async def test_only_selected_video_changes(self):
        for entry, vid in [(29, 5), (29, 1), (20, 7)]:
            with self.assertRaises(BridgeError):
                await self.bridge._control("quality", {"entry": entry, "id": vid})
        await self.bridge._control("quality", {"entry": 29, "id": 8})
        self.bridge.mpv.command.assert_awaited_once_with("set_property", "vid", 8)

    def choose(self, vid):
        return self.bridge._control("quality", {"entry": 29, "id": vid})

    def select(self, vid):
        self.bridge.m["vid"] = vid
        for track in self.tracks:
            if track["type"] == "video":
                track["selected"] = track["id"] == vid

    async def test_stall_restores_once_without_room_commands(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        b.m["paused-for-cache"] = True
        q.since -= 9
        await q.tick()
        b.mpv.command.assert_awaited_with("set_property", "vid", 7)
        self.select(7)
        q.since -= 9
        await q.tick()
        await q.tick()
        self.assertEqual(b.mpv.command.await_count, 2)
        self.assertIsNone(q.active)
        self.assertEqual(b.toast.call_count, 2)

    async def test_pause_is_not_a_stall(self):
        await self.choose(8)
        self.select(8)
        b = self.bridge
        b.m["pause"] = True
        b._quality.since -= 10
        await b._quality.tick()
        b.toast.assert_not_called()
        self.assertIsNone(b._quality.active)

    async def test_short_burst_then_buffering_keeps_previous_track(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        q.since -= 1
        b.pos += .2
        await q.tick()
        self.assertEqual(q.good, 7)
        b.m["paused-for-cache"] = True
        q.since -= 8
        await q.tick()
        b.mpv.command.assert_awaited_with("set_property", "vid", 7)

    async def test_frozen_timestamp_without_cache_flag_is_not_success(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        b.pos += .22
        for _ in range(8):
            q.since -= 1
            await q.tick()
        self.assertTrue(q.restoring)
        b.mpv.command.assert_awaited_with("set_property", "vid", 7)

    async def test_fresh_seek_alone_does_not_prove_decoding(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        q.since -= 3
        b.pos += 60
        await q.tick()
        self.assertEqual(q.active, 8)
        for _ in range(2):
            q.since -= 1
            b.pos += .25
            await q.tick()
        self.assertIsNone(q.active)
        self.assertEqual(b.mpv.command.await_count, 1)

    async def test_burst_preserves_confirmed_track_over_unproven_intermediate(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        await self.choose(9)
        q.since -= 1
        b.pos += .3
        await q.tick()
        self.assertEqual(q.active, 9)
        self.select(9)
        q.since -= 9
        await q.tick()
        b.mpv.command.assert_awaited_with("set_property", "vid", 7)

    async def test_playback_resuming_at_timeout_gets_one_more_sample(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        self.select(8)
        q.since -= 7
        await q.tick()
        q.since -= 1
        b.pos += .25
        await q.tick()
        self.assertEqual(q.active, 8)
        q.since -= 1
        b.pos += .25
        await q.tick()
        self.assertIsNone(q.active)
        self.assertEqual(b.mpv.command.await_count, 1)

    async def test_invalid_and_cancelled_choices_leave_no_stale_switch(self):
        b, q = self.bridge, self.bridge._quality
        await self.choose(8)
        await self.choose(9)
        with self.assertRaises(BridgeError):
            await self.choose(55)
        self.assertEqual((q.active, q.queued), (8, 9))
        q.reset()
        b.mpv.command.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.choose(8)
        self.assertIsNone(q.entry)

    async def test_new_file_in_mpv_precedes_start_file_event(self):
        b = self.bridge
        await self.choose(8)
        self.assertTrue((await self.choose(9))["queued"])
        self.values["playlist/0/id"] = 30
        b._quality.since -= 3
        await b._quality.tick()
        self.assertIsNone(b._quality.active)
        b.mpv.command.assert_awaited_once_with("set_property", "vid", 8)

    async def test_latest_choice_can_cancel_a_pending_change(self):
        b = self.bridge
        await self.choose(8)
        self.select(8)
        await self.choose(10)
        await self.choose(9)
        self.assertFalse((await self.choose(8))["queued"])
        b._quality.since -= 2
        b.pos += 1
        await b._quality.tick()
        b.mpv.command.assert_awaited_once_with("set_property", "vid", 8)

    async def test_ipc_wait_is_bounded(self):
        async def hung(*_):
            await asyncio.sleep(60)
        b = self.bridge
        b.mpv.command.side_effect = hung
        with patch("yqk.quality.IPC_TIMEOUT", .04), self.assertRaises(BridgeError):
            await asyncio.wait_for(self.choose(8), 1)
        self.assertIsNone(b._quality.active)

    def online(self):
        b = self.bridge
        b.m.update(path="https://example.org/watch", pause=False, duration=60)
        self.select(7)
        return b, b._quality

    async def flush_network_choice(self):
        await asyncio.sleep(.025)
        await self.bridge.post.call_args.args[0]()

    async def test_network_burst_validates_all_and_applies_only_last(self):
        b, q = self.online()
        with patch("yqk.quality.NETWORK_DELAY", .005):
            for vid in (8, 10, 8, 9):
                self.assertTrue((await self.choose(vid))["queued"])
            with self.assertRaises(BridgeError):
                await self.choose(1)
            b.mpv.command.assert_not_called()
            await self.flush_network_choice()
        b.mpv.command.assert_awaited_once_with("set_property", "vid", 9)
        self.assertEqual((q.active, q.good), (9, 7))

    async def test_scheduled_write_cannot_cross_entries_or_survive_a_new_choice(self):
        b, q = self.online()
        with patch("yqk.quality.NETWORK_DELAY", .005):
            await self.choose(8)
            await asyncio.sleep(.025)
            old = b.post.call_args.args[0]
            self.assertFalse((await self.choose(7))["queued"])
            await self.choose(9)
            await old()
            self.assertEqual(q.queued, 9)
            self.values["playlist/0/id"] = 30
            await self.flush_network_choice()
        self.assertIsNone(q.entry)
        b.mpv.command.assert_not_called()

    async def test_unacknowledged_network_write_is_observed_not_resent(self):
        b, q = self.online()
        async def hung(*_):
            await asyncio.sleep(60)
        b.mpv.command.side_effect = hung
        with patch("yqk.quality.IPC_TIMEOUT", .04), patch("yqk.quality.NETWORK_DELAY", 0):
            await self.choose(8)
        self.assertEqual(q.active, 8)
        self.select(8)
        for _ in range(3):
            b.pos += .8
            q.since -= 1
            await q.tick()
        self.assertIsNone(q.entry)
        self.assertEqual(b.mpv.command.await_count, 1)

    async def test_cached_opening_can_end_after_initial_confirmation(self):
        b, q = self.online()
        with patch("yqk.quality.NETWORK_DELAY", 0):
            await self.choose(8)
        self.select(8)
        start = q.since
        with patch("yqk.quality.now") as clock:
            for elapsed in (1.65, 2.65):
                clock.return_value = start + elapsed
                b.pos += 1.
                await q.tick()
            self.assertIsNone(q.active)
            self.assertIsNotNone(q.recent)
            b.m["paused-for-cache"] = True
            clock.return_value = start + 3.65
            await q.tick()
            self.assertEqual(q.good, 7)
            self.assertFalse(q.restoring)
            self.assertIn(9, q.allowed)
            clock.return_value = start + 8.65
            await q.tick()
            self.assertTrue(q.restoring)
            b.mpv.command.assert_awaited_with("set_property", "vid", 7)

    async def test_recent_quality_guard_never_crosses_a_seek_pause_or_entry(self):
        b, q = self.online()
        for event in ("seek", "pause", "entry", "deadline"):
            b.entry = 29
            b.m.update({"paused-for-cache": True, "pause": event == "pause"})
            q.recent = (29, 7, 8, 1., {7, 8})
            if event == "seek":
                q.sought()
            if event == "entry":
                b.entry = 30
            with patch("yqk.quality.now", return_value=10. if event == "deadline" else 5.):
                await q.tick()
            self.assertIsNone(q.recent)
            self.assertIsNone(q.active)
        b.mpv.command.assert_not_awaited()

    async def test_network_stall_while_paused_keeps_last_request(self):
        b, q = self.online()
        b.recover_quality = AsyncMock(return_value=True)
        with patch("yqk.quality.NETWORK_DELAY", 0):
            await self.choose(8)
            self.select(8)
            await self.choose(10)
            await self.choose(9)
        b.m.update({"pause": True, "paused-for-cache": True})
        q.since -= 20
        await q.tick()
        b.recover_quality.assert_not_awaited()
        b.m["pause"] = False
        q.since -= 9
        await q.tick()
        await q.tick()
        b.recover_quality.assert_awaited_once_with(29, 9)
        self.assertIsNone(q.entry)

    async def test_reconnect_respects_consent_pause_entry_and_cooldown(self):
        b, _ = self.online()
        url = b.m["path"]
        b._quality_reopen_after = 0
        b._share_source = (29, url, url)
        b._short_open = b.pending_trust = None
        b.live_window = SimpleNamespace(live=False)
        b._owned, b.emit = Mock(return_value=True), AsyncMock()
        b.trusted = Mock(return_value=False)
        self.values.update(path=url, pause=False)
        self.assertFalse(await b.recover_quality(29, 7))
        b.trusted.return_value = True
        for key, value in (("pause", True), ("playlist/0/id", 30), ("path", "other")):
            with patch.dict(self.values, {key: value}):
                self.assertFalse(await b.recover_quality(29, 7))
        self.assertFalse(await b.recover_quality(29, 5))
        b.pos = 59.8
        self.assertFalse(await b.recover_quality(29, 7))
        b.emit.assert_not_awaited()
        b.pos = 7
        self.assertTrue(await b.recover_quality(29, 7))
        self.assertFalse(await b.recover_quality(29, 7))
        b.emit.assert_awaited_once_with("media.quality_stalled", {"entry": 29, "vid": 7})

    async def test_failed_and_cancelled_writes_are_not_retained(self):
        ipc = MpvIpc("unused")
        with self.assertRaises(MpvError):
            await ipc.command("get_property", "vid")
        self.assertFalse(ipc._pending)
        ipc.writer, ipc.closed = Mock(), asyncio.Event()
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(ipc.command("get_property", "vid"), .02)
        self.assertFalse(ipc._pending)


if __name__ == "__main__":
    unittest.main()
