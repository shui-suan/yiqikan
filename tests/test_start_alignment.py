"""Transient alignment after standalone mpv's immediate local play key."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.plugins.sync import SyncPlugin


class Alignment(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        s = self.sync = SyncPlugin()
        self.time = 500.0
        clock = patch("yqk.plugins.sync.now", side_effect=lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        s._init_catchup()
        s.cfg = Mock()
        s.cfg.bool.return_value = True
        s.user_speed = 1.0
        s.rs = {"rate": 1.0}
        s.expect_speed = None
        s.slowing = False
        s.mpv = AsyncMock()
        s.net = Mock(connected=True)
        s.joined = False

    async def test_both_directions_and_restore(self):
        s = self.sync
        for initial in (.21, -.21):
            speed = 1.0
            delta = initial
            for turn in range(6):
                s.mpv.reset_mock()
                await s._align_start("play" if not turn else "sync", delta)
                if s.mpv.set.await_count:
                    prop, speed = s.mpv.set.await_args.args
                    self.assertEqual(prop, "speed")
                    self.assertTrue(0.92 <= speed <= 1.08)
                    await s._on_prop("speed", speed, 1.0)
                self.assertEqual(s.user_speed, 1.0)
                delta += speed - 1.0
                self.time += 1.0
                if turn == 1:
                    self.assertLess(abs(delta), .1)
            self.assertLess(abs(delta), .045)
            self.assertEqual(speed, 1.0)
            self.assertIsNone(s._trim_rate)
            s.mpv.command.assert_not_called()
            s.net.send.assert_not_called()

    async def test_do_not_replace_drift_rules_or_override_preferences(self):
        s = self.sync
        for gap in (.015, .8, -1.1):
            self.assertFalse(await s._align_start("play", gap))
        s.cfg.bool.return_value = False
        self.assertFalse(await s._align_start("play", .15))
        s.cfg.bool.return_value = True
        s.user_speed = 1.5
        self.assertFalse(await s._align_start("play", .15))
        s.mpv.set.assert_not_awaited()

    async def test_repeated_reports_cannot_extend_alignment(self):
        s = self.sync
        for step in range(5):
            self.assertTrue(await s._align_start("play" if not step else "sync", -.2))
            self.time += 1.0
        s.mpv.set.assert_awaited_once_with("speed", 1.08)
        self.assertFalse(await s._align_start("sync", -.2))
        self.assertEqual(s.mpv.set.await_args.args, ("speed", 1.0))
        self.assertFalse(await s._align_start("sync", -.2))

    async def test_manual_speed_always_wins(self):
        s = self.sync
        await s._align_start("play", .12)
        await s._on_prop("speed", 1.25, .92)
        self.assertFalse(await s._align_start("sync", .15))
        await s._set_slow(False)
        self.assertEqual(s.user_speed, 1.25)
        self.assertEqual(s.mpv.set.await_count, 1)

    async def test_explicit_pause_aligns_once_without_reseeking_on_heartbeat(self):
        s = self.sync
        s.joined = True
        s.private = s._desktop = False
        s.loaded_item = s.current = 4
        s.user_seeking = s.loading = None
        s.rs.update(paused=True, pos=20.0)
        s.m = {"pause": True}
        s.mpv.get.return_value = 20.13
        await s._apply("pause")
        await s._apply("sync")
        s.mpv.command.assert_awaited_once_with("seek", 20.0, "absolute")
        s.net.send.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
