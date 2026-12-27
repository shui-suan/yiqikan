"""Sleep controls on a fake player. Network isolation is tested with real peers."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.sleep_timer import GAIN, SESSION, SleepTimer

LOCAL = "entry:desktop"


class Sleep(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.b = b = Bridge("yiqikan-desktop-sleep", Config({}), data_dir=folder.name)
        self.timer = b.sleep_timer
        self.addCleanup(self.timer.close)
        b.entry, b.frame_ready = 9, True
        b.m.update(path="private", duration=50, pause=False)
        b.queue = asyncio.Queue()
        b.emit_entry, b.emit, b.toast = Mock(), AsyncMock(), Mock()
        self.props = {GAIN: -3.5, "volume": 45, "mute": False, "pause": False}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        b.mpv.set = AsyncMock(side_effect=self.write)
        self.clock = 101.0
        time = patch("yqk.sleep_timer.now", side_effect=lambda: self.clock)
        time.start()
        self.addCleanup(time.stop)

    def write(self, name, value):
        self.props[name] = value
        return True

    async def req(self, action="set", **args):
        return await self.b.command("sleep." + action, args, LOCAL)

    async def advance(self, n):
        self.clock += n
        self.timer._handle.cancel()
        await self.timer._pulse(self.timer.rev)

    async def test_permissions_and_validation_before_replacing(self):
        b = self.b
        saved = await self.req(mode="countdown", seconds=70)
        self.assertEqual(saved["fade_seconds"], 15)
        self.assertEqual(saved, (await b.command("hello", {}, LOCAL))["snapshot"]["sleep"])
        with self.assertRaises(BridgeError):
            await b.command("sleep.cancel", {}, "entry:browser")
        for payload in ({"mode":"other"}, {"mode":"episode", "entry":True}, {"mode":"episode", "entry":10},
                        {"mode":"episode", "entry":9, "seconds":1}, {"mode":"countdown", "seconds":86401},
                        {"mode":"countdown", "seconds":0}, {"mode":"countdown", "seconds":2.2},
                        {"mode":"countdown", "seconds":True}, {"mode":"countdown", "seconds":4, "fade_seconds":5},
                        {"mode":"countdown", "seconds":70, "fade_seconds":61},
                        {"mode":"countdown", "seconds":6, "fade_seconds":False},
                        {"mode":"countdown", "seconds":6, "scope":"room"}):
            with self.assertRaises(BridgeError):
                await self.req(**payload)
        for invalid in (saved["rev"] - 1, True):
            with self.assertRaisesRegex(BridgeError, "定时设置已变化"):
                await self.req("cancel", rev=invalid)
        self.assertEqual(saved, await self.req("get"))
        self.assertNotIn("private", str(b.emit_entry.call_args_list))
        b.mpv.path = "standalone"
        with self.assertRaises(BridgeError):
            await self.req("get")

    async def test_no_idle_job_or_idle_poll(self):
        self.assertFalse((await self.req("get"))["active"])
        self.assertIsNone(self.timer._handle)
        await self.req(mode="episode", entry=9)
        self.assertIsNone(self.timer._handle)
        self.b.mpv.get.assert_not_awaited()
        self.b.mpv.set.assert_not_awaited()
        self.timer.media_changed(10)  # only an automatic recovery rebinds
        self.assertTrue(self.timer.for_entry(10))
        self.timer.media_changed()
        self.assertFalse(self.timer.active)

    async def test_fade_respects_manual_volume_and_mute(self):
        await self.req(mode="countdown", seconds=10, fade_seconds=4)
        await self.advance(4)
        self.b.mpv.set.assert_not_awaited()
        await self.advance(4)
        self.assertAlmostEqual(self.props[GAIN], -15.5)
        self.props.update(volume=64, mute=True)
        await self.advance(1.5)
        self.assertLess(self.props[GAIN], -35)
        await self.advance(.5)
        self.assertTrue(self.props["pause"])
        self.assertEqual((self.props[GAIN], self.props["volume"], self.props["mute"]), (-3.5, 64, True))
        self.assertIsNone(self.props[SESSION])
        self.assertFalse(self.timer.active)
        self.b.emit.assert_awaited_once_with("media.sleep", {})
        self.assertEqual(self.b.emit_entry.call_args.args, ("sleep.updated", await self.req("get")))

    async def test_manual_gain_change_wins(self):
        await self.req(mode="countdown", seconds=10)
        await self.advance(4)
        self.props[GAIN] = -9
        await self.advance(1)
        await self.advance(5)
        self.assertEqual(self.props[GAIN], -9)
        self.assertTrue(self.props["pause"])

    async def test_cancel_or_replace_drops_stale_callback(self):
        old = await self.req(mode="countdown", seconds=12)
        await self.advance(8)
        self.assertLess(self.props[GAIN], -4)
        await self.req(mode="episode", entry=9, rev=old["rev"])
        self.clock += 15
        await self.timer._pulse(old["rev"])
        self.assertTrue(self.timer.for_entry(9))
        self.assertFalse(self.props["pause"])
        self.assertEqual(self.props[GAIN], -3.5)
        await self.req("cancel")
        await self.req(mode="countdown", seconds=3)
        await self.advance(2)
        await self.req("cancel")
        self.assertEqual(self.props[GAIN], -3.5)
        self.assertIsNone(self.timer._handle)

    async def test_transient_write_failure_retried_and_custom_gain_floor_respected(self):
        self.props["volume-gain-min"] = -15.
        await self.req(mode="countdown", seconds=7)
        await self.advance(6)
        self.assertEqual(self.props[GAIN], -15.)
        refuse = {"pause", GAIN}

        def transient(prop, value):
            if prop in refuse:
                refuse.remove(prop)
                return False
            return self.write(prop, value)

        self.b.mpv.set.side_effect = transient
        await self.advance(2)
        self.assertTrue(self.props["pause"])
        self.assertEqual(self.props[GAIN], -3.5)
        self.assertIsNone(self.props[SESSION])

    async def test_old_player_degrades_to_pause(self):
        self.props.pop(GAIN)
        await self.req(mode="countdown", seconds=8)
        await self.advance(6)
        await self.advance(2)
        self.b.mpv.set.assert_awaited_once_with("pause", True)
        self.assertTrue(self.props["pause"])

    async def test_interrupted_gain_and_foreign_changes(self):
        await self.req(mode="countdown", seconds=5)
        await self.advance(4)
        self.timer.close()
        await SleepTimer(self.b).recover()
        self.assertEqual(self.props[GAIN], -3.5)
        for record in (None, ["bad"], [True, 0, -10], [float("nan"), -1, -10], [80, 0, -10],
                       [12, -6, -74], [-3, -7, -16]):
            self.props.update({GAIN:-10, SESSION:record})
            await SleepTimer(self.b).recover()
            self.assertEqual(self.props[GAIN], -10)

    async def test_episode_stops_before_eof_observers_and_cannot_step(self):
        b = self.b
        b.item_id = "current"
        b._step, b.store.update = AsyncMock(), Mock()
        await self.req(mode="episode", entry=9)
        await b._on_mpv({"event":"property-change", "name":"eof-reached", "data":True})
        await b._on_mpv({"event":"property-change", "name":"eof-reached", "data":True})
        self.assertEqual(b.emit.await_args_list[0].args, ("media.sleep", {}))
        b._step.assert_not_awaited()
        b.store.update.assert_called_once_with("current", start_pos=0.)
        self.assertFalse(self.timer.active)
        self.assertTrue(self.props["pause"])

    async def test_episode_change_or_live_never_stops_new_film(self):
        b = self.b
        b.live_window.live = True
        with self.assertRaises(BridgeError):
            await self.req(mode="episode", entry=9)
        b.live_window.live = False
        await self.req(mode="episode", entry=9)
        await b._on_mpv({"event":"start-file", "playlist_entry_id":10})
        self.assertFalse(self.timer.active)
        await b._on_mpv({"event":"end-file", "playlist_entry_id":9, "reason":"eof"})
        self.assertFalse(self.props["pause"])

    async def test_explicit_next_shortlink_beats_old_episode_end(self):
        b = self.b
        await self.req(mode="episode", entry=9)
        b._short_open = pending = asyncio.get_running_loop().create_future()
        await b._on_mpv({"event":"property-change", "name":"eof-reached", "data":True})
        self.assertFalse(self.timer.active)
        self.assertFalse(pending.done())
        self.assertFalse(self.props["pause"])
        pending.cancel()

    async def test_countdown_spans_episode_change_and_cancels_late_open(self):
        b = self.b
        await self.req(mode="countdown", seconds=4, fade_seconds=0)
        await b._on_mpv({"event":"start-file", "playlist_entry_id":10})
        b._short_open = pending = asyncio.get_running_loop().create_future()
        b.loading = {"target": "test"}
        await self.advance(5)
        self.assertTrue(b.loading["pause_on_load"])
        self.assertTrue(self.props["pause"])
        self.assertIsInstance(pending.result(), BridgeError)
        self.assertFalse(self.timer.active)


if __name__ == "__main__":
    unittest.main()
