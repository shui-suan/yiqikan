"""Bounded room effects, client revalidation, real mixed TLS and auto-pause."""
import asyncio
from contextlib import suppress
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError, PROTO_VERSION, decode, encode
from yqk.plugins.sync import SyncPlugin
from yqk.room_interactions import gesture, read_wait
from yqk.room_transport import context, new_key
from yqk.server import Conn, Member, Room, Server


def seat(room, name, modern=True):
    conn = Conn(None, Mock())
    conn.interactions = modern
    m = Member(conn, name, name + "-sid")
    conn.member = room.members[name] = m
    m.room = room
    return m


def packets(m):
    queue = m.conn.queue
    return [decode(queue.get_nowait()) for _ in range(queue.qsize())]


class Live(unittest.TestCase):
    def setUp(self):
        self.t = 100.
        clock = patch("yqk.server.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        self.s = Server()
        self.r = r = Room("test")
        self.a = r.owner = seat(r, "甲")
        self.b = seat(r, "乙")
        self.old = seat(r, "丙", False)
        r.items = [dict(id=i, kind="file", name=f"#hidden{i}") for i in (1, 2)]
        r.current, r.next_id, r.rev, r.at, r.pos, r.paused = 1, 3, 3, self.t, 30, False

    def emit(self, m, kind, **args):
        self.s._handlers[kind](m, dict(dict(t=kind, item=self.r.current, rev=self.r.rev), **args))

    def test_laser_validation_and_release(self):
        pts = [[0, 1], [.000012, .222222]]
        for bad in ([], [None], pts * 7, [[-1, 0]], [[float("inf"), 0]], [[1, True]],
                    [[float("nan"), 0]], [[0, 0, .1]], [[2 ** 2048, 0]], "0,1"):
            self.emit(self.a, "laser", op="move", pts=bad)
        for bad in (dict(by="乙"), dict(rev=True), dict(item=True), dict(rev=1), dict(item=2), dict(url="")):
            self.emit(self.a, "laser", op="move", pts=pts, **bad)
        self.emit(self.old, "laser", op="move", pts=pts)
        self.assertFalse(packets(self.a) + packets(self.b))
        for _ in range(30):
            self.emit(self.a, "laser", op="move", pts=pts)
        self.emit(self.a, "laser", op="end")
        self.emit(self.a, "laser", op="end")
        events = packets(self.a)
        self.assertEqual(events, packets(self.b))
        self.assertEqual(len(events), 7)
        self.assertEqual(events[0]["pts"][-1], [.00001, .22222])
        self.assertEqual(events[-1], dict(t="laser", op="end", item=1, rev=3, by="甲"))
        self.assertFalse(packets(self.old))
        self.t += .051
        self.emit(self.a, "laser", op="move", pts=pts)
        self.assertEqual(len(packets(self.b)), 1)

    def test_plain_text_privacy_and_rate(self):
        for text in ("", "a" * 41, " a", "x\ny", "x\u202ey", "&lt;hello&gt;", "<b>", "/command", r"C:\private",
                     "邀请\u200d码", "密码", "http：／／example.org", "www.example.org", "YQK4-relay",
                     "138 0000 0000", "Cｏokie: abc", "a@b.org", 42, ["x"], {"text": "a"}):
            self.assertIsNone(gesture("dub", dict(text=text)), text)
        for arg in (dict(by="乙"), dict(rev=99), dict(item=False), dict(command="pause")):
            self.emit(self.a, "dub", text="试试", **arg)
        self.assertFalse(packets(self.b))
        self.emit(self.a, "dub", text="好" * 40)
        self.t += 2.99
        self.emit(self.a, "dub", text="慢一点")
        self.t += .02
        self.emit(self.a, "dub", text="好啦")
        self.assertEqual([e["text"] for e in packets(self.b)], ["好" * 40, "好啦"])
        self.assertFalse(packets(self.old))
        self.t += 4
        self.emit(self.a, "report", view="away")
        self.emit(self.a, "dub", text="私人回看")
        self.assertFalse(packets(self.b))
        self.assertNotIn("好啦", repr(self.r.snapshot(self.t)))

    def tick(self, dt):
        self.t += dt
        self.s._tick_wait(self.r, self.t)

    def enable(self, value=True):
        self.emit(self.a, "auto_wait", op="set", enabled=value)

    def stall(self, *members):
        for n in range(3):
            for m in members:
                self.emit(m, "report", buffering=True, paused=False)
            self.tick(1 if n < 2 else .375)
            self.assertFalse(self.r.paused)
        self.tick(.125)
        self.assertTrue(self.r.paused)

    def test_host_only_off_by_default_no_stale_commands(self):
        for m, arg in ((self.b, {}), (self.old, {}), (self.a, dict(rev=1)), (self.a, dict(item=2)),
                       (self.a, dict(enabled=1)), (self.a, dict(text="hello"))):
            self.emit(m, "auto_wait", **dict(dict(op="set", enabled=True), **arg))
        self.assertFalse(self.r.auto_wait.enabled)
        self.r.live = True
        self.enable()
        self.assertFalse(self.r.auto_wait.enabled)
        self.r.live = False
        self.enable()
        self.assertTrue(self.r.auto_wait.enabled)
        self.stall(self.b)
        self.emit(self.a, "auto_wait", op="resume", rev=3)
        self.assertTrue(self.r.paused)
        self.emit(self.a, "auto_wait", op="resume")
        self.assertFalse(self.r.paused)
        self.assertEqual(self.r.pos, 32.5)

    def test_wait_for_last_real_recovery_and_legacy_clock(self):
        self.enable()
        self.stall(self.b, self.old)
        self.assertEqual(self.r.auto_wait.public(self.t), dict(enabled=True, waiting=sorted(["乙", "丙"]),
                                                               remaining_ms=15000))
        self.assertEqual([p["cause"] for p in packets(self.old)], ["pause"])
        self.emit(self.b, "report", paused=True, buffering=False)
        self.emit(self.old, "report", paused=True, buffering=True)
        self.tick(1)
        self.assertEqual(self.r.auto_wait.public(self.t)["waiting"], ["丙"])
        self.emit(self.old, "report", paused=True, buffering=False, rev=3)
        self.tick(1)
        self.assertTrue(self.r.paused)
        self.emit(self.old, "report", paused=True, buffering=False)
        self.tick(.1)
        self.emit(self.old, "report", paused=True, buffering=True)
        self.tick(.8)
        self.assertTrue(self.r.paused)
        self.emit(self.old, "report", paused=True, buffering=False)
        self.tick(.25)
        self.tick(.5)
        self.assertFalse(self.r.paused)
        self.assertEqual([p["cause"] for p in packets(self.old)], ["play"])
        self.assertAlmostEqual(self.r.pos_now(self.t + 1), 33.5)

    def test_timeout_and_no_pause_loop(self):
        self.enable()
        self.stall(self.b)
        self.tick(14.9)
        self.assertTrue(self.r.paused)
        self.tick(.11)
        self.assertFalse(self.r.paused)
        for _ in range(24):
            self.emit(self.b, "report", buffering=True)
            self.tick(1)
            self.assertFalse(self.r.paused)
        self.emit(self.b, "report", buffering=False)
        self.stall(self.b)

    def test_ignore_short_stale_private_and_live_reports(self):
        self.enable()
        self.emit(self.b, "report", buffering=True)
        self.tick(3)
        self.assertFalse(self.r.paused)
        for field in (dict(item=2), dict(loading=1), dict(missing=1), dict(view="away"),
                      dict(view="catching_up"), dict(noslow=True), dict(rev=1),
                      dict(at=0), dict(buffering="yes"), dict(buffering=False)):
            for _ in range(4):
                self.emit(self.b, "report", **dict(dict(buffering=True), **field))
                self.tick(1)
                self.assertFalse(self.r.paused)
        self.r.live = True
        for _ in range(5):
            self.emit(self.b, "report", buffering=True)
            self.tick(1)
        self.assertFalse(self.r.paused)

    def test_manual_pause_never_auto_resumes(self):
        self.enable()
        self.stall(self.b)
        self.emit(self.a, "ctl", op="pause", pos=40)
        self.assertFalse(self.r.auto_wait.blockers)
        self.tick(20)
        self.assertTrue(self.r.paused)

    def test_manual_play_and_cooldown(self):
        self.enable()
        self.stall(self.b)
        self.emit(self.a, "ctl", op="play", pos=0)
        self.assertFalse(self.r.paused)
        self.emit(self.b, "report", buffering=False)
        for _ in range(8):
            self.emit(self.b, "report", buffering=True)
            self.tick(1)
            self.assertFalse(self.r.paused)

    def test_switch_never_starts_another_film(self):
        self.enable()
        self.stall(self.b)
        self.s._set_current(self.r, 2, self.a.name)
        self.tick(30)
        self.assertTrue(self.r.paused)
        self.assertEqual(self.r.current, 2)
        self.assertFalse(self.r.auto_wait.blockers)

    def test_on_leave_or_disable_resume_only_our_pause(self):
        self.enable()
        self.stall(self.b)
        self.s._leave(self.b.conn)
        self.tick(.25)
        self.assertFalse(self.r.paused)
        self.tick(13)
        self.stall(self.old)
        self.enable(False)
        self.assertFalse(self.r.paused)
        self.assertFalse(self.r.auto_wait.enabled)

    def test_empty_room_can_enable_but_never_draw(self):
        self.r.current = None
        self.enable()
        self.assertTrue(self.r.auto_wait.enabled)
        packets(self.a)
        self.emit(self.a, "dub", text="空片单")
        self.emit(self.a, "laser", op="move", pts=[[1, 0]])
        self.assertFalse(packets(self.a))

    def test_owner_transfer_clears_wait(self):
        self.enable()
        self.stall(self.b)
        self.s._leave(self.a.conn)
        self.assertFalse(self.r.paused)
        self.assertFalse(self.r.auto_wait.enabled)
        self.assertIs(self.r.owner, self.b)


class Plugin(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        ctx = self.ctx = Mock()
        ctx.bridge.cfg.str.return_value = "room"
        ctx.bridge.cfg.bool.return_value = False
        ctx.bridge.cfg.list.return_value = []
        ctx.bridge.m = {"pause": False, "speed": 1., "duration": 240.}
        ctx.bridge.mpv.path = ""
        self.p = p = SyncPlugin()
        await p.on_enable(ctx)
        p._desktop = p.joined = True
        p._room_features(dict(interactions=True, auto_wait=dict(enabled=False, waiting=[], remaining_ms=0)))
        p.net = Mock(connected=True)
        p._changed = Mock()
        p.items = [dict(kind="file", id=1, name="#hidden")]
        p._room_session, p.current, p.loaded_item = "now", 1, 1
        p.owner = p.my_name = "甲"
        p.members = {"甲": {}, "乙": {}}
        p.rs = dict(live=False, paused=False, rev=2)
        self.ids = dict(room_session="now", room_item_id="1")

    async def test_local_validation_and_stale_events(self):
        p = self.p
        for arg in (dict(text="<a>"), dict(room_session="old"), dict(room_item_id=1), dict(room_item_id="2"),
                    dict(action="other"), dict(by="乙")):
            with self.assertRaises(BridgeError):
                await p.on_call("room.dub", dict(dict(self.ids, text="喵"), **arg))
        p.net.send.assert_not_called()
        self.assertTrue((await p.on_call("room.dub", dict(self.ids, text="喵")))["sent"])
        self.assertFalse((await p.on_call("room.dub", dict(self.ids, text="喵")))["sent"])
        wire = dict(t="dub", item=1, rev=2, text="喵")
        p.net.send.assert_called_once_with(wire)
        for changes in (dict(text="https://example.org"), dict(item=2), dict(rev=1), dict(by="其他"), dict(extra=True)):
            await p._on_server(dict(dict(wire, by="乙"), **changes))
        p.ctx.emit_plugin_event.assert_not_called()
        await p._on_server(dict(wire, by="乙"))
        p.ctx.emit_plugin_event.assert_called_once_with("room.dub", dict(self.ids, by="乙", text="喵"))
        p.private = True
        with self.assertRaises(BridgeError):
            await p.on_call("room.laser", dict(self.ids, op="move", pts=[[0, 1]]))
        p._room_features({})
        with self.assertRaises(BridgeError):
            await p.on_call("room.dub", dict(self.ids, text="喵"))

    async def test_no_replay_after_reconnect_or_blocked_decoder(self):
        p = self.p
        wire = dict(t="laser", item=1, rev=2, by="乙", op="move", pts=[[1, 0]])
        with patch("yqk.plugins.sync.now", return_value=4):
            await p._from_socket(p.net, p.net.writer, wire, 1)
            await p._from_socket(p.net, object(), wire, 4)
            p.ctx.emit_plugin_event.assert_not_called()
            await p._from_socket(p.net, p.net.writer, wire, 3.9)
        p.ctx.emit_plugin_event.assert_called_once_with(
            "room.laser", dict(self.ids, by="乙", op="move", pts=[[1, 0]]))
        p._changed.assert_not_called()

    async def test_desktop_laser_burst_and_auto_wait(self):
        p = self.p
        with patch("yqk.plugins.room_extras.now", return_value=1):
            for n in range(10):
                self.assertEqual((await p.on_call("room.laser", dict(self.ids, op="move", pts=[[1, 0]])))["sent"],
                                 n < 6)
            self.assertTrue((await p.on_call("room.laser", dict(self.ids, op="end")))["sent"])
            self.assertFalse((await p.on_call("room.laser", dict(self.ids, op="end")))["sent"])
        p.net.send.assert_called_with(dict(t="laser", op="end", item=1, rev=2))
        p._room_live = lambda: False
        await p.on_call("room.auto_wait", dict(self.ids, op="set", enabled=True))
        p.net.send.assert_called_with(dict(t="auto_wait", item=1, rev=2, op="set", enabled=True))
        wait = dict(enabled=True, waiting=["甲"], remaining_ms=15000)
        for field in (dict(enabled=1), dict(waiting=[123]), dict(waiting=["\n"]), dict(remaining_ms=15001)):
            self.assertIsNone(read_wait(dict(wait, **field)))
        await p._on_server(dict(t="auto_wait", auto_wait=wait))
        self.assertEqual(p._auto_wait, wait)


@unittest.skipUnless(getattr(ssl, "HAS_PSK", False) and ssl.HAS_TLSv1_3, "TLS-PSK required")
class MixedWire(unittest.IsolatedAsyncioTestCase):
    async def test_tls_mixed_peers_see_only_negotiated_packets(self):
        key = new_key()
        server = Server()
        await server.start("127.0.0.1", 0, context(key, server=True))
        self.addAsyncCleanup(server.stop)

        async def close(writer):
            writer.close()
            with suppress(OSError, asyncio.TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 2)

        async def read(reader, typ):
            async def until():
                while True:
                    msg = decode(await reader.readline())
                    if msg["t"] == typ:
                        return msg
                    self.assertNotIn(msg["t"], ("error", "laser", "dub", "auto_wait"))
            return await asyncio.wait_for(until(), 3)

        async def join(name, modern):
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", server.port, ssl=context(key)), 3)
            self.addAsyncCleanup(close, writer)
            self.assertTrue((await read(reader, "welcome"))["interactions"])
            writer.write(encode(dict(t="hello", v=PROTO_VERSION, name=name, room="one",
                                     sid=name, interactions=modern)))
            snap = await read(reader, "room")
            self.assertEqual("auto_wait" in snap and "interactions" in snap, modern)
            return reader, writer

        ar, aw = await join("A", True)
        br, bw = await join("B", True)
        cr, cw = await join("C", False)
        aw.write(encode(dict(t="pl_add", items=[dict(kind="file", name="#1234")], select=True)))
        rev = (await read(ar, "state"))["rev"]
        scene = dict(item=1, rev=rev)
        aw.write(encode(dict(scene, t="report", paused=True)))
        aw.write(encode(dict(scene, t="auto_wait", op="set", enabled=True)))
        aw.write(encode(dict(scene, t="laser", op="move", pts=[[.1, .2]])))
        aw.write(encode(dict(scene, t="laser", op="end")))
        aw.write(b" " * 512 + encode(dict(scene, t="dub", text="oversize")))
        aw.write(encode(dict(scene, t="dub", text="喵")))
        for reader in (ar, br):
            self.assertTrue((await read(reader, "auto_wait"))["auto_wait"]["enabled"])
            self.assertEqual((await read(reader, "laser"))["pts"], [[.1, .2]])
            self.assertEqual((await read(reader, "laser"))["op"], "end")
            self.assertEqual((await read(reader, "dub"))["text"], "喵")
        cw.write(encode(dict(t="ping", c=9)))
        self.assertEqual((await read(cr, "pong"))["c"], 9)


if __name__ == "__main__":
    unittest.main()
