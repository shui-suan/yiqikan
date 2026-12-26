"""Long press for a temporary speed (control.boost) while in a room. Run with python -B tests/test_hold.py."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.live import LiveWindow
from yqk.common import BridgeError, now
from yqk.plugins.sync import SyncPlugin


class HoldTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        s = self.sync = SyncPlugin()
        s._init_catchup()
        s.net = SimpleNamespace(connected=True, send=Mock())
        s.joined = True
        s.private = False
        s.current = 8
        s.privacy = "raw"
        s.items = [{"id": 8, "name": "movie.mkv", "kind": "file", "size": 50}]
        s.m = {"path": "movie.mkv", "file-size": 50, "pause": False, "duration": 300, "speed": 1.0}
        s.rs = {"rev": 5, "paused": False, "pos": 105.0, "at_local": now()}
        s._room_clock_at = now()
        s.bridge = SimpleNamespace(entry=2, loading=None)
        s.loading = s.user_seeking = s.pending_untrusted = None
        s.loaded_item = 8
        s.slowing = s.synced = s.after_load = s.ready = False
        s.user_speed = 1.0
        s.expect_speed = None
        s.mpv = SimpleNamespace(get=AsyncMock(return_value=105.0), set=AsyncMock(return_value=True))
        s.ctx = SimpleNamespace(post=Mock(), toast=Mock())
        s._changed = Mock()
        s.get_ui_state = lambda: {"private": s.private, "catchup": s._review}
        self.addAsyncCleanup(s._end_chase)

    async def hold(self, rate):
        return await self.sync.on_intercept_command("control.boost", {"rate": rate}, None)

    async def test_hold_leaves_the_room_quietly(self):
        s = self.sync
        self.assertTrue(await self.hold(2))
        self.assertTrue(s.private, "watching alone from now on")
        self.assertIsNone(s.loaded_item)
        s.mpv.set.assert_called_with("speed", 2)
        self.assertEqual(s.expect_speed, 2, "not taken for a speed the user chose")
        s.net.send.assert_not_called()        # nobody else slows down or speeds up
        self.assertTrue(await self.hold(None))
        s.mpv.set.assert_called_with("speed", 1.0)
        self.assertTrue(s.private, "after letting go the user decides when to go back")
        self.assertIsNone(s._hold)

    async def test_second_press_keeps_the_original_speed(self):
        s = self.sync
        s.m["speed"] = 1.25
        await self.hold(2)
        s.m["speed"] = 2
        await self.hold(0.5)
        await self.hold(None)
        s.mpv.set.assert_called_with("speed", 1.25)

    async def test_outside_the_room_the_bridge_does_it(self):
        s = self.sync
        s.joined = False
        self.assertFalse(await self.hold(2))
        self.assertFalse(await self.hold(None))
        s.mpv.set.assert_not_called()

    async def test_bad_rate_and_loading(self):
        s = self.sync
        with self.assertRaises(BridgeError):
            await self.hold(10)
        s.loading = {"id": 8}
        with self.assertRaises(BridgeError):
            await self.hold(2)
        self.assertFalse(s.private)

    async def test_catchup_waits_while_held(self):
        s = self.sync
        s.private = True
        s.mpv.get.return_value = 95.0
        await s._do_catchup({"id": "8"})
        ch = s._chase
        chase_rate = ch.rate
        s.m["speed"] = chase_rate
        await self.hold(2)
        s.mpv.set.reset_mock()
        ch.timer.cancel()
        s.mpv.get.return_value = 104.9      # the room is within reach, but the key is still held
        await s._chase_step(ch)
        s.mpv.set.assert_not_called()
        self.assertTrue(s.private and s._chase is ch)
        await self.hold(None)
        s.mpv.set.assert_called_with("speed", 1.0)
        self.assertFalse(s.private, "release within tolerance rejoins immediately")
        self.assertIsNone(s._chase)
        s.mpv.set.reset_mock()
        await s._chase_step(ch)
        s.mpv.set.assert_not_called()

    async def test_cancel_while_held_never_restores_the_chase_rate(self):
        s = self.sync
        s.private = True
        s.mpv.get.return_value = 95
        await s._do_catchup({"id": "8"})
        s.m["speed"] = s._chase.rate
        await self.hold(2)
        await s._do_cancel_catchup({})
        await self.hold(None)
        s.mpv.set.assert_called_with("speed", 1.0)
        self.assertIsNone(s._chase)

    async def test_hand_picked_speed_cancels_release(self):
        s = self.sync
        await self.hold(2)
        await s.on_intercept_command("control.rate", {"rate": 1.75}, None)
        s.mpv.set.reset_mock()
        await self.hold(None)
        s.mpv.set.assert_not_called()

    async def test_no_slow_correction_leaks_into_private_speed(self):
        s = self.sync
        s.slowing, s.m["speed"] = True, 0.95
        await self.hold(2)
        await self.hold(None)
        s.mpv.set.assert_called_with("speed", 1.0)

    async def test_lost_connection_releases_hold(self):
        s = self.sync
        s.lua = Mock()
        s._was_connected = False
        await self.hold(2)
        await s._on_net_status("disconnected", "")
        self.assertIsNone(s._hold)
        s.mpv.set.assert_called_with("speed", 1)

    async def test_replan_on_key_up_and_ignore_old_timer(self):
        s = self.sync
        s.private = True
        s.mpv.get.return_value = 95
        await s._do_catchup({"id": "8"})
        old = s._chase
        await self.hold(0.5)
        self.assertTrue(s._review["suspended"])
        s.mpv.get.return_value = 100
        await self.hold(None)
        self.assertIsNot(s._chase, old)
        self.assertFalse(s._review["suspended"])
        s.mpv.set.assert_called_with("speed", 1.25)
        self.assertTrue(old.timer.cancelled())
        s.mpv.set.reset_mock()
        await s._chase_step(old)
        s.mpv.set.assert_not_called()

    async def test_failed_hold_does_not_leave_shared_clock(self):
        s = self.sync
        s.mpv.set.return_value = False
        with self.assertRaises(BridgeError):
            await self.hold(2)
        self.assertFalse(s.private)
        self.assertIsNone(s._hold)

    async def test_exceeded_target_stays_private(self):
        s = self.sync
        s.private = True
        s.mpv.get.return_value = 95
        await s._do_catchup({"id": "8"})
        await self.hold(2)
        s.mpv.get.return_value = 109
        await self.hold(None)
        self.assertTrue(s.private)
        self.assertIsNone(s._chase)
        s.mpv.set.assert_called_with("speed", 1.0)

    async def test_bridge_does_not_bypass_room_rejection(self):
        s = self.sync
        bridge = Bridge.__new__(Bridge)
        bridge.live_window = LiveWindow()
        bridge.plugins = {"sync": s}
        bridge._control = AsyncMock()
        s.loading = {"id": 8}
        with self.assertRaises(BridgeError) as exc:
            await bridge.command("control.boost", {"rate": 2}, None)
        self.assertEqual(exc.exception.code, "BUSY")
        s.loading = None
        for rate in (2, None):
            reply = await bridge.command("control.boost", {"rate": rate}, None)
            self.assertEqual(reply, {"boost": rate is not None})
        bridge._control.assert_not_called()

    async def test_room_events_end_the_hold(self):
        s = self.sync
        await self.hold(2)
        await s._release_hold()
        s.mpv.set.assert_called_with("speed", 1.0)
        self.assertIsNone(s._hold)


if __name__ == "__main__":
    unittest.main()
