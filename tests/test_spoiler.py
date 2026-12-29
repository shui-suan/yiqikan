"""Bounded in-memory spoilers, local playback alignment and protocol-1 privacy."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import spoiler
from yqk.bridge import Bridge
from yqk.common import BridgeError, PROTO_VERSION, decode
from yqk.config import Config
from yqk.control import ControlServer
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Server


SECRET = "猜他是船长"
ITEM = dict(kind="url", id=5, uri="https://example.org/movie")
ID = "1234567890abcdef"


class Wire(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.a = self.join("a")
        self.room = self.a.room
        self.room.items = [ITEM]
        self.server._set_current(self.room, 5, "a")
        self.msg = dict(t="spoiler", item=5, at=16, rev=self.room.rev, text=SECRET)

    def join(self, name, flag=True):
        c = Conn(None, Mock())
        msg = dict(name=name, sid=name + "_SID", room="room", v=PROTO_VERSION, spoiler=flag)
        self.assertTrue(self.server._accept_hello(c, msg, "nonce"))
        return c.member

    def drain(self, m):
        out = []
        while not m.conn.queue.empty():
            out.append(decode(m.conn.queue.get_nowait()))
        return out

    def test_subscription_and_no_backlog(self):
        b, old = self.join("b"), self.join("old", False)
        for member in (self.a, b, old):
            snap = next(p for p in self.drain(member) if p["t"] == "room")
            self.assertEqual("spoiler" in snap, member is not old)
        self.server._on_spoiler(old, self.msg)
        self.server._on_spoiler(self.a, self.msg)
        one, two = self.drain(self.a), self.drain(b)
        self.assertEqual(one, two)
        self.assertEqual(len(one), 1)
        event = one[0]
        self.assertRegex(event.pop("id"), "^[0-9a-f]{16}$")
        self.assertEqual(event, dict(t="spoiler", item=5, by="a", at=16, text=SECRET))
        self.assertFalse(self.drain(old))
        self.assertNotIn(SECRET, str(self.drain(self.join("late"))))
        for prefix in (" /Spoiler +20s ", "／spoiler end ", "\ufeff/spoiler end "):
            self.server._on_chat(self.a, {"text": prefix + SECRET})
        self.assertNotIn(SECRET, str(self.drain(old)))
        self.assertNotIn(SECRET, str(self.drain(b)))

    def test_validation_identity_and_rate(self):
        b = self.join("b")
        self.drain(b)
        for change in (dict(item=True), dict(item=6), dict(rev=0), dict(by="b"),
                       dict(at=True), dict(at=-4), dict(at=float("nan")), dict(at=1e9),
                       dict(text=""), dict(text="<b>"), dict(text=SECRET, extra="1")):
            self.server._on_spoiler(self.a, dict(self.msg, **change))
        self.room.live = True
        self.server._on_spoiler(self.a, self.msg)
        self.room.live = False
        self.a.report = dict(item=5, view=True)
        self.server._on_spoiler(self.a, self.msg)
        self.a.report = None
        self.assertFalse(self.drain(b))
        for _ in range(4):
            self.server._on_spoiler(self.a, self.msg)
        self.assertEqual(len(self.drain(b)), 3)

    def test_bounded_gate(self):
        def send(data):
            self.room.spoilers.rate.tokens = self.a.spoilers.tokens = 1
            return self.room.spoilers.publish(self.a, data)
        for _ in range(30):
            send(self.msg)
        with self.assertRaisesRegex(BridgeError, "30"):
            send(self.msg)
        self.room.pos = 16
        send(dict(self.msg, at=None))
        self.assertEqual(self.room.spoilers.pending, [None])
        self.server._set_current(self.room, None, "a")
        self.assertFalse(self.room.spoilers.pending)

    def test_sanitizer(self):
        self.assertTrue(spoiler.safe("你" * 120))
        self.assertTrue(spoiler.safe("小橘看到灯塔了！"))
        for text in ([], 3, None, "", " ", "字" * 121, "\n换行", "一\r二", "字\u202e符", "字\u2028符",
                     "有<标记>", "https：／／example.org", r"C:\fake.mkv", "token secret", "密码",
                     "邀请码", "127.0.0.1", "Alice@example.org", "1234567890", "[a](b)", "a\ud800b"):
            self.assertFalse(spoiler.safe(text))

    def test_only_authenticated_desktop_windows(self):
        srv = ControlServer(None)
        srv.sessions = [Mock(topics={"plugins"}, desktop=flag) for flag in (True, True, False)]
        srv.broadcast("plugin.event", dict(plugin_id="sync", name="room.spoiler", data={"text": SECRET}))
        self.assertEqual([s.event.call_count for s in srv.sessions], [1, 1, 0])


class Local(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        b = self.b = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        b.entry, b.frame_ready, b.pos = 7, True, 10.
        b.m.update(path=ITEM["uri"], vid=1, duration=300)
        b.mpv.get = AsyncMock(return_value=10.)
        s = self.s = SyncPlugin()
        await s.on_enable(Mock(bridge=b, data_dir=tmp.name))
        s._desktop = s.joined = s.synced = True
        s.net = Mock(connected=True)
        s.items, s.current, s.loaded_item = [ITEM], 5, 5
        s._room_session = "session"
        s.members = {"a": {}, "b": {}}
        s._room_features({"spoiler": True})
        s.rs.update(pos=90, rev=3, paused=True)
        self.msg = dict(t="spoiler", item=5, at=16, by="a", text=SECRET, id=ID)

    def command(self, op, **args):
        data = {**dict(room_session="session", room_item_id="5", op=op), **args}
        return self.s.on_call("room.spoiler", data)

    def events(self):
        return [c.args[1] for c in self.s.ctx.emit_plugin_event.call_args_list if c.args[0] == "room.spoiler"]

    async def test_send_and_no_chat_fallback(self):
        self.s.source_offset = 4
        for condition, at in ((dict(after=13), 19), (dict(at=41), 41), (dict(end=True), None)):
            self.assertEqual(await self.command("send", text=SECRET, **condition), dict(sent=True))
            self.s.net.send.assert_called_with(dict(t="spoiler", item=5, at=at, text=SECRET, rev=3))
        with self.assertRaises(BridgeError):
            await self.command("send", text=SECRET, at=7)
        self.s.net.send.reset_mock()
        self.s._room_features({})
        with self.assertRaises(BridgeError):
            await self.command("send", text=SECRET, at=7)
        with self.assertRaises(BridgeError):
            await self.s.on_call("room.chat", {"text": "/spoiler end " + SECRET})
        self.s.net.send.assert_not_called()
        self.assertFalse(self.s.get_ui_state()["spoiler"])

    async def test_disconnected_while_sampling(self):
        def rejoin(*args, **kwargs):
            self.s._room_features({"spoiler": True})
            return 20.

        self.b.mpv.get.side_effect = rejoin
        with self.assertRaises(BridgeError):
            await self.command("send", text=SECRET, after=20)
        self.s.net.send.assert_not_called()

    async def test_no_early_body_no_history(self):
        s = self.s
        s.source_offset = 4
        await s._on_server(self.msg)
        meta = self.events()[0]
        self.assertEqual(meta["id"], ID)
        self.assertNotIn("text", meta)
        self.assertFalse(meta["opened"])
        self.assertNotIn(SECRET, str(await self.command("list")))
        self.assertNotIn(SECRET, str(s.get_ui_state()))
        self.assertFalse(s._chat_log)
        self.b.pos = 19.999
        s._spoilers.sample(s)
        self.assertEqual(len(self.events()), 1)
        self.b.pos = 20
        s._spoilers.sample(s)
        self.b.pos = 0
        s._spoilers.sample(s)
        self.assertEqual(self.events(), [meta, dict(meta, opened=True, text=SECRET)])
        self.assertIn(SECRET, str(await self.command("list")))
        self.assertNotIn(SECRET, str(meta))
        self.assertFalse(s._chat_log)
        s.net.send.assert_not_called()

    async def test_peek_is_local_and_idempotent(self):
        await self.s._on_server(self.msg)
        for _ in range(2):
            opened = await self.command("open", id=ID)
            self.assertEqual(opened["text"], SECRET)
        self.assertEqual(len(self.events()), 2)
        self.assertFalse(self.events()[0]["opened"])
        self.s.net.send.assert_not_called()
        self.assertFalse(self.s._chat_log)

    async def test_private_identity_seek_and_eof(self):
        s = self.s
        s.private = True
        self.b.pos = 30
        await s._on_server(self.msg)
        await s._on_server(dict(self.msg, id="9" * 16, at=None))
        s._review_source = (s.current, 6)
        s._spoilers.sample(s)
        self.b._seek_started = 1
        s._review_source = (s.current, 7)
        s._spoilers.sample(s)
        self.assertEqual(len(self.events()), 2)
        self.b._seek_started = None
        s._spoilers.sample(s)
        self.assertEqual(self.events()[-1]["id"], ID)
        self.assertEqual(len(self.events()), 3)
        s.rs["ended"] = True
        s._spoilers.sample(s)
        self.assertEqual(len(self.events()), 3)
        self.b.m["eof-reached"] = True
        await s._on_eof()
        self.assertEqual(len(self.events()), 4)
        self.assertEqual(self.events()[-1]["text"], SECRET)

    async def test_bad_parameters_and_stale_packets(self):
        for change in ({"room_session": "old", "at": 8}, {"room_item_id": 5, "at": 1},
                       {"after": False}, {"after": 0}, {"at": 0}, {"at": 1, "end": True}, {"end": 1},
                       {"after": 86401}, {"at": float("inf")}, {"at": -1}, {}, {"at": "23"}):
            with self.assertRaises(BridgeError):
                await self.command("send", text=SECRET, **change)
        for change in (dict(item=10), dict(by=[]), dict(by="unknown"), dict(at=-1), dict(at=True),
                       dict(id="unexpected"), dict(text="bad\nline"), dict(extra=[])):
            await self.s._on_server(dict(self.msg, **change))
        self.assertFalse(self.events())
        self.s.net.send.assert_not_called()

    async def test_limits_replacement_and_disconnect(self):
        s = self.s
        for i in range(35):
            await s._on_server(dict(self.msg, id="%016x" % i))
        self.assertEqual(len(self.events()), 30)
        with self.assertRaisesRegex(BridgeError, "30"):
            await self.command("send", text=SECRET, end=True)
        await self.command("open", id="0" * 16)
        await s._on_server(dict(self.msg, id=ID))
        self.assertEqual(len((await self.command("list"))["items"]), 30)
        s.waiting, s.sys = True, Mock()
        await s._on_playlist(dict(current=None, by="a", cause="clear", items=[]))
        self.assertFalse(s._spoilers.rows)
        self.assertFalse(s._spoilers.sealed)
        s._room_features({})
        self.assertIsNone(s._spoilers)


if __name__ == "__main__":
    unittest.main()
