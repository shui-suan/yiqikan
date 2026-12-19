"""Deterministic private replay checks. Run with python -B tests/test_catchup.py."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError, now
from yqk.plugins.catchup import plan
from yqk.plugins.sync import SyncPlugin


class CatchupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        s = self.sync = SyncPlugin()
        s._init_catchup()
        s.net = SimpleNamespace(connected=True, send=Mock())
        s.private = s.joined = True
        s.current = 8
        s.privacy = "raw"
        s.items = [{"id": 8, "name": "movie.mkv", "kind": "file", "size": 50}]
        s.m = {"path": "movie.mkv", "file-size": 50, "pause": False, "duration": 300}
        s.rs = {"rev": 5, "paused": False, "pos": 105.0, "at_local": now()}
        s._room_clock_at = now()
        s.bridge = SimpleNamespace(entry=2, loading=None)
        s.loading = s.loaded_item = s.user_seeking = s.pending_untrusted = None
        s.slowing = s.synced = s.after_load = False
        s.user_speed = 1.5
        s.mpv = SimpleNamespace(get=AsyncMock(return_value=95.0), set=AsyncMock(return_value=True))
        s.ctx = SimpleNamespace(post=Mock(), toast=Mock())
        s._changed = Mock()
        s.get_ui_state = lambda: {"private": s.private, "catchup": s._review}
        self.addAsyncCleanup(s._end_chase)

    async def start(self):
        await self.sync._do_catchup({"id": "8"})
        return self.sync._chase

    async def advance(self, pos):
        s = self.sync
        s._chase.timer.cancel()
        s.mpv.get.return_value = pos
        await s._chase_step(s._chase)

    def test_plan(self):
        self.assertEqual(plan(5, False, 100), (1.25, 20))
        self.assertEqual(plan(10, False, 100), (1.5, 20))
        self.assertEqual(plan(50, False, 100), (2, 50))
        self.assertEqual(plan(10, True, 100)[0], 1.5)
        self.assertAlmostEqual(plan(10, True, 100)[1], 10 / 1.5)
        self.assertEqual(plan(10, False, 4)[0], 2)

    async def test_tolerance_and_no_shared_commands(self):
        s = self.sync
        await self.start()
        self.assertTrue(s.owns_playback())
        await self.advance(104.68)
        self.assertTrue(s.private)
        await self.advance(104.82)
        self.assertFalse(s.private)
        self.assertIsNone(s._chase)
        self.assertEqual(s.loaded_item, 8)
        s.mpv.set.assert_called_with("speed", 1)
        s.net.send.assert_not_called()

    async def test_user_pause_and_buffering(self):
        s = self.sync
        await self.start()
        s.m["pause"] = True
        await self.advance(105)
        self.assertTrue(s._review["suspended"] and s.private)
        s.m.update({"pause": False, "paused-for-cache": True})
        await self.advance(None)
        self.assertTrue(s.private)
        s.m["paused-for-cache"] = False
        await self.advance(105)
        self.assertFalse(s.private)

    async def test_room_pauses_and_seeks(self):
        s = self.sync
        await self.start()
        s.rs.update(rev=6, paused=True, pos=120)
        await self.advance(96)
        self.assertEqual(s._review["rate"], 2)
        self.assertEqual(s._review["eta"], 12)
        await self.advance(119.9)
        self.assertFalse(s.private)
        s.mpv.set.assert_called_with("pause", True)
        s.net.send.assert_not_called()

    async def test_manual_rate_seek_and_cancel(self):
        s = self.sync
        for control in ("control.seek", "control.rate", None):
            stale = await self.start()
            if control:
                self.assertFalse(await s.on_intercept_command(control, {"pos": 30, "rate": 1.25}, None))
            else:
                await s._do_cancel_catchup({})
            self.assertTrue(s.private)
            self.assertTrue(stale.timer.cancelled())
            s.mpv.set.assert_called_with("speed", 1.5)
            s.mpv.set.reset_mock()
            await s._chase_step(stale)
            s.mpv.set.assert_not_called()
        s.net.send.assert_not_called()

    async def test_reject_mismatched_source_or_live(self):
        s = self.sync
        for field, value in (("path", "other.mkv"), ("file-size", 777), ("duration", None)):
            old = s.m[field]
            s.m[field] = value
            with self.assertRaises(BridgeError):
                await self.start()
            s.m[field] = old
        with self.assertRaises(BridgeError):
            await s._do_catchup({"id": "7"})
        s.mpv.set.assert_not_called()

    async def test_changed_entry_offline_stale_clock_or_ahead(self):
        s = self.sync
        for obj, key, value in ((s.bridge, "entry", 3), (s.net, "connected", False),
                                (s, "_room_clock_at", now() - 10), (s, "current", 9), (s, "rs", dict(s.rs, pos=60))):
            old = getattr(obj, key)
            await self.start()
            setattr(obj, key, value)
            await self.advance(101)
            self.assertTrue(s.private)
            self.assertIsNone(s._chase)
            s.mpv.set.assert_called_with("speed", 1.5)
            setattr(obj, key, old)
        s.net.send.assert_not_called()

    async def test_too_close_to_end(self):
        s = self.sync
        s.m["duration"] = 108
        await self.start()
        self.assertTrue(s._review["limited"])
        self.assertEqual(s._review["rate"], 2)

    async def test_failed_rate_stops_and_restores(self):
        s = self.sync
        s.mpv.set.side_effect = [False, True]
        await self.start()
        self.assertIsNone(s._chase)
        self.assertTrue(s.private)
        s.mpv.set.assert_called_with("speed", 1.5)


if __name__ == "__main__":
    unittest.main()
