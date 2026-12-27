"""Local health snapshots expose no identities, addresses or untrusted strings."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.netclient import NetClient
from yqk.plugins.sync import SyncPlugin

SECRET = "https://private.invalid/path?token=Secret 198.51.100.2:32847 YQK4-lan D:\\私有\\file.mp4"


class Diagnostics(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.t = 900.
        for mod in ("plugins.sync", "netclient", "diagnostics"):
            p = patch(f"yqk.{mod}.now", new=lambda: self.t)
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        ctx = Mock()
        ctx.bridge, ctx.data_dir = self.b, tmp.name
        self.s = s = SyncPlugin()
        self.b.plugins["sync"] = s
        self.b.mpv.set = AsyncMock(return_value=True)
        self.b.mpv.command = AsyncMock()
        self.b.mpv.get = AsyncMock(return_value=10.)
        self.b.m = dict(speed=1., pause=False, duration=100., path=SECRET)
        await s.on_enable(ctx)
        s.net = NetClient(SECRET, 32847, SECRET, SECRET, SECRET, SECRET, None, None)
        s.net.connected = s.joined = True
        s.net.writer = Mock()
        s.my_name = s.owner = s._room_session = s.last_error = s._invitation = s.room_name = SECRET
        s.items = [dict(id=9, kind="file", name=SECRET)]
        s.members = {SECRET: dict(name=SECRET)}
        s.current = s.loaded_item = 9
        s._take_state(dict(pos=20, paused=False, at=self.t, rev=3))
        self.ctx = ctx

    async def inspect(self, origin="entry:desktop", action="room.diagnostics", **args):
        return await self.b.command("plugin.call", dict(plugin_id="sync", action=action, args=args), origin)

    async def test_desktop_only_and_no_unsolicited_text(self):
        for action in ("room.diagnostics", "diagnostics"):
            for origin in ("entry:browser", "entry:panel", "lua"):
                with self.assertRaises(BridgeError) as caught:
                    await self.inspect(origin, action, export=True)
                self.assertEqual(caught.exception.code, "FORBIDDEN")
        for params in (dict(export=1), dict(path=SECRET), dict(export="true"),dict(message=SECRET)):
            with self.assertRaises(BridgeError) as caught:
                await self.inspect(**params)
            self.assertEqual(caught.exception.code, "BAD_REQUEST")
        with self.assertRaises(BridgeError) as caught:
            await self.inspect(room_session="old")
        self.assertEqual(caught.exception.code, "STALE_ROOM")
        snapshot = await self.inspect()
        self.assertNotIn("text", snapshot)
        self.assertEqual(snapshot["advice_code"], "sampling")
        self.assertEqual(snapshot["samples"], 0)
        self.assertIsNone(snapshot["rtt_ms"])
        self.assertIsNone(snapshot["jitter_ms"])
        self.assertIsNone(snapshot["clock_offset_ms"])
        self.b.mpv.path = "standalone"
        with self.assertRaises(BridgeError):
            await self.inspect()
        self.ctx.emit_plugin_event.assert_not_called()

    async def test_last_twelve_rtts_and_redacted_summary(self):
        for dt in [.01, .02] + [.2, .3]*6:
            self.s.net._on_pong(dict(c=self.t-dt, s=self.t-dt/2+1.234))
        r = await self.inspect(export=True)
        self.assertEqual((r["rtt_ms"],r["jitter_ms"],r["samples"],r["clock_offset_ms"]), (300,100,12,1234))
        self.assertEqual(r["advice_code"], "jitter")
        self.assertEqual(set(r), set("v status samples rtt_ms jitter_ms clock_offset_ms clock_age_ms "
                                     "buffering stalls corrections seek_corrections rate_corrections "
                                     "reconnects advice_code advice text".split()))
        for word in ("Secret", "198.51", "32847", "private", "YQK4", "D:", "https", "token", "私有", "file.mp4"):
            self.assertNotIn(word, json.dumps(r,ensure_ascii=False))
        self.assertEqual(r["status"], "connected")
        self.assertEqual(r["clock_age_ms"], 0)
        self.ctx.emit_plugin_event.assert_not_called()
        self.s.net.writer.write.assert_not_called()
        self.b.mpv.command.assert_not_called()

    async def test_local_corrections_not_room_actions_and_no_private_cache(self):
        s = self.s
        await s._apply_desktop("sync", 19)
        await s._apply_desktop("sync", 10)
        s.m["paused-for-cache"] = True
        await s._on_prop("paused-for-cache", True, False)
        active = await self.inspect(export=True)
        self.assertEqual((active["corrections"],active["rate_corrections"],active["seek_corrections"]),
                         (2, 1, 1))
        self.assertEqual(active["stalls"], 1)
        self.assertTrue(active["buffering"])
        self.assertEqual(active["advice_code"], "buffering")
        await s._apply_desktop("seek")
        s.private = True
        await s._on_prop("paused-for-cache", True, False)
        private = await self.inspect()
        self.assertFalse(private["buffering"])
        self.assertEqual(private["stalls"], 1)
        self.assertEqual(private["corrections"], 2)
        self.t += 6.
        self.assertEqual((await self.inspect())["advice_code"], "stale")

    async def test_reset_timing_on_drop_and_counts_on_leave(self):
        s = self.s
        s.net._on_pong(dict(c=self.t-.25, s=self.t))
        s._diagnostics.stalls = 2
        s.entered = True
        s.net.connected = False
        await s._on_net_status("disconnected", SECRET)
        stale = await self.inspect()
        self.assertEqual(stale["status"], "reconnecting")
        self.assertEqual(stale["samples"], 0)
        self.assertIsNone(stale["rtt_ms"])
        self.assertIsNone(stale["clock_age_ms"])
        self.assertEqual(stale["stalls"], 2)
        self.b.release_open = AsyncMock()
        await s._disconnect(quiet=True)
        closed = await self.inspect(export=True)
        self.assertEqual(closed["status"], "offline")
        self.assertEqual(closed["stalls"], 0)
        self.assertNotIn("Secret", closed["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
