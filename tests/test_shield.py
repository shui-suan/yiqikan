"""Desktop-local mpv shield and mixed-generation membership projections."""
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError, PROTO_VERSION, decode
from yqk.config import Config
from yqk.mpvipc import MpvError
from yqk.player_adapter import capabilities
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Server


class Local(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        b = self.b = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        b.entry, b.frame_ready, b.pos = 9, True, 20
        b.m.update(path="clip", duration=360, vid=1, volume=77.5)
        self.props = {**b.m, "playlist-pos": 0, "playlist/0/id": 9, "video-zoom": .125,
                      "panscan": 0, "contrast": 1, "saturation": 0, "gamma": 0, "brightness": 0}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        self.changes = []

        async def cmd(op, name, value, **opts):
            self.assertEqual(op, "set_property")
            self.assertIn(name, ("volume", "file-local-options/video-zoom"))
            self.changes.append((name, value))
            self.props[name.removeprefix("file-local-options/")] = value

        b.mpv.command = AsyncMock(side_effect=cmd)

    async def request(self, name="shield", **kw):
        return await self.b.command("control." + name, kw, "entry:desktop")

    async def toggle(self, enabled):
        result = await self.request(entry=9, enabled=enabled)
        self.assertEqual(result, {"entry": 9, "shield": enabled})
        self.assertIs(self.b.playback_state().get("shield", False), enabled)

    async def test_ramp_idempotent_and_restore(self):
        await self.toggle(True)
        self.assertAlmostEqual(self.props["volume"], 31)
        self.assertAlmostEqual(2 ** self.props["video-zoom"], .65)
        current = await self.request("video_view", entry=9)
        self.assertEqual(current["tuning"]["zoom"], .65)
        for name in ("volume", "file-local-options/video-zoom"):
            updates = [v for k, v in self.changes if k == name]
            self.assertGreater(len(updates), 1)
            self.assertEqual(updates, sorted(updates, reverse=True))
        count = len(self.changes)
        await self.toggle(True)
        self.assertEqual(count, len(self.changes))
        await self.toggle(False)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (77.5, .125))
        self.assertFalse(self.b.playback_tools.manual)

    async def test_smaller_and_muted(self):
        self.props.update({"video-zoom": -1., "mute": True})
        self.b.m["mute"] = True
        await self.toggle(True)
        await self.toggle(False)
        self.assertTrue(self.props["mute"])
        self.assertEqual(self.props["video-zoom"], -1.)
        self.assertTrue(all(name == "volume" for name, _ in self.changes))

    async def test_respect_manual_commands_including_same_volume(self):
        await self.toggle(True)
        await self.request("volume", value=31)
        await self.toggle(False)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (31, .125))
        await self.toggle(True)
        await self.request("video_view", entry=9, zoom=1.45)
        await self.toggle(False)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (31, math.log2(1.45)))
        await self.request("video_view", entry=9, reset=True)
        self.assertEqual(self.props["video-zoom"], .125)

    async def test_reset_under_shield_and_transient_native_read(self):
        await self.request("video_view", entry=9, zoom=1.4)
        await self.toggle(True)
        await self.request("video_view", entry=9, reset=True)
        self.assertAlmostEqual(2 ** self.props["video-zoom"], .65)
        self.props["playlist-pos"] = None
        await self.b.shield.clear()
        self.assertFalse(self.b.shield.active)
        self.assertEqual(self.props["volume"], 77.5)
        self.assertIn("video-zoom", self.b.shield.owned)
        self.props["playlist-pos"] = 0
        await self.b.shield.clear()
        self.assertEqual(self.props["video-zoom"], .125)
        self.assertFalse(self.b.shield.owned)

    async def test_external_mpv_edits_win(self):
        await self.toggle(True)
        self.props.update({"volume": 17, "video-zoom": 0})
        await self.toggle(False)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (17, 0))

    async def test_switch_and_late_close(self):
        await self.toggle(True)
        self.props.update({"playlist/0/id": 10, "video-zoom": -.1})
        await self.b._on_mpv(dict(event="start-file", playlist_entry_id=10))
        self.assertFalse(self.b.shield.active)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (77.5, -.1))
        with self.assertRaises(BridgeError):
            await self.request(entry=9, enabled=False)

    async def test_bad_commands_and_remote_engines(self):
        for player in ("vlc", "mpc-hc", "mpc-be"):
            self.assertFalse(capabilities(player)["shield"])
        self.assertTrue(self.b.capabilities["shield"])
        for payload in (dict(entry=9), dict(enabled=True), dict(entry=8, enabled=True),
                        dict(entry=9, enabled=1), dict(entry=9, enabled=True, value=30)):
            with self.assertRaises(BridgeError):
                await self.request(**payload)
        self.props["playlist/0/id"] = 10
        with self.assertRaises(BridgeError):
            await self.request(entry=9, enabled=True)
        self.assertFalse(self.changes)

    async def test_partial_failure_restores(self):
        cmd = self.b.mpv.command.side_effect

        async def fail_once(op, key, value, **opts):
            if key == "volume" and len(self.changes) >= 3:
                self.b.mpv.command.side_effect = cmd
                if after_write:
                    await cmd(op, key, value, **opts)
                raise MpvError("changed")
            await cmd(op, key, value, **opts)

        for after_write in (True, False):
            self.changes.clear()
            self.b.mpv.command.side_effect = fail_once
            with self.assertRaises(BridgeError):
                await self.request(entry=9, enabled=True)
            self.assertFalse(self.b.shield.active)
            self.assertFalse(self.b.shield.pending)
            self.assertEqual((self.props["volume"], self.props["video-zoom"]), (77.5, .125))

    async def test_reports_only_same_movie_and_disconnect(self):
        s = SyncPlugin()
        await s.on_enable(Mock(bridge=self.b, data_dir=self.b.store.dir))
        s._desktop = s.joined = s.synced = True
        s.net = Mock(connected=True)
        s.items = [dict(kind="url", id=8, uri="https://example.org/movie")]
        s.current = s.loaded_item = 8
        await self.toggle(True)
        s._room_features({"presence": True})
        s._report(20)
        self.assertNotIn("shield", s.net.send.call_args.args[0])
        s._room_features({"presence": True, "shield": True})
        s._report(20)
        packet = s.net.send.call_args.args[0]
        self.assertIs(packet["shield"], True)
        self.assertFalse({"zoom", "volume", "entry"} & packet.keys())
        s.private = True
        s._report(20)
        self.assertNotIn("shield", s.net.send.call_args.args[0])
        await s._on_net_status("disconnected", "")
        self.assertFalse(self.b.shield.active)
        self.assertEqual((self.props["volume"], self.props["video-zoom"]), (77.5, .125))


class Members(unittest.TestCase):
    def join(self, name, **features):
        c = Conn(None, Mock())
        msg = dict(name=name, sid=name + "_SID", room="film", v=PROTO_VERSION, **features)
        self.assertTrue(self.server._accept_hello(c, msg, "nonce"))
        return c.member

    def setUp(self):
        self.server = Server()
        self.a = self.join("a", presence=True, shield=True)
        self.room = self.a.room
        self.room.items = [dict(id=1, kind="url", uri="https://example.org")]
        self.room.current = 1

    def report(self, member, **kw):
        data = dict(item=1, rev=self.room.rev, shield=True)
        self.server._on_report(member, {**data, **kw})

    def test_legacy_projection_and_clear(self):
        self.report(self.a)
        for name, flags in (("v16", {}), ("v17", dict(presence=True)),
                            ("v18", dict(presence=True, shield=False)),
                            ("v19", dict(presence=True, shield=True))):
            viewer = self.join(name, **flags)
            messages = {}
            while not viewer.conn.queue.empty():
                packet = decode(viewer.conn.queue.get_nowait())
                messages[packet["t"]] = packet
            for kind in ("room", "members"):
                row = next(row for row in messages[kind]["members"] if row["name"] == "a")
                self.assertEqual("shield" in row, name == "v19")
                self.assertEqual("activity" in row, name != "v16")
            self.report(viewer)
            self.assertEqual("shield" in viewer.public(), name == "v19")
        self.assertTrue(self.a.public()["shield"])
        self.a.clear_playback()
        self.assertNotIn("shield", self.a.public())

    def test_members_cannot_set_values_or_follow_another_video(self):
        for args in (dict(item=2), dict(missing=1), dict(loading=1), dict(view="away"),
                     dict(shield=1), dict(shield="yes"), dict(shield=False)):
            self.report(self.a, **args)
            self.assertNotIn("shield", self.a.public())


if __name__ == "__main__":
    unittest.main()
