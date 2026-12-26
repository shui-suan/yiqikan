"""Transient hall traffic across the real room server, bridge and local IPC."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from test_avatar import make, block, b64
from test_bridge import entry_for
from yqk import avatar, plugin
from test_integration import Client, Server, until
from yqk.common import MAX_LINE, PROTO_VERSION, decode, encode, hall_act, hall_look, now
from yqk.server import Conn, Member, Room


def events(entry):
    return [p["data"] for p in entry.seen("plugin.event") if p["name"] == "room.act"]


class Hosts(unittest.TestCase):
    def test_desktop_choice_alone_never_enables_hall_on_bare_mpv(self):
        cfg = Mock()
        cfg.list.return_value = []
        with tempfile.TemporaryDirectory() as data:
            self.assertEqual(plugin.enabled_at_start(cfg, "", data, desktop=True), ["hall"])
            plugin.remember(data, "hall", True)
            self.assertEqual(plugin.enabled_at_start(cfg, "", data), [])
            self.assertNotIn("hall", plugin.available(cfg))
            cfg.list.return_value = ["hall"]
            self.assertEqual(plugin.enabled_at_start(cfg, "", data), ["hall"])
            plugin.remember(data, "hall", False)
            self.assertEqual(plugin.enabled_at_start(cfg, "", data, desktop=True), [])


class Wire(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.room = Room("放映厅")
        self.room.current = 2
        self.room.rev = 55
        self.alice, self.bob, self.old = (self.join(n) for n in ("小林", "猫", "old"))
        self.old.conn.hall = False
        self.pen = dict(a="point", item=2, rev=55, pts=[[.123456, .2], [0, 1]], on=True)

    def join(self, name):
        conn = Conn(None, Mock())
        conn.hall = True
        member = conn.member = Member(conn, name, "sid")
        self.room.members[name] = member
        member.room = self.room
        return member

    def read(self, m):
        data = m.conn.queue.get_nowait()
        m.conn.queued_bytes -= len(data)
        return decode(data)

    def test_bound_and_rebuild_messages(self):
        for action in (None, [], {}, 4, "x"*17, "a1", "声", "A", "x\\n", "a/b", "<img>"):
            self.assertIsNone(hall_act({"a": action}, self.room.members), action)
        for target in ([], {}, 42, "absent"):
            self.assertIsNone(hall_act({"a": "hug", "to": target}, self.room.members))
        for points in (None, "ab", [], [[.3, 2]], [[0, -1]], [[None, .2]], [[False, 1]],
                       [[0, float("inf")]], [[float("nan"), 1]], [[0, 1, 2]], [[0, 1]]*13):
            self.assertIsNone(hall_act(dict(self.pen, pts=points), self.room.members))
        for value in ("yes", 1, [], None):
            self.assertIsNone(hall_act(dict(self.pen, on=value), self.room.members))
        self.assertEqual(hall_act(dict(self.pen, on=False), {}), dict(a="point", on=False, pts=[]))
        self.assertEqual(hall_act(dict(self.pen, pts=[[0, 1]]*12), {})["pts"], [[0, 1]]*12)
        self.assertEqual(hall_act(dict(a="cheer", pts="ignored"), {}), {"a": "cheer"})

    def test_ui_keys_are_distinct_from_member_names(self):
        self.assertIsNone(hall_look({"kind": "constructor", "hue": 120}))
        self.assertIsNone(hall_act({"a": "constructor"}, self.room.members))
        self.join("constructor")
        msg = {"a": "future", "to": "constructor"}
        self.assertEqual(hall_act(msg, self.room.members), msg)
        self.assertEqual(hall_look({"kind": "future", "hue": 360}), {"kind": "future", "hue": 360})

    def test_look_is_a_bounded_member_attribute(self):
        m = self.alice
        self.server._on_look(m, {"look": {"kind": "cat", "hue": 0, "path": "never"}})
        self.assertTrue(m.room.members_dirty)
        m.room.members_dirty = False
        for value in ([], True, {}, {"kind": "photo.png", "hue": 12}, {"kind": [], "hue": 1},
                      {"kind": "x", "hue": True}, {"kind": "x", "hue": 361}, {"kind": "x", "hue": -1},
                      {"kind": "cat", "hue": float("nan")}):
            self.assertIsNone(hall_look(value))
            self.server._on_look(m, {"look": value})
        self.server._on_look(m, {})
        self.server._on_look(m, {"look": dict(kind="cat", hue=0)})
        self.assertFalse(m.room.members_dirty)
        self.assertEqual(m.public()["look"], dict(kind="cat", hue=0))
        self.assertEqual(m.room.snapshot(now())["members"][0]["look"], m.look)
        self.server._on_look(m, {"look": None})
        self.assertTrue(m.room.members_dirty)
        self.assertIsNone(m.look)

    def test_sender_is_authoritative_and_never_replayed(self):
        before = self.room.snapshot(30)
        self.server._on_act(self.old, dict(a="clap"))
        self.server._on_act(self.alice, dict(a="clap", at=now()-10))
        self.server._on_act(self.alice, {"a": "popcorn", "from": "猫", "to": "猫", "path": "never"})
        for m in (self.alice, self.bob):
            self.assertEqual(m.conn.queue.qsize(), 1)
            data = self.read(m)
            self.assertGreater(data.pop("at"), 0)
            self.assertEqual(data, {"t": "act", "from": "小林", "a": "popcorn", "to": "猫"})
        self.assertTrue(self.old.conn.queue.empty())
        self.assertEqual(self.room.snapshot(30), before)

    def test_popcorn_relay_requires_a_real_pass_in_time(self):
        a, b, c = self.alice, self.bob, self.join("小白")

        def toss(m, to=None):
            self.server._on_act(m, dict(a="popcorn", to=to and to.name, relay=98))
            return self.read(a).get("relay")

        with patch("yqk.server.now", return_value=now()) as clock:
            self.assertIsNone(toss(a, b))
            self.assertIsNone(toss(a, b))
            self.assertIsNone(toss(b, b))
            self.assertIsNone(toss(b))
            self.assertEqual(toss(b, c), 2)
            self.assertIsNone(toss(a, c))
            self.assertEqual(toss(c, a), 3)
            clock.return_value += 6.01
            self.assertIsNone(toss(a, b))
            self.server._set_current(self.room, None, a.name)
            self.assertIsNone(toss(b, a))

    def test_point_expires_on_switch_seek_or_stall(self):
        for change in (dict(item=1), dict(item=True), dict(rev=54), dict(rev=56), dict(at=now()-4)):
            self.server._on_act(self.alice, dict(self.pen, **change))
        self.assertTrue(self.bob.conn.queue.empty())
        self.server._on_act(self.alice, self.pen)
        self.assertEqual(self.read(self.bob)["pts"], [[.1235, .2], [0, 1]])
        self.room.current = None
        self.server._on_act(self.alice, dict(self.pen, item=None))
        self.assertTrue(self.bob.conn.queue.empty())

    def test_rate_limits_leave_room_for_release_and_playback(self):
        with patch("yqk.server.now", return_value=now()) as clock:
            for _ in range(99):
                self.server._on_act(self.alice, self.pen)
                self.server._on_act(self.alice, dict(a="clap"))
            self.assertEqual(self.bob.conn.queue.qsize(), 4+3)
            for _ in range(99):
                self.server._on_act(self.alice, dict(self.pen, on=False))
            self.assertEqual(self.bob.conn.queue.qsize(), 8)
            for _ in range(7):
                self.read(self.bob)
            self.assertFalse(self.read(self.bob)["on"])
            clock.return_value += .51
            self.server._on_act(self.alice, dict(a="wave"))
            self.assertEqual(self.read(self.bob)["a"], "wave")
            self.bob.conn.send(b" " * MAX_LINE)
            self.server._on_act(self.alice, self.pen)
            self.assertEqual(self.bob.conn.queue.qsize(), 1)
            self.server._on_ping(self.bob, {"c": 5})
            self.assertEqual(self.bob.conn.queue.qsize(), 2)
            self.assertFalse(self.bob.conn.closed)

    def test_full_house_does_not_queue_a_storm(self):
        for i in range(47):
            self.join("观众%d" % i)
        with patch("yqk.server.now", return_value=now()):
            for m in self.room.members.values():
                for _ in range(10):
                    self.server._on_act(m, self.pen)
            self.assertEqual(self.bob.conn.queue.qsize(), 16)
            for m in self.room.members.values():
                for _ in range(5):
                    self.server._on_act(m, dict(a="clap"))
            self.assertEqual(self.bob.conn.queue.qsize(), 32)
        self.assertTrue(self.old.conn.queue.empty())
        self.server._sync_room(self.room, now())
        for m in self.room.members.values():
            self.assertFalse(m.conn.closed)
            self.assertLessEqual(m.conn.queue.qsize(), 33)
            while m.conn.queue.qsize():
                last = self.read(m)
            self.assertEqual(last["t"], "sync")


class Hall(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.server = Server()
        await self.server.start(host="127.0.0.1", port=0)
        self.addAsyncCleanup(self.server.stop)
        self.a, self.b = await self.join("阿橘"), await self.join("阿蓝")
        self.room = self.server.rooms["r1"]
        await self.wait_for(lambda: len(self.a.comp.members) == 2)

    async def wait_for(self, pred):
        self.assertTrue(await until(pred, step=.015))

    async def join(self, name, room="r1", port=None, supported=True):
        c = Client(name, self.tmp.name, port or self.server.port, None, {}, control=True, room=room, plugins="sync,hall")
        self.addAsyncCleanup(c.stop)
        await c.start()
        e = c.entry = await entry_for(c)
        self.addCleanup(e.close)
        self.assertTrue((await e.ask("subscribe", topics=["plugins"]))["ok"])
        await self.wait_for(lambda: c.comp and c.comp._room_session)
        st = c.comp.get_ui_state()
        self.assertIs(st["hall"], supported)
        return c

    async def call(self, c, action, error=None, **args):
        if action != "connect":
            args.setdefault("room_session", c.comp._room_session)
        result = await c.entry.ask("plugin.call", plugin_id="sync", action="room."+action, args=args)
        if error:
            self.assertEqual(result["error"]["code"], error)
            return
        self.assertTrue(result["ok"], result)
        return result["data"]

    async def wear(self):
        a, b = self.a, self.b
        self.assertTrue(a.comp.get_ui_state()["art"] and b.comp.get_ui_state()["art"])
        image = make(extra=block(b"tEXt", b"Title\0hidden"))
        res = await a.entry.ask("plugin.call", plugin_id="hall", action="import", args=dict(png=b64(image)))
        self.assertTrue(res["ok"], res)
        art = res["data"]
        self.assertEqual(art["png"], b64(make()))
        key = art["art"]
        look = dict(kind="own", hue=0, art=key)
        await self.call(a, "look", look=look, error="INVALID_AVATAR")
        self.assertEqual(await self.call(a, "art_put", **art), {"art": key})
        self.assertIsNone(self.room.members[a.name].png)
        await self.call(b, "art_get", art=key, error="NOT_FOUND")
        await self.call(a, "look", look=dict(look, src="never", title="never"))
        await self.wait_for(lambda: b.comp.members[a.name]["look"] == look)
        self.assertNotIn(art["png"], b.entry.raw)
        self.assertNotIn(art["png"].encode(), encode(self.room.snapshot(now())))
        return art

    async def test_wardrobe_is_opt_in_ephemeral_and_scoped_to_live_members(self):
        a, b = self.a, self.b
        image = await self.wear()
        key = image["art"]
        other = await self.join("隔壁嘉宾", "隔壁")
        await self.call(other, "art_get", art=key, error="NOT_FOUND")
        other.comp.net.send({"t": "art_get", "art": key})
        self.assertEqual(await self.call(b, "art_get", art=key), image)
        self.assertEqual(await self.call(b, "art_get", art=key), image)
        self.assertIn(key, b.comp._room_art.cache)
        self.assertNotIn(image["png"], other.entry.raw)
        await self.call(a, "look", look=dict(kind="fox", hue=10, art=key))
        await self.wait_for(lambda: key not in b.comp._room_art.visible)
        self.assertNotIn(key, b.comp._room_art.cache)
        self.assertIsNone(self.room.members[a.name].png)
        self.assertIsNone(a.comp._room_art.own)
        await self.call(b, "art_get", art=key, error="NOT_FOUND")
        self.assertFalse(a.mpv.loads or b.mpv.loads)

    async def test_switch_off_clears_costume_without_leaving_or_muting_chat(self):
        a, b = self.a, self.b
        image = await self.wear()
        session = a.comp._room_session
        await a.bridge.disable_plugin("hall", remember=True)
        await self.wait_for(lambda: not self.room.members[a.name].conn.hall and not b.comp.members[a.name]["look"])
        self.assertIsNone(a.comp._room_art)
        self.assertIsNone(self.room.members[a.name].png)
        self.assertFalse(a.comp.get_ui_state()["art"])
        await self.call(a, "art_put", **image, error="NO_HALL")
        await self.call(a, "act", a="laugh", error="NO_HALL")
        await self.call(b, "act", a="laugh")
        await self.wait_for(lambda: events(b.entry))
        self.assertFalse(events(a.entry))
        await self.call(a, "chat", text="还在同一间")
        await self.wait_for(lambda: "还在同一间" in str(b.comp._chat_log))
        await a.bridge.enable_plugin("hall", remember=True)
        await self.wait_for(lambda: self.room.members[a.name].conn.hall)
        self.assertEqual(session, a.comp._room_session)
        self.assertTrue(a.comp.get_ui_state()["art"])
        await self.call(a, "look", look=dict(kind="own", hue=0, art=image["art"]), error="INVALID_AVATAR")
        await self.call(a, "act", a="clap")
        await self.wait_for(lambda: events(a.entry))

    async def test_untrusted_and_late_images_never_replace_a_new_selection(self):
        a, b = self.a, self.b
        p = avatar.inspect(b64(make()))
        look = dict(kind="own", hue=5, art=p["art"])
        await self.call(a, "art_put", art="a"*32, png=p["png"], error="INVALID_AVATAR")
        m = self.room.members[a.name]
        self.server._on_look(m, dict(look=look, png="bad"))
        await self.wait_for(lambda: not self.server._costumes)
        self.assertIsNone(m.look)
        self.server._on_look(m, dict(look=look, png=p["png"]))
        self.server._on_look(m, dict(look=None))
        await self.wait_for(lambda: not self.server._costumes)
        self.assertIsNone(m.look)
        self.assertIsNone(m.png)
        await self.call(a, "art_put", **p)
        s = a.comp._room_session
        await a.comp._command("room", "新厅")
        await self.wait_for(lambda: a.comp._room_session != s)
        await self.call(a, "art_get", art=p["art"], room_session=s, error="STALE_ROOM")
        await self.call(a, "look", look=look, error="INVALID_AVATAR")

    async def test_gesture_target_scoped_to_room_and_current_subscribers(self):
        a, b = self.a, self.b
        other = await self.join("小林", "隔壁")
        # Drain any room join notices before comparing the chat history.
        before = [await self.call(c, "chat_log") for c in (a, b)]
        rev = self.room.rev
        said = await self.call(a, "act", a="popcorn", to=b.name,
                               **{"from": "someone", "path": self.tmp.name})
        self.assertTrue(said["sent"])
        await self.wait_for(lambda: events(a.entry) and events(b.entry))
        for c in (a, b):
            self.assertEqual(events(c.entry), [{"a": "popcorn", "from": a.name, "to": b.name,
                                                "room_session": c.comp._room_session}])
        self.assertNotEqual(a.comp._room_session, b.comp._room_session)
        self.assertEqual([await self.call(c, "chat_log") for c in (a, b)], before)
        self.assertEqual(self.room.rev, rev)
        await self.call(b, "act", a="popcorn", to=a.name, relay=99)
        await self.wait_for(lambda: len(events(a.entry)) == len(events(b.entry)) == 2)
        self.assertEqual(events(a.entry)[1]["relay"], 2)
        self.assertEqual(events(b.entry)[1]["relay"], 2)
        late = await self.join("小白")
        await self.call(b, "act", a="laugh")
        await self.wait_for(lambda: events(late.entry))
        self.assertEqual([x["a"] for x in events(late.entry)], ["laugh"])
        self.assertFalse(events(other.entry))
        self.assertFalse(a.mpv.loads or b.mpv.loads)
        await self.call(b, "act", error="BAD_REQUEST", a="wave", to=other.name)
        await self.call(b, "act", error="BAD_REQUEST", a="point", on=True, pts=[[2, 1]])
        self.assertFalse((await self.call(a, "act", a="point", on=True, pts=[[.2, .3]]))["sent"])

    async def test_reconnect_restores_only_the_look_and_rejects_stale_requests(self):
        a, b = self.a, self.b
        look = {"kind": "cat", "hue": 29}
        await self.call(a, "look", look=dict(look, private="ignored"))
        await self.wait_for(lambda: b.comp.members.get(a.name, {}).get("look") == look)
        self.assertEqual(next(m for m in b.comp.get_ui_state()["members"] if not m["me"])["look"], look)
        await self.call(a, "act", a="cover")
        await self.wait_for(lambda: events(b.entry))
        old = a.comp._room_session
        old_writer = a.comp.net.writer
        self.room.members[a.name].conn.writer.close()
        await self.wait_for(lambda: a.comp._room_session not in (None, old))
        await self.wait_for(lambda: b.comp.members.get(a.name, {}).get("look") == look)
        for stale in (None, old):
            await self.call(a, "act", error="STALE_ROOM", a="wave", room_session=stale)
            await self.call(a, "look", error="STALE_ROOM", look=None, room_session=stale)
        await a.comp._receive_act(old_writer, {"from": b.name, "a": "wave", "at": now()}, now())
        await self.call(a, "look", look=None)
        await self.wait_for(lambda: b.comp.members[a.name]["look"] is None)
        self.assertEqual(len(events(a.entry)), 1)
        self.assertEqual(len(events(b.entry)), 1)
        await self.call(a, "look", look=look)
        await self.call(a, "disconnect")
        await self.call(a, "connect", room="隔壁")
        await self.wait_for(lambda: a.comp._in_room() and a.comp._room_session != old and a.comp.members)
        self.assertIsNone(a.comp.members[a.name]["look"])

    async def test_room_change_on_same_connection_closes_the_previous_hall(self):
        c = self.a
        await self.call(c, "look", look=dict(kind="cat", hue=15))
        old = c.comp._room_session
        await c.comp._command("room", "另一间厅")
        await self.wait_for(lambda: c.comp._room_session != old)
        self.assertIsNone(c.comp.members[c.name]["look"])
        self.assertTrue(c.comp.get_ui_state()["hall"])
        await self.call(c, "act", error="STALE_ROOM", a="wave", room_session=old)
        await self.call(c, "act", a="wave")
        await self.wait_for(lambda: events(c.entry))
        self.assertFalse(events(self.b.entry))

    async def test_untrusted_or_stale_event_is_not_posted_to_windows(self):
        a, b = self.a, self.b
        msg = {"t": "act", "from": b.name, "a": "laugh", "at": now()}
        for change in ({"from": "unknown"}, {"from": []}, {"at": now()-25}, {"a": "x/y"},
                       {"a": "point", "on": True, "pts": [[0, 0]], "item": 1, "rev": 0}):
            self.room.members[a.name].conn.send(dict(msg, **change))
        self.room.members[a.name].conn.send(dict(msg, a="wave"))
        await self.wait_for(lambda: events(a.entry))
        self.assertEqual([e["a"] for e in events(a.entry)], ["wave"])

    async def test_legacy_client_keeps_chat_and_receives_no_acts(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.addCleanup(writer.close)
        await reader.readline()
        writer.write(encode({"t": "hello", "v": PROTO_VERSION, "room": "r1", "name": "old"}))
        await self.wait_for(lambda: "old" in self.a.comp.members)
        await self.call(self.a, "act", a="wave")
        await self.call(self.a, "chat", text="你好")
        while True:
            msg = decode(await asyncio.wait_for(reader.readline(), 2))
            self.assertNotEqual(msg["t"], "act")
            if msg["t"] == "chat":
                self.assertEqual(msg["text"], "你好")
                break

    async def test_legacy_server_disables_only_hall(self):
        received = []

        async def older(reader, writer):
            try:
                writer.write(encode({"t": "welcome", "v": PROTO_VERSION}))
                received.append(decode(await reader.readline()))
                writer.write(encode({"t": "joined", "name": "旧服", "room": "r1"}))
                writer.write(encode({"t": "room", "members": [{"name": "旧服"}], "items": []}))
                while line := await reader.readline():
                    received.append(decode(line))
            finally:
                writer.close()

        srv = await asyncio.start_server(older, "127.0.0.1", 0)
        self.addCleanup(srv.close)
        c = await self.join("旧服", port=srv.sockets[0].getsockname()[1], supported=False)
        await self.call(c, "act", error="NO_HALL", a="wave")
        await self.call(c, "look", error="NO_HALL", look=None)
        await self.call(c, "chat", text="ok")
        await self.wait_for(lambda: any(m["t"] == "chat" for m in received))
        self.assertNotIn("hall", received[0])
        self.assertFalse(any(m["t"] in {"act", "look"} for m in received))


if __name__ == "__main__":
    unittest.main(verbosity=2)
