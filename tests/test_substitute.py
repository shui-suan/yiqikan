"""Per-room local alternatives, using only test-owned files and a private bridge."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError
from yqk.plugins import room_api
from yqk.plugins.sync import SyncPlugin


class Substitute(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory(prefix="yqk-local-video-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.video = self.root / "私人版-SECRET.mkv"
        self.video.write_bytes(b"test fixture")
        s = self.sync = SyncPlugin()
        ctx = Mock()
        b = self.b = ctx.bridge
        b.cfg.str.return_value = "raw"
        b.cfg.list.return_value = []
        b.cfg.bool.return_value = False
        b.loading = None
        b.m = {"pause": True}
        b.mpv.set = AsyncMock()
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 46})
        b.plugins = {"sync": s}
        b.post = lambda fn, *args: asyncio.create_task(fn(*args))
        b.is_substitute.return_value = False
        b.live_window.live = False
        b.end_pref = "stay"
        await s.on_enable(ctx)
        s.net, s.joined, s._desktop = Mock(connected=True), True, True
        s.net.server_now.return_value = 15
        s._room_session = "session"
        s.items = [dict(id=1, kind="file", name="公共片名.mkv", size=999)]
        s.current = s.missing = 1
        s.rs.update(pos=12, rev=3)
        self.args = {"room_session": "session", "room_item_id": "1", "path": str(self.video)}

    async def call(self, **args):
        result = await self.sync.on_call("room.substitute", dict(self.args, **args))
        if asyncio.isfuture(result):
            result = await result
        if isinstance(result, BridgeError):
            raise result
        return result

    async def rejected(self, code, **fields):
        with self.assertRaises(BridgeError) as why:
            await self.call(**fields)
        self.assertEqual(why.exception.code, code)
        self.assertNotIn("SECRET", why.exception.message)

    async def test_private_mapping_does_not_publish_name_size_or_duration(self):
        s = self.sync
        s.source_offset = 5
        response = await self.call()
        self.assertTrue(response["substitute"])
        self.assertEqual(response["source_offset"], 0)
        self.assertTrue(response["loading"])
        self.assertIsNone(response["missing"])
        s.mpv.command.assert_awaited_once_with("loadfile", str(self.video), "replace")
        self.b.mark_substitute.assert_called_once_with(46, str(self.video))
        s.net.send.assert_not_called()
        self.assertFalse(s.finder.known_dirs)
        self.assertNotIn("SECRET", str(s.ctx.emit_plugin_event.call_args_list))
        self.assertNotIn("SECRET", json.dumps(response, ensure_ascii=False))
        self.assertEqual(s._substitute_path(s.items[0]), str(self.video))
        for item in (None, dict(s.items[0], size=42), dict(s.items[0], name="同名"), dict(s.items[0], id=2)):
            self.assertIsNone(s._substitute_path(item))
        s.m.update({"path": str(self.video), "file-size": 12, "duration": 678})
        self.b.is_substitute.return_value = True
        await s._on_file_loaded(str(self.video), None)
        s.source_offset = 5
        s._report(17)
        report = s.net.send.call_args.args[0]
        self.assertEqual(report["pos"], 12)
        self.assertEqual(report["item"], 1)
        self.assertNotIn("size", report["file"])
        self.assertNotIn("dur", report["file"])
        self.assertNotIn("SECRET", str(report))
        state = s.get_ui_state()
        self.assertEqual(state["playback"]["room_pos"], 12)
        self.assertEqual(state["playback"]["pos"], 17)
        self.assertEqual(state["source_offset"], 5)

    async def test_no_binding_when_not_missing_or_stale(self):
        s = self.sync
        await self.rejected("STALE_ROOM", room_session=None)
        for value in ("2", 1, None, True):
            await self.rejected("STALE_MEDIA", room_item_id=value)
        await self.rejected("BAD_REQUEST", play=True)
        for key, value in (("waiting", True), ("private", True), ("loading", {}), ("missing", None)):
            with patch.object(s, key, value):
                await self.rejected("STALE_MEDIA")
        with patch.object(s, "_desktop", False):
            await self.rejected("FORBIDDEN")
        with patch.dict(s.rs, live=True):
            await self.rejected("STALE_MEDIA")
        with patch.dict(s.items[0], kind="url", uri="https://example.test"):
            await self.rejected("STALE_MEDIA")
        self.assertFalse(s._substitute)
        s.mpv.command.assert_not_awaited()

    async def test_only_explicit_absolute_local_videos(self):
        for name in ("notes.txt", "引导.m3u8", "watch.url", "empty.mp4", "trick.mkv.exe"):
            (self.root / name).write_bytes(b"" if name == "empty.mp4" else b"data")
            await self.rejected("INVALID_MEDIA", path=str(self.root / name))
        for path in (None, 1, {}, [], True, self.video.name, "https://example.org/SECRET.mkv",
                     "file://" + str(self.video), str(self.root / "not-found.mkv"),
                     str(self.video) + ":stream.mkv", str(self.root / ".." / self.root.name / self.video.name),
                     str(self.video) + "\x00.mkv", str(self.video) + "\n.mkv"):
            await self.rejected("INVALID_MEDIA", path=path)
        self.sync.mpv.command.assert_not_awaited()

    def test_network_and_device_names_rejected_before_lstat(self):
        with patch.object(room_api.os, "lstat") as check:
            for path in (r"\\remote\share\test.mp4", "//remote/share/film.mkv", r"\\?\C:\SECRET.mkv",
                         r"\\.\pipe\test.mkv", r"C:relative.mp4", r"C:\Users\file:other.mkv",
                         r"C:\Projects\NUL.mkv", r"\file.mp4"):
                self.assertIsNone(room_api._local_video(path))
            check.assert_not_called()
            if os.name == "nt":
                with patch("ctypes.windll.kernel32.GetDriveTypeW", return_value=4):
                    self.assertIsNone(room_api._local_video(str(self.video)))
                check.assert_not_called()

    def test_redirected_parent_rejected_before_target_access(self):
        info = Mock(st_mode=0o40755, st_file_attributes=0x400)
        with patch.object(room_api.os, "lstat", return_value=info) as check:
            self.assertIsNone(room_api._local_video(str(self.video)))
            self.assertEqual(check.call_count, 1)

    async def pause_before_commit(self):
        posted = asyncio.Queue()
        with patch.object(self.b, "post", lambda *args: posted.put_nowait(args)):
            reply = await self.sync.on_call("substitute", dict(self.args))
            fn, *args = await asyncio.wait_for(posted.get(), 2)
        return reply, fn, args

    async def test_delayed_result_cannot_rebind_after_switch_away_and_back(self):
        reply, fn, args = await self.pause_before_commit()
        self.sync._clear_substitute()
        await fn(*args)
        self.assertEqual((await reply).code, "STALE_MEDIA")
        self.sync.mpv.command.assert_not_awaited()

    async def test_cancellation_never_commits_or_blocks_new_selection(self):
        reply, fn, args = await self.pause_before_commit()
        reply.cancel()
        await fn(*args)
        self.sync.mpv.command.assert_not_awaited()
        self.assertTrue((await self.call())["substitute"])

    async def test_selection_rechecked_after_disk_work(self):
        reply, fn, args = await self.pause_before_commit()
        self.sync._room_session = "another"
        await fn(*args)
        self.assertEqual((await reply).code, "STALE_ROOM")
        self.sync.mpv.command.assert_not_awaited()

    async def test_timeout_does_not_block_retry_or_load_a_late_result(self):
        release = threading.Event()
        delayed = str(self.root / "slow.mkv")
        with patch.object(room_api, "SUBSTITUTE_TIMEOUT", .2), \
                patch.object(room_api, "_local_video", lambda p: release.wait(2) and p if p == delayed else p):
            try:
                request = await self.sync.on_call("substitute", dict(self.args, path=delayed))
                await self.rejected("BUSY")
                self.assertEqual((await request).code, "LOAD_TIMEOUT")
                self.assertTrue((await self.call())["substitute"])
            finally:
                release.set()
                await asyncio.gather(*self.sync._file_checks)
        self.sync.mpv.command.assert_awaited_once_with("loadfile", str(self.video), "replace")

    async def test_failed_file_can_be_replaced(self):
        s = self.sync
        await self.call()
        await s._room_load_failed("invalid SECRET")
        self.assertTrue(s._missing_now())
        self.assertIsNone(s._substitute)
        self.assertNotIn("SECRET", str(s.sys.call_args))
        self.assertTrue((await self.call())["substitute"])

    async def test_disconnect_drops_active_load_and_calibration(self):
        s = self.sync
        await self.call()
        s.source_offset = 4
        await s._on_net_status("disconnected", "offline")
        self.assertIsNone(s._substitute)
        self.assertIsNone(s.loading)
        self.assertEqual(s.source_offset, 0)
        self.assertFalse(s.get_ui_state()["substitute"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
