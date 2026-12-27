"""The local cut timeline never becomes the room clock."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError
from yqk.mpvipc import MpvError
from yqk.plugins.sync import SyncPlugin


class SourceOffset(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.t = 100.0
        for mod in ("sync", "catchup"):
            clock = patch("yqk.plugins." + mod + ".now", side_effect=lambda: self.t)
            clock.start()
            self.addCleanup(clock.stop)
        ctx = Mock()
        b = ctx.bridge
        b.cfg.str.return_value = "raw"
        b.cfg.bool.return_value = False
        b.cfg.list.return_value = []
        b.m = {"path": "film.mkv", "pause": True, "duration": 80, "file-size": 9999, "speed": 1.0}
        self.mpv = {"seeking": False, "seekable": True, "time-pos": 18.125}
        b.entry, b.loading, b.frame_ready = 17, None, True
        b.mpv.path = ""
        b.mpv.get = AsyncMock(side_effect=self.mpv.get)
        b.mpv.set = AsyncMock(return_value=True)
        b.mpv.command = AsyncMock()
        b._native_entry_matches = AsyncMock(return_value=True)
        b._quality.active = None
        b.is_substitute.return_value = False
        b.live_window.live = False
        b.sleep_timer.for_entry.return_value = False
        b.release_open = AsyncMock()
        self.s = s = SyncPlugin()
        await s.on_enable(ctx)
        s.net = Mock(connected=True)
        s.net.to_local.side_effect = lambda t: t
        s.net.server_now.return_value = 120.0
        s.current = s.loaded_item = 9
        s.items = [dict(kind="file", name="film.mkv", id=9, size=9999)]
        s._room_session = "session"
        s._desktop = s.joined = s.entered = True
        s._take_state(dict(pos=13, rev=8, paused=True, at=self.t))
        self.ident = dict(room_session="session", room_item_id="9", entry=17)
        self.addAsyncCleanup(s._end_chase)

    def alternate(self):
        s = self.s
        s.m["path"] = "private-cut.mkv"
        s._substitute = s._substitute_key(s.items[0]), s.m["path"]
        s.bridge.is_substitute.return_value = True
        s.source_offset = 5

    def change(self, **args):
        return self.s.on_call("room.source_offset", dict(self.ident, **args))

    async def rejected(self, expected, **args):
        with self.assertRaises(BridgeError) as caught:
            await self.change(**args)
        self.assertEqual(caught.exception.code, expected)

    async def test_step_reset_and_invalid_values(self):
        s = self.s
        for args in ({}, {"offset": 5, "step": .1}, {"reset": 1}, {"calibrate": False},
                     {"offset": True}, {"step": -.0001}, {"step": 0}, {"offset": float("nan")},
                     {"offset": float("inf")}, {"step": "5"}, {"offset": 601}, {"offset": 10**500},
                     {"reset": True, "extra": True}):
            await self.rejected("BAD_REQUEST", **args)
        s.mpv.command.assert_not_called()
        self.assertEqual((await self.change(offset=-.125))["source_offset"], -.125)
        self.assertEqual((await self.change(step=.001))["source_offset"], -.124)
        s.mpv.command.assert_awaited_with("seek", 12.876, "absolute+exact", timeout=1.5)
        self.assertEqual((await self.change(offset=-600))["source_offset"], -600)
        await self.rejected("BAD_REQUEST", step=-.001)
        self.assertEqual((await self.change(reset=True))["source_offset"], 0)
        s.mpv.command.assert_awaited_with("seek", 13, "absolute+exact", timeout=1.5)
        s.net.send.assert_not_called()

    async def test_stale_and_live_and_unavailable(self):
        s = self.s
        await self.rejected("STALE_ROOM", room_session="old", offset=1)
        await self.rejected("STALE_ROOM", room_item_id=9, offset=1)
        await self.rejected("STALE_MEDIA", entry=18, offset=1)
        s.rs["live"] = True
        await self.rejected("LIVE_STREAM", offset=1)
        s.rs["live"] = False
        s.bridge._native_entry_matches.return_value = False
        await self.rejected("STALE_MEDIA", offset=1)
        s.bridge._native_entry_matches.return_value = True
        self.mpv["seeking"] = True
        await self.rejected("BUSY", calibrate=True)
        self.mpv["seekable"] = False
        await self.rejected("NOT_SEEKABLE", offset=1)
        self.t += 6
        await self.rejected("BUSY", offset=1)
        self.assertEqual(s.source_offset, 0)
        s.mpv.command.assert_not_called()

    async def test_clap_private_review_uses_moving_room_clock_once(self):
        s = self.s
        self.alternate()
        s.control_mode, s.owner = "host", "other"
        await s.stay_private()
        s.rs.update(paused=False, rate=1.5)
        self.t += 1
        state = await self.change(calibrate=True)
        self.assertEqual(state["source_offset"], 3.625)
        self.assertEqual(state["playback"]["room_pos"], 14.5)
        self.assertEqual(state["playback"]["pos"], 18.125)
        self.assertTrue(s._on_current())
        self.assertFalse(s.m["pause"])
        s.mpv.command.assert_not_called()
        s.net.send.assert_not_called()

    async def test_seek_rejection_and_lost_ack(self):
        s = self.s
        s.mpv.command.side_effect = MpvError("error")
        await self.rejected("PLAYER_UNAVAILABLE", offset=4)
        self.assertTrue(s._on_current())
        s.mpv.command.side_effect = MpvError("timeout")
        await self.rejected("PLAYER_UNAVAILABLE", offset=4)
        self.assertTrue(s.private)
        self.assertEqual(s.source_offset, 0)
        s._report(17)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])

    async def test_no_alternate_metadata_or_early_eof_or_leak(self):
        s = self.s
        self.alternate()
        s._report(18)
        report = s.net.send.call_args.args[0]
        self.assertEqual(report["file"], {"name": "film.mkv"})
        self.assertTrue(report["synced"])
        self.assertEqual(report["pos"], 13)
        self.assertNotIn("private", str(report))
        self.assertNotIn("offset", str(report))
        s.rs["paused"] = False
        s.m["eof-reached"] = True
        s.net.send.reset_mock()
        await s._on_eof()
        s.net.send.assert_not_called()
        s._report(80)
        self.assertFalse(s.net.send.call_args.args[0]["ended"])
        with self.assertRaises(BridgeError):
            await s._share(entry=17)
        s._clear_substitute()
        with self.assertRaises(BridgeError):
            await s._share()
        s._report(80)
        self.assertIsNone(s.net.send.call_args.args[0]["file"])

    async def test_shared_controls_use_public_time_even_for_incomplete_cuts(self):
        s = self.s
        self.alternate()
        s._room_seek({"pos": 20})
        self.assertEqual(s.net.send.call_args.args[0]["pos"], 15)
        s._room_seek({"mode": "relative", "pos": 2})
        msg = s.net.send.call_args.args[0]
        self.assertEqual((msg["pos"], msg["delta"]), (17, 2))
        self.assertNotIn("duration", msg)
        s.source_offset = -20
        await s.on_intercept_command("control.pause", {"scope": "room"}, "entry:desktop")
        self.assertEqual(s.net.send.call_args.args[0]["pos"], 13)
        s._room_seek({"pos": 5})
        self.assertEqual(s.net.send.call_args.args[0]["pos"], 25)

    async def test_owner_of_original_source_confirms_only_the_public_end(self):
        s = self.s
        s.owner = s.my_name
        for offset in (5, -5):
            s.source_offset = offset
            s.rs.update(paused=False, pos=75)
            s.m["eof-reached"] = offset > 0
            s._report(75 + offset)
            self.assertFalse(s.net.send.call_args.args[0]["ended"])
            s.rs["pos"] = 80
            s._report(min(80, 80 + offset))
            msg = s.net.send.call_args.args[0]
            self.assertTrue(msg["ended"])
            self.assertEqual(msg["pos"], 80)
        self.alternate()
        s._report(80)
        self.assertFalse(s.net.send.call_args.args[0]["ended"])

    async def test_private_review_wait_before_the_first_local_frame(self):
        s = self.s
        s.source_offset = -16
        s.rs["paused"] = False
        await s.stay_private()
        self.mpv["time-pos"] = .1
        self.assertEqual(s._expected(), 0)
        s._review_sample(.1)
        self.assertEqual(s._review["gap"], 3.1)
        await s._do_wait_sync(dict(id=9))
        self.assertTrue(s._chase.waiting and s.private)
        self.t += 3
        s._chase.timer.cancel()
        await s._chase_step(s._chase)
        self.assertTrue(s._on_current())

    async def test_negative_offset_waits_then_releases_at_first_local_frame(self):
        s = self.s
        s.rs["paused"] = False
        await self.change(offset=-15)
        self.assertTrue(s.m["pause"])
        s._report(0)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])
        s.own_seek = None
        self.t += 2
        await s._apply_desktop("sync", 0)
        self.assertFalse(s.m["pause"])
        s._report(0)
        self.assertEqual(s.net.send.call_args.args[0]["pos"], 15)
        s.rs["pos"] = 100
        await s._apply_desktop("sync", 79.99)
        self.assertTrue(s.m["pause"])
        s._report(79.99)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])

    async def test_replay_gap_cache_recovery_and_return(self):
        s = self.s
        self.alternate()
        await s.stay_private()
        s._review_sample(15)
        self.assertEqual((s._review["direction"], s._review["gap"]), ("behind", 3))
        s._review_sample(21)
        self.assertEqual(s._review["direction"], "ahead")
        await s._back()
        self.assertTrue(s._on_current())
        s.m["paused-for-cache"] = True
        await s._apply_desktop("sync", 5)
        s._report(15)
        self.assertEqual(s.net.send.call_args.args[0]["pos"], 10)
        self.assertTrue(s.net.send.call_args.args[0]["buffering"])
        s.m["paused-for-cache"] = False
        await s._apply_desktop("recovered", 5)
        s.mpv.command.assert_awaited_with("seek", 18, "absolute")

    async def test_reconnect_invalidates_inflight_alternate_before_reusing_id(self):
        s = self.s
        self.alternate()
        s.loading = dict(id=9, substitute=True, entry=18)
        await s._on_net_status("disconnected", "offline")
        self.assertEqual(s.source_offset, 0)
        self.assertIsNone(s._substitute)
        self.assertIsNone(s.loaded_item)
        self.assertIsNone(s.loading)
        s.net.connected = s.joined = True
        self.assertFalse(s._playing_item_matches(s.items[0], ("file", "film.mkv")))
        s._report(18)
        self.assertIsNone(s.net.send.call_args.args[0]["file"])

    async def test_missing_alternate_after_lost_load_ack(self):
        s = self.s
        self.alternate()
        s.mpv.command.side_effect = MpvError("timeout")
        with self.assertLogs("yiqikan.sync", level="ERROR") as captured:
            await s._load_room_target(s.items[0], "private-cut.mkv")
        self.assertNotIn("private-cut", str(captured.output))
        self.assertNotIn("private-cut", str(s._issued))
        s.bridge.mark_substitute.assert_called_once_with(None, "private-cut.mkv")
        self.assertIsNone(s._substitute)
        self.assertEqual(s.source_offset, 0)
        self.assertTrue(s._missing_now())

    async def test_switch_during_an_alternate_load_drops_pending_path_and_start(self):
        s = self.s
        self.alternate()
        s.loaded_item = None
        s.loading = dict(id=9, entry=17, target=s.m["path"], substitute=True)
        s._ensure_loaded = AsyncMock()
        await s._on_playlist(dict(current=10, items=[dict(kind="file", id=10, name="next.mkv")]))
        self.assertIsNone(s.loading)
        self.assertIsNone(s._substitute)
        self.assertEqual(s.source_offset, 0)
        s.mpv.set.assert_any_await("start", "none")
        s._ensure_loaded.assert_awaited_once()

    async def test_switch_movie_and_leave_clear_local_state(self):
        s = self.s
        self.alternate()
        await s.stay_private()
        await s._on_playlist(dict(current=10, items=[dict(kind="file", id=10, name="next.mkv")]))
        self.assertEqual(s.source_offset, 0)
        self.assertIsNone(s._substitute)
        self.assertTrue(s.private)
        s.source_offset = 2
        await s._disconnect()
        self.assertEqual(s.source_offset, 0)


if __name__ == "__main__":
    unittest.main()
