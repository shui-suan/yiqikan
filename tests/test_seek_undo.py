"""A single use return point, local by default and revision guarded when shared."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.config import Config
from yqk.common import BridgeError
from yqk.server import Member, Room, Server

DESKTOP = "entry:desktop"


class Undo(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Bridge("yiqikan-desktop-temp", Config({}), data_dir=tmp.name)
        b.frame_ready, b.entry, b.pos = True, 3, 7.321
        b.m.update(path="local", duration=240)
        self.mpv = {"playlist-pos": 0, "playlist/0/id": 3, "path": "local",
                    "seekable": True, "time-pos": 7.456}
        b.mpv.get = AsyncMock(side_effect=self.mpv.get)
        b.mpv.command = AsyncMock()

    async def request(self, method, **args):
        return await self.b.command("control." + method, dict(entry=3, **args), DESKTOP)

    async def denied(self, code, method, **args):
        with self.assertRaises(BridgeError) as err:
            await self.request(method, **args)
        self.assertEqual(err.exception.code, code)

    async def test_exact_skip_and_one_shot_undo(self):
        data = await self.request("skip_intro")
        self.assertEqual(data["scope"], "personal")
        token = data["undo"]["undo_id"]
        self.b.mpv.command.assert_awaited_once_with("seek", 97.456, "absolute+exact", timeout=1.5)
        self.assertNotIn(token, str(self.b.snapshot()))
        await self.request("undo_seek", undo_id=token)
        self.b.mpv.command.assert_awaited_with("seek", 7.456, "absolute+exact", timeout=1.5)
        await self.denied("STALE_SEEK", "undo_seek", undo_id=token)
        self.assertIsNone((await self.request("seek_state"))["undo"])

    async def test_existing_seek_reply_unchanged_and_superseded(self):
        first = (await self.request("skip_intro", seconds=14))["undo"]
        self.assertEqual(await self.request("seek", pos=150), {})
        second = (await self.request("seek_state"))["undo"]
        await self.denied("STALE_SEEK", "undo_seek", undo_id=first["undo_id"])
        await self.request("undo_seek", undo_id=second["undo_id"])
        self.b.mpv.command.assert_awaited_with("seek", 7.321, "absolute+exact", timeout=1.5)

    async def test_expiry_live_stale_and_unknown_duration(self):
        with patch("yqk.seek_undo.now", return_value=80):
            ticket = (await self.request("skip_intro"))["undo"]
        with patch("yqk.seek_undo.now", return_value=90):
            await self.denied("STALE_SEEK", "undo_seek", undo_id=ticket["undo_id"])
        self.b.mpv.command.reset_mock()
        self.b.m["duration"] = None
        await self.denied("BAD_REQUEST", "skip_intro")
        self.b.live_window.live = True
        await self.denied("LIVE_STREAM", "skip_intro")
        self.b.entry += 1
        await self.denied("STALE_MEDIA", "undo_seek", undo_id=ticket["undo_id"])
        self.b.mpv.command.assert_not_awaited()

    async def test_typed_args_and_no_fallback_between_scopes(self):
        for delta in [0, -1, 601, False, 235, "90", float("nan"), float("inf")]:
            await self.denied("BAD_REQUEST", "skip_intro", seconds=delta)
        await self.denied("BAD_REQUEST", "skip_intro", pos=9)
        await self.denied("STALE_ROOM", "skip_intro", scope="room")
        await self.denied("STALE_ROOM", "skip_intro", room_session="lost")
        self.mpv["seekable"] = False
        await self.denied("NOT_SEEKABLE", "skip_intro")
        self.mpv.update({"seekable": True, "playlist/0/id": 41})
        await self.denied("STALE_MEDIA", "skip_intro")
        self.b.mpv.command.assert_not_awaited()

    async def test_diagnostics_nitro_and_undo_are_desktop_only(self):
        sync = self.b.plugins["sync"] = Mock()
        for origin in ("plugin:sync", "entry:host", "entry:browser", "entry:mpv"):
            for action in ("room.diagnostics", "nitro", "diagnostics", "room.nitro"):
                with self.assertRaises(BridgeError) as err:
                    await self.b.command("plugin.call", dict(plugin_id="sync", action=action), origin)
                self.assertEqual(err.exception.code, "FORBIDDEN")
            for op in ("skip_intro", "undo_seek", "seek_state"):
                with self.assertRaises(BridgeError) as err:
                    await self.b.command("control."+op, {"entry": 3}, origin)
                self.assertEqual(err.exception.code, "FORBIDDEN")
        sync.on_call.assert_not_called()
        self.b.mpv.command.assert_not_awaited()

    async def test_old_server_and_reconnect_never_assume_new_capability(self):
        r = self.b.plugins["sync"] = Mock()
        r.pending_ctl = (10, 1000, 90)
        r.seek_undo = False
        self.b.seek_undo.record_room(r)
        self.assertIsNone(self.b.seek_undo.state())
        r.seek_undo, r.my_name, r.rs = True, "A", {"rev": 10, "by": "B"}
        with patch("yqk.seek_undo.now", return_value=100):
            self.b.seek_undo.record_room(r)
            state = self.b.seek_undo.state()
            self.assertTrue(state["pending"])
            await self.denied("BUSY", "undo_seek", undo_id=state["undo_id"])
            r._room_session = "new"
            r.rs, r.pending_ctl = {"rev":11,"by":"A"}, None
            await self.denied("STALE_SEEK", "undo_seek", undo_id=state["undo_id"])
        r._send_ctl.assert_not_called()


class Shared(unittest.TestCase):
    def setUp(self):
        self.s, self.r = Server(), Room("test")
        self.r.current, self.r.rev, self.r.pos = 1, 3, 12.45
        self.a, self.b = Member(Mock(), "A", "a"), Member(Mock(), "B", "b")
        for m in [self.a, self.b]:
            m.room = self.r
            self.r.members[m.name] = m
        self.r.owner = self.a
        self.send(self.a, "seek", 3, 126)

    def send(self, member, action, rev, pos=500, t=100, **more):
        with patch("yqk.server.now", return_value=t):
            self.s._on_ctl(member, dict(op=action, item=1, pos=pos, rev=rev, **more))

    def test_only_own_one_time_public_clock_not_client_argument(self):
        self.send(self.b, "undo_seek", 4)
        self.send(self.a, "undo_seek", 4, delta=60)
        self.assertEqual(self.r.pos, 126)
        self.send(self.a, "undo_seek", 4)
        self.assertEqual(self.r.pos, 12.45)
        self.send(self.a, "undo_seek", 5)
        self.assertEqual(self.r.rev, 5)
        self.assertEqual(self.r.pos, 12.45)

    def test_clock_expiry_and_intervening_friend_seek(self):
        self.send(self.a, "undo_seek", 4, t=110)
        self.assertEqual(self.r.pos, 126)
        self.send(self.b, "seek", 4, 48, t=111)
        self.send(self.a, "undo_seek", 4, t=111)
        self.send(self.a, "undo_seek", 5, t=111)
        self.assertEqual((self.r.rev, self.r.pos), (5, 48))
        self.r.control_mode = "host"
        self.send(self.b, "undo_seek", 5, t=111)
        self.assertEqual((self.r.rev, self.r.pos), (5, 48))


if __name__ == "__main__":
    unittest.main()
