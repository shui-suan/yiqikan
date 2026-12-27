"""Desktop room clock while mpv waits for bytes. No external video or wall clock."""
import sys
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.plugins.sync import SyncPlugin


class CacheSync(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.t = 100.0
        clock = patch("yqk.plugins.sync.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        ctx = Mock()
        ctx.bridge.cfg.str.return_value = "room"
        ctx.bridge.cfg.bool.return_value = False
        ctx.bridge.cfg.list.return_value = []
        ctx.bridge.m = {"pause": False, "speed": 1.0, "duration": 240.0}
        ctx.bridge.mpv.path = ""
        ctx.bridge.mpv.get = AsyncMock(return_value=10.0)
        ctx.bridge.mpv.set = AsyncMock(return_value=True)
        ctx.bridge.mpv.command = AsyncMock()
        ctx.bridge._quality.active = None
        s = self.s = SyncPlugin()
        await s.on_enable(ctx)
        s._desktop = s.joined = s.synced = True
        s.net = Mock(connected=True)
        s.net.to_local.side_effect = lambda t: t
        s.items = [dict(kind="url", id=8, uri="https://example.org/movie")]
        s.current = s.loaded_item = 8
        s._take_state(dict(pos=10, paused=False, rev=5, at=self.t))
        self.get, self.set, self.command = s.mpv.get, s.mpv.set, s.mpv.command

    async def cache(self, flag):
        s = self.s
        old = s.m.get("paused-for-cache", False)
        s.m["paused-for-cache"] = flag
        await s._on_prop("paused-for-cache", flag, old)

    async def test_missing_extractor_cannot_resume_old_room_media(self):
        s = self.s
        s.sys = Mock()
        s.loaded_item = None
        s.items[0]["uri"] = "https://www.bilibili.com/video/BV17Ky6zqETA/"
        with patch.dict(os.environ, YQK_DESKTOP_YTDLP="missing"):
            await s._ensure_loaded()
        self.command.assert_not_awaited()
        self.assertTrue(s.m["pause"])
        self.assertIsNone(s.loading)
        self.assertEqual(s._failed, {"id": s.current})
        self.assertIn("Setup.cmd", s.sys.call_args.args[0])

    async def test_delayed_packets_belong_to_one_tcp_session(self):
        s = self.s
        old = s.net.writer
        s.net.writer = object()
        s._on_server = AsyncMock()
        for kind in ("joined", "room", "sync", "state", "playlist", "bye"):
            await s._from_socket(s.net, old, {"t": kind})
        await s._from_socket(Mock(), s.net.writer, {"t": "state"})
        s._on_server.assert_not_awaited()
        fresh = {"t": "room", "current": 15}
        await s._from_socket(s.net, s.net.writer, fresh)
        s._on_server.assert_awaited_once_with(fresh)
        s._on_server.reset_mock()
        s.net.writer = None
        await s._from_socket(s.net, old, {"t": "playlist"})
        await s._from_socket(s.net, old, {"t": "bye"})
        s._on_server.assert_awaited_once_with({"t": "bye"})

    async def test_offline_clears_seek_intent_without_loading_or_sharing(self):
        s = self.s
        s.private = True
        s._room_clock_at = self.t
        s.pending_ctl, s.user_seeking, s.own_seek = (5, 105, 95), self.t, (95, self.t)
        s.net.connected = False
        await s._on_net_status("disconnected", "reset")
        self.assertFalse(s.joined)
        self.assertTrue(s.private)
        self.assertEqual((s.pending_ctl, s.user_seeking, s.own_seek, s._room_clock_at), (None,) * 4)
        s.net.send.assert_not_called()
        self.command.assert_not_awaited()

    async def state(self, cause, pos, paused=False):
        s = self.s
        await s._on_server(dict(t="sync" if cause == "sync" else "state", cause=cause,
                                pos=pos, paused=paused, rev=s.rs["rev"] + (cause != "sync"), at=self.t))

    async def test_wait_button_reaches_buffering_follower_and_stays_local(self):
        await self.cache(True)
        self.s._report(10)
        msg = self.s.net.send.call_args.args[0]
        self.assertTrue(msg["buffering"])
        self.assertFalse(msg["synced"])
        self.s.net.send.reset_mock()
        await self.state("pause", 12, True)
        self.set.assert_awaited_once_with("pause", True)
        await self.state("sync", 12, True)
        self.command.assert_not_called()
        await self.cache(False)
        self.command.assert_awaited_once_with("seek", 12, "absolute")
        self.s.net.send.assert_not_called()

    async def test_explicit_seek_supersedes_blocked_range_without_waiting_for_time_pos(self):
        await self.cache(True)
        self.get.return_value = None
        await self.state("seek", 50)
        self.command.assert_awaited_once_with("seek", 50, "absolute")
        await self.state("sync", 51)
        await self.state("seek", 30)
        self.assertEqual(self.command.await_count, 2)
        self.command.assert_awaited_with("seek", 30, "absolute")
        await self.state("pause", 30, True)
        await self.state("play", 30)
        self.set.assert_awaited_with("pause", False)
        self.s.net.send.assert_not_called()

    async def test_long_stall_corrected_on_recovery_even_between_heartbeats(self):
        await self.cache(True)
        self.t += 6
        await self.state("sync", 16)
        self.command.assert_not_called()
        await self.cache(False)
        self.command.assert_awaited_once_with("seek", 16, "absolute")
        for i in range(1, 5):
            self.t += 1
            await self.state("sync", 16 + i)
        self.command.assert_awaited_once()
        self.s.net.send.assert_not_called()

    async def test_report_recovery_when_frame_lands_without_waiting_for_next_tick(self):
        s = self.s
        await self.cache(True)
        s._report(10)
        self.assertTrue(s.net.send.call_args.args[0]["buffering"])
        s.net.send.reset_mock()
        self.t += 10
        await self.state("sync", 20)
        await self.cache(False)
        self.command.assert_awaited_once_with("seek", 20, "absolute")
        s.net.send.assert_not_called()  # seek is still in flight
        self.get.return_value = 20.0
        await s._on_restart()
        await s._on_restart()
        s.net.send.assert_called_once()
        report = s.net.send.call_args.args[0]
        self.assertEqual((report["t"], report["item"], report["pos"]), ("report", 8, 20))
        self.assertFalse(report["buffering"])
        self.assertTrue(report["synced"])

    async def test_recovery_report_cannot_cross_a_room_or_private_boundary(self):
        s = self.s
        for change in ("session", "entry", "private"):
            await self.cache(True)
            s._report(10)
            s.net.send.reset_mock()
            if change == "session":
                s._room_session = "new"
            elif change == "entry":
                s.bridge.entry = 17
            else:
                s.private = True
            await self.cache(False)
            await s._on_restart()
            s.net.send.assert_not_called()

    async def test_short_recovery_reports_once_only_if_peers_saw_buffering(self):
        s = self.s
        for reported in (False, True):
            await self.cache(True)
            if reported:
                s._report(10)
            s.net.send.reset_mock()
            await self.cache(False)
            await s._on_restart()
            self.assertEqual(s.net.send.call_count, int(reported))

    async def test_slow_explicit_seek_corrects_once_at_real_restart(self):
        await self.state("seek", 30)
        await self.cache(True)
        self.t += 2
        self.get.return_value = 30.0
        await self.cache(False)
        self.command.assert_awaited_once()
        await self.s._on_restart()
        self.command.assert_awaited_with("seek", 32, "absolute")
        self.t += 2
        self.get.return_value = 32.0
        await self.s._on_restart()
        self.assertEqual(self.command.await_count, 2)
        self.s.net.send.assert_not_called()

    async def test_heartbeat_does_not_interrupt_decoder_or_seek(self):
        self.s.bridge._quality.active = 2
        await self.state("sync", 19)
        self.command.assert_not_called()
        await self.state("seek", 48)
        self.s.bridge._quality.active = None
        await self.state("sync", 49)
        self.command.assert_awaited_once_with("seek", 48, "absolute")
        self.t += 8
        await self.state("sync", 56)
        self.command.assert_awaited_with("seek", 56, "absolute")

    async def test_short_stall_trims_then_restores_room_speed(self):
        await self.cache(True)
        self.t += 1
        await self.cache(False)
        self.set.assert_awaited_once_with("speed", 1.25)
        self.s.m["speed"] = 1.25
        self.get.return_value = 11.0
        await self.state("sync", 11)
        self.set.assert_awaited_with("speed", 1.0)
        self.command.assert_not_called()

    async def test_resume_rechecks_native_pause_without_polling_on_sync(self):
        # A previous keep-open EOF acknowledged unpause, but the new file
        # stayed paused without a property change. The local mirror is stale.
        self.get.side_effect = {"pause": True, "time-pos": 10.}.get
        await self.s._apply_desktop("load", 10.)
        self.get.assert_awaited_once_with("pause")
        self.set.assert_awaited_once_with("pause", False)
        await self.s._apply_desktop("sync", 10.)
        self.assertEqual(self.get.await_count, 1)
        self.s.net.send.assert_not_called()

    async def test_failed_pause_retried_by_heartbeat(self):
        await self.cache(True)
        self.set.side_effect = [False, True]
        await self.state("pause", 11, True)
        self.assertFalse(self.s.m["pause"])
        await self.state("sync", 11, True)
        self.assertTrue(self.s.m["pause"])
        self.assertEqual(self.set.await_count, 2)
        self.command.assert_not_called()

    async def test_sample_time_precedes_slow_work_and_private_clock_is_not_exposed(self):
        s = self.s
        s.net.server_now.return_value = 500
        s._report(10, self.t - 1.25)
        self.assertEqual(s.net.send.call_args.args[0]["at"], 498.75)
        s.private = True
        s._report(10, self.t - 1.25)
        self.assertEqual(s.net.send.call_args.args[0]["at"], 500)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])

    async def test_private_stale_and_pending_controls_do_not_realign(self):
        s = self.s
        for private, pending, age in ((True, None, 0), (False, (5, 102, 15), 0), (False, None, 7)):
            s.private, s.pending_ctl = private, pending
            s._room_clock_at = self.t - age
            self.get.return_value = 1.0
            await self.cache(True)
            await self.cache(False)
        self.set.assert_not_called()
        self.command.assert_not_called()

    async def test_catchup_buffering_is_visible_without_other_state_changing(self):
        s = self.s
        s.private = True
        s._review = {"active": True, "suspended": False, "gap": 5}
        s._changed()
        first = s.ctx.emit_plugin_event.call_args.args[1]
        s._review.update(suspended=True)
        s._changed()
        self.assertEqual(s.ctx.emit_plugin_event.call_count, 2)
        self.assertFalse(first["catchup"]["suspended"])


if __name__ == "__main__":
    unittest.main()
