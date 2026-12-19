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
        b.m = {"path": "https://www.bilibili.com/video/BV1GJ411x7h7/"}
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

    async def reload_bili(self):
        b = self.bridge
        b._push_playback = Mock()
        b._overlays = {}
        b.emit = AsyncMock()
        b.item_id, b.frame_ready = "personal", True
        b.m.update({"pause": True, "vid": 7, "height": 1080})
        self.values.update({"file-format": "multi/unknown", "time-pos": 6.75, "path": b.m["path"]})
        b.mpv.command.side_effect = [{"playlist_entry_id": 30}, {"playlist_entry_id": 31}]
        await self.choose(9)
        b.mpv.command.assert_awaited_once_with("loadfile", b.m["path"], "replace", -1,
            "start=6.750,vid=9,script-opts-append=yiqikan-keep-edl=29")
        self.values["playlist/0/id"] = 30
        return b._quality

    async def test_remote_switch_preserves_history_identity_and_pause(self):
        q = await self.reload_bili()
        b = self.bridge
        self.assertTrue(b.m["paused-for-cache"])
        self.assertTrue((await self.choose(8))["queued"])
        for ev in ({"event": "end-file", "reason": "stop", "playlist_entry_id": 29},
                   {"event": "property-change", "name": "path", "data": None},
                   {"event": "start-file", "playlist_entry_id": 30}, {"event": "file-loaded"}):
            await b._on_mpv(ev)
        self.assertTrue(b.frame_ready)
        self.assertEqual(b.item_id, "personal")
        b.emit.assert_not_called()
        self.values.update({"height": 720, "vid": 9})
        self.assertFalse(await q.consume({"event": "playback-restart"}))
        b.emit.assert_awaited_once_with("media.quality", {})
        self.assertEqual(b.m["height"], 720)
        self.assertTrue(b.m["pause"])
        self.assertIsNone(q.transition)
        self.assertEqual(q.queued, 8)
        self.assertFalse(b.m["paused-for-cache"])

    async def test_remote_switch_retries_once_without_expired_urls(self):
        q = await self.reload_bili()
        q.transition["deadline"] = 0
        await q.tick()
        self.assertTrue(q.restoring)
        self.assertEqual(self.bridge.mpv.command.await_args.args[-1], "start=6.750,vid=7")
        self.assertFalse(await q.consume({"event": "end-file", "reason": "error", "playlist_entry_id": 31}))
        self.assertIsNone(q.transition)
        self.assertIsNone(self.bridge.m["path"])
        self.assertEqual(self.bridge.mpv.command.await_count, 2)

    async def test_switch_never_reopens_over_new_room_video(self):
        q = await self.reload_bili()
        self.values["playlist/0/id"] = 44
        q.transition["deadline"] = 0
        await q.tick()
        self.assertIsNone(q.transition)
        self.bridge.mpv.command.assert_awaited_once()
        self.assertFalse(self.bridge.m["paused-for-cache"])

    async def test_new_entry_and_explicit_open_both_clear_switch(self):
        q = await self.reload_bili()
        self.assertFalse(await q.consume({"event": "start-file", "playlist_entry_id": 42}))
        self.assertIsNone(q.transition)
        self.bridge.entry = self.values["playlist/0/id"] = 29
        self.bridge.mpv.command.reset_mock()
        q = await self.reload_bili()
        self.bridge.cancel_open()
        self.assertIsNone(q.transition)
        self.assertFalse(self.bridge.m["paused-for-cache"])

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
