"""Room-only intermission + bingo. Exercise both protocol-1 trust boundaries."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import party
from yqk.bridge import Bridge
from yqk.common import BridgeError, PROTO_VERSION, decode, now
from yqk.config import Config
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Server


ITEM = dict(kind="url", id=5, uri="https://example.org/movie")
REST = dict(op="start", kind="water", minutes=2)
GAME = dict(op="start", theme="daily", cells=["说到第%d次" % n for n in range(9)])
KEY = "0123456789abcdef"


class Wire(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = Server()
        self.host, self.b, self.c, self.legacy = self.join("h"), self.join("b"), self.join("c"), self.join("old", False)
        self.room = r = self.host.room
        r.items = [ITEM.copy(), dict(ITEM, id=6)]
        self.server._set_current(r, 5, "h")
        self.play()
        self.activity = r.party

    def play(self):
        self.server._on_ctl(self.host, dict(op="play", pos=0))

    def join(self, name, flag=True):
        c = Conn(None, Mock())
        msg = dict(name=name, sid=name + "_SID", room="room", v=PROTO_VERSION, party=flag, countdown=flag)
        self.assertTrue(self.server._accept_hello(c, msg, "nonce"))
        return c.member

    def send(self, m, data, tag="intermission", **change):
        msg = dict(t=tag, item=self.room.current, rev=self.room.rev, **data)
        msg.update(change)
        self.server._on_party(m, msg)

    @staticmethod
    def drain(member, tag="party"):
        out = []
        while not member.conn.queue.empty():
            data = decode(member.conn.queue.get_nowait())
            if data["t"] == tag:
                out.append(data)
        return out

    def launch(self, who=None):
        m = who or self.host
        self.server._on_ctl(m, dict(op="pause", pos=7))
        self.server._on_report(m, dict(item=5, rev=self.room.rev, paused=True, synced=True, pos=7))
        self.count(m)
        self.assertIsNotNone(self.room.countdown)
        return self.room.countdown

    def count(self, m, **change):
        message = dict(t="countdown", op="start", item=self.room.current, rev=self.room.rev)
        message.update(change)
        self.server._handlers["countdown"](m, message)

    async def test_launch_standard_play_legacy_and_late_join(self):
        self.assertNotIn("countdown", self.drain(self.legacy, "room")[0])
        self.assertTrue(self.drain(self.host, "room")[0]["countdown"])
        launch = self.launch()
        before = self.room.rev
        self.assertTrue(self.room.paused)
        self.assertFalse(self.drain(self.legacy, "countdown"))
        for m in (self.b, self.join("late")):
            [packet] = self.drain(m, "countdown")
            self.assertTrue(party.valid_countdown(packet))
            self.assertEqual(packet["id"], launch.id)
            self.assertTrue(0 < packet["remaining_ms"] <= 3000)
        with patch("yqk.server.now", return_value=launch.until):
            self.server._finish_countdown(launch)
            self.server._finish_countdown(launch)
        self.assertFalse(self.room.paused)
        self.assertIsNone(self.room.countdown)
        self.assertEqual(self.room.rev, before + 1)
        self.assertEqual(self.room.pos, 7)
        [packet] = self.drain(self.b, "countdown")
        self.assertEqual(packet["remaining_ms"], 0)
        [state] = self.drain(self.legacy, "state")
        self.assertEqual((state["cause"], state["by"], state["pos"]), ("play", self.host.name, 7))

    async def test_countdown_membership_permission_stale_timer_and_rate(self):
        self.count(self.host)
        self.assertIsNone(self.room.countdown)
        self.room.control_mode = "host"
        launch = self.launch()
        self.count(self.b, op="cancel", id=launch.id)
        self.count(self.host, op="cancel", id="0"*16)
        self.count(self.host, op="cancel", id=launch.id, extra=1)
        self.assertIs(self.room.countdown, launch)
        self.count(self.host, op="cancel", id=launch.id)
        self.assertTrue(launch.handle.cancelled())
        self.assertTrue(self.room.paused)
        self.assertIsNone(self.room.countdown)
        self.count(self.legacy)
        self.count(self.b)
        for change in (dict(op="play"), dict(item=6), dict(rev=True), dict(item=5.0),
                       dict(rev=self.room.rev - 1), dict(by="else"), dict(seconds=3)):
            self.count(self.host, **change)
        self.assertIsNone(self.room.countdown)
        self.count(self.host)
        self.server._finish_countdown(launch)
        self.count(self.host, op="cancel", id=launch.id)
        self.assertIsNotNone(self.room.countdown)
        self.room.control_mode = "free"
        self.count(self.b, op="cancel", id=self.room.countdown.id)
        self.assertIsNone(self.room.countdown)
        self.count(self.host)
        self.count(self.host, op="cancel", id=self.room.countdown.id)
        self.count(self.host)
        self.assertIsNone(self.room.countdown)

    async def test_countdown_aborted_by_room_actions(self):
        for f in (lambda: self.server._on_ctl(self.legacy, dict(op="seek", pos=15)),
                  lambda: self.server._on_ctl(self.b, dict(op="pause", pos=10)),
                  lambda: self.server._on_ctl(self.b, dict(op="rate", pos=10, rate=1.5)),
                  lambda: self.server._on_policy(self.host, dict(mode="host")),
                  lambda: self.server._on_report(self.host, dict(view="away", rev=self.room.rev)),
                  lambda: self.server._on_report(self.host, dict(item=5, rev=self.room.rev, buffering=True)),
                  lambda: self.server._set_current(self.room, 6, "h"),
                  lambda: self.server._leave(self.host.conn),
                  lambda: self.send(self.b, REST),
                  lambda: self.join("h")):
            self.setUp()
            launch = self.launch()
            f()
            self.assertIsNone(self.room.countdown)
            self.server._finish_countdown(launch)
            self.assertTrue(self.room.paused)
        self.setUp()
        launch = self.launch()
        self.play()
        before = self.room.rev
        self.server._finish_countdown(launch)
        self.assertFalse(self.room.paused)
        self.assertEqual(self.room.rev, before)

    async def test_countdown_requires_ready_vod_and_fresh_clock(self):
        self.server._on_ctl(self.host, dict(op="pause", pos=1))
        self.count(self.host)
        self.assertIsNone(self.room.countdown)
        self.server._on_report(self.host, dict(item=5, rev=self.room.rev, paused=True, pos=1))
        for name in ("live", "ended"):
            setattr(self.room, name, True)
            self.count(self.host)
            self.assertIsNone(self.room.countdown)
            setattr(self.room, name, False)
        self.room.auto_wait.revision = self.room.rev
        self.count(self.host)
        self.assertIsNone(self.room.countdown)
        self.room.auto_wait.revision = None
        launch = self.launch()
        with patch("yqk.server.now", return_value=launch.until+2):
            self.server._finish_countdown(launch)
        self.assertTrue(self.room.paused)
        self.assertIsNone(self.room.countdown)

    def test_negotiation_owner_return_and_quiet_legacy(self):
        self.assertNotIn("party", self.drain(self.legacy, "room")[0])
        self.assertIs(self.drain(self.host, "room")[0]["party"], True)
        self.send(self.legacy, REST)
        self.assertFalse(self.room.paused)
        self.send(self.b, REST)
        self.assertTrue(self.room.paused)
        key = self.activity.rest["id"]
        self.send(self.host, REST)
        self.send(self.host, dict(op="back", id=key))
        self.assertEqual(self.activity.rest["by"], "b")
        self.send(self.b, dict(op="back", id=key))
        self.send(self.b, dict(op="back", id=key))
        self.assertIsNone(self.activity.rest)
        self.assertTrue(self.room.paused)
        self.assertEqual([m["bell"] for m in self.drain(self.c)], [None, key])
        self.assertFalse(self.drain(self.legacy))

    def test_guest_no_control_and_server_timeout(self):
        self.room.control_mode = "host"
        self.send(self.b, REST, minutes=10, kind="wc")
        self.assertFalse(self.room.paused)
        key, due = self.activity.rest["id"], self.activity.until
        self.server._tick_party(self.room, due - .1)
        self.assertEqual(self.activity.snapshot(self.room, due - .1)["intermission"]["remaining_ms"], 100)
        self.server._tick_party(self.room, due)
        self.server._tick_party(self.room, due+1)
        self.assertEqual([p["bell"] for p in self.drain(self.c)], [None, key])
        self.assertFalse(self.room.paused)

    def test_pause_takes_over_auto_wait(self):
        self.room.paused = True
        self.room.auto_wait.revision = self.room.rev
        self.send(self.host, REST)
        self.assertIsNone(self.room.auto_wait.revision)
        self.assertTrue(self.room.paused)
        self.server._tick_party(self.room, self.activity.until)
        self.assertTrue(self.room.paused)

    def test_cancel_on_play_departure_or_switch_never_rings(self):
        self.send(self.b, REST)
        self.play()
        self.assertIsNone(self.activity.rest)
        self.send(self.b, REST, kind="stretch", minutes=5)
        self.server._leave(self.b.conn)
        self.assertIsNone(self.activity.rest)
        self.assertTrue(self.room.paused)
        self.send(self.c, REST)
        self.assertIsNotNone(self.activity.rest)
        self.server._set_current(self.room, 6, "h")
        self.assertIsNone(self.activity.rest)
        self.assertFalse(any(e["bell"] for e in self.drain(self.host)))

    def test_bingo_lines_permissions_reconnect_and_reset(self):
        self.room.control_mode = "host"
        self.send(self.b, GAME, "bingo")
        key = self.activity.game["id"]
        self.send(self.c, GAME, "bingo")
        self.send(self.c, dict(op="stop", id=key), "bingo")
        self.send(self.c, dict(op="mark", id="0"*16, index=0), "bingo")
        self.assertEqual(key, self.activity.game["id"])
        self.assertFalse(self.activity.masks)
        for i in (0, 4, 8):
            self.send(self.c, dict(op="mark", id=key, index=i), "bingo")
        late = self.join("late")
        card = self.drain(late)[-1]["bingo"]
        self.assertTrue(party.valid_game(card))
        self.assertIn(dict(name="c", mask=273, lines=1), card["players"])
        self.assertNotIn("old", {x["name"] for x in card["players"]})
        self.assertFalse(self.drain(self.legacy))
        self.send(self.c, dict(op="mark", id=key, index=4), "bingo")
        self.assertEqual(self.activity.masks["c"], 257)
        self.server._leave(self.c.conn)
        self.assertNotIn("c", self.activity.masks)
        self.send(self.host, dict(op="stop", id=key), "bingo")
        self.assertIsNone(self.activity.game)
        self.send(self.b, GAME, "bingo")
        self.server._leave(self.b.conn)
        self.assertIsNone(self.activity.game)
        self.assertFalse(self.room.paused)

    def test_rate_limit_and_stale_same_row(self):
        stale = self.room.rev
        self.server._set_current(self.room, 5, "h")
        self.send(self.host, REST, rev=stale)
        self.send(self.host, REST, item=6)
        self.send(self.host, REST, rev=True)
        self.send(self.host, REST, rev=self.room.rev+1)
        self.assertIsNone(self.activity.rest)
        for _ in range(2):
            self.send(self.b, REST)
            self.send(self.b, dict(op="back", id=self.activity.rest["id"]))
        self.send(self.b, REST)
        self.assertIsNone(self.activity.rest)
        self.send(self.host, GAME, "bingo")
        self.assertTrue(self.activity.game)
        for i in range(8):
            self.send(self.host, dict(op="mark", id=self.activity.game["id"], index=i), "bingo")
        self.assertEqual(self.activity.masks["h"], 127)
        self.server._set_current(self.room, 6, "h")
        self.assertIsNone(self.activity.game)
        self.assertFalse(self.activity.masks)

    def test_full_room_coalesces_delivery_without_losing_moves(self):
        self.server._leave(self.legacy.conn)
        seats = [self.host, self.b, self.c] + [self.join("p%d" % i) for i in range(47)]
        for member in seats:
            self.drain(member)
        self.send(self.host, GAME, "bingo")
        key = self.activity.game["id"]
        t = now()
        with patch("yqk.server.now", return_value=t):
            for member in seats:
                for index in (2, 4, 6):
                    self.send(member, dict(op="mark", id=key, index=index), "bingo")
        self.assertTrue(self.activity.dirty)
        self.server._tick_party(self.room, t + .25)
        self.assertFalse(self.activity.dirty)
        for member in seats:
            events = self.drain(member)
            self.assertLessEqual(len(events), 14)
            rows = events[-1]["bingo"]["players"]
            self.assertEqual(50, len(rows))
            self.assertTrue(all(p["mask"] == 84 and p["lines"] == 1 for p in rows))

    def test_validation_and_all_patterns(self):
        for data in (dict(REST, minutes=True), dict(REST, minutes=2.0), dict(REST, kind="!"),
                     dict(REST, by="h"), dict(REST, minutes=3), dict(REST, text="oops")):
            self.send(self.host, data)
        self.assertIsNone(self.activity.rest)
        self.assertFalse(self.room.paused)
        for text in ("", "a"*17, "x\ny", "<b>", "https://example.org", "x/y", "密码", None, [], GAME["cells"][1]):
            self.send(self.host, GAME, "bingo", cells=[text]+GAME["cells"][1:])
        self.assertIsNone(self.activity.game)
        for bad in (True, 9, -1, 2.0, {}, None):
            self.assertFalse(party.valid_command("bingo", dict(op="mark", id=KEY, index=bad)))
        for bits in range(512):
            expected = sum(all(bits & (1 << i) for i in row) for row in
                           ((0,1,2), (3,4,5), (6,7,8), (0,3,6), (1,4,7), (2,5,8), (0,4,8), (2,4,6)))
            self.assertEqual(expected, party.lines(bits))


class Desktop(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        b = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        s = self.s = SyncPlugin()
        await s.on_enable(Mock(bridge=b, data_dir=tmp.name))
        s._desktop = s.joined = s.synced = True
        s.net = Mock(connected=True)
        s.items, s.current, s.loaded_item = [ITEM], 5, 5
        s._room_session = "session"
        s.members = {"a": {}, "b": {}}
        s._room_features({"party": True})
        s.rs.update(pos=9, rev=3, paused=True)
        self.msg = dict(t="party", item=5, bingo=None, bell=None, intermission=dict(
            id=KEY, by="b", kind="food", total_ms=120000, remaining_ms=101000))

    async def test_countdown_bridge_permissions_and_clock(self):
        s = self.s
        args = dict(op="start", room_session="session", room_item_id="5")
        self.assertFalse(s.get_ui_state()["countdown_available"])
        with self.assertRaises(BridgeError):
            await s.on_call("room.countdown", args)
        s._room_features(dict(countdown=True))
        self.assertTrue(s.get_ui_state()["countdown_available"])
        s.owner, s.my_name, s.control_mode = "a", "b", "host"
        with self.assertRaises(BridgeError):
            await s.on_call("room.countdown", args)
        s.control_mode = "free"
        with self.assertRaises(BridgeError):
            await s.on_call("room.countdown", args)
        s.m["pause"] = s.bridge.frame_ready = True
        s.bridge.pos = 9
        s.net.server_now.return_value = 100
        for bad in (dict(op="cancel"), dict(room_session="old"), dict(room_item_id=5), dict(until=0)):
            with self.assertRaises(BridgeError):
                await s.on_call("room.countdown", dict(args, **bad))
        s.net.send.assert_not_called()
        await s.on_call("room.countdown", args)
        s.net.send.assert_called_with(dict(t="countdown", item=5, rev=3, op="start"))
        packet = dict(t="countdown", item=5, rev=3, id=KEY, by="a", until=102.5, remaining_ms=3000)
        for bad in (dict(item=6), dict(rev=2), dict(id="wrong"), dict(by="unknown"), dict(remaining_ms=3001),
                    dict(remaining_ms=True), dict(extra=0), dict(until=float("nan")), dict(until=99)):
            await s._on_server(dict(packet, **bad))
        self.assertIsNone(s.get_ui_state()["countdown"])
        with patch("yqk.plugins.room_extras.now", return_value=1):
            await s._on_server(packet)
            s._changed()
        s.ctx.emit_plugin_event.reset_mock()
        with patch("yqk.plugins.room_extras.now", return_value=2):
            self.assertEqual(s.get_ui_state()["countdown"],
                             dict(id=KEY, by="a", total_ms=3000, remaining_ms=1500))
            s._changed()
            s.ctx.emit_plugin_event.assert_not_called()
            await s.on_call("room.countdown", dict(args, op="cancel", id=KEY))
            s.net.send.assert_called_with(dict(t="countdown", item=5, rev=3, id=KEY, op="cancel"))
            await s._on_server(dict(packet, remaining_ms=0))
            self.assertIsNone(s.get_ui_state()["countdown"])

    async def test_session_legacy_and_invalid_outbound(self):
        s = self.s
        args = dict(REST, room_session="session", room_item_id="5")
        for bad in (dict(minutes=8), dict(room_session="old"), dict(room_item_id=5), dict(junk=True)):
            with self.assertRaises(BridgeError):
                await s.on_call("room.intermission", dict(args, **bad))
        s.net.send.assert_not_called()
        await s.on_call("room.intermission", args)
        s.net.send.assert_called_once_with(dict(REST, t="intermission", rev=3, item=5))
        await s.on_call("room.bingo", dict(GAME, room_session="session", room_item_id="5"))
        s.net.send.assert_called_with(dict(GAME, t="bingo", rev=3, item=5))
        s._room_features({})
        self.assertFalse(s.get_ui_state()["party"])
        with self.assertRaises(BridgeError):
            await s.on_call("room.intermission", args)
        await s._on_server(self.msg)
        self.assertIsNone(s.get_ui_state()["intermission"])

    async def test_timer_projection_bell_once_no_churn(self):
        s = self.s
        with patch("yqk.plugins.room_extras.now", return_value=15):
            await s._on_server(self.msg)
            s._changed()
        s.ctx.emit_plugin_event.reset_mock()
        with patch("yqk.plugins.room_extras.now", return_value=16):
            self.assertEqual(s.get_ui_state()["intermission"]["remaining_ms"], 100000)
            s._changed()
        s.ctx.emit_plugin_event.assert_not_called()
        done = dict(self.msg, intermission=None, bell=KEY)
        await s._on_server(dict(done, item=6))
        s.ctx.emit_plugin_event.assert_not_called()
        await s._on_server(done)
        await s._on_server(done)
        s.ctx.emit_plugin_event.assert_called_once_with("room.bell", dict(
            by="b", room_session="session", room_item_id="5", id=KEY))
        self.assertIsNone(s.get_ui_state()["intermission"])

    async def test_invalid_inbound(self):
        s = self.s
        p = dict(name="b", mask=7, lines=1)
        game = dict(id=KEY, by="b", players=[p], theme="anime", cells=GAME["cells"])
        for change in (dict(total_ms=99), dict(remaining_ms=True), dict(kind="bad"), dict(priv="bad")):
            await s._on_server(dict(self.msg, intermission=dict(self.msg["intermission"], **change)))
        for change in (dict(theme="unknown"), dict(cells=[]), dict(players=[p,p]),
                       dict(players=[dict(p, mask=True)]), dict(players=[dict(p, lines=0)])):
            await s._on_server(dict(self.msg, bingo=dict(game, **change)))
        self.assertIsNone(s.get_ui_state()["intermission"])
        self.assertIsNone(s.get_ui_state()["bingo"])
        await s._on_server(dict(self.msg, bingo=game))
        self.assertEqual(s.get_ui_state()["bingo"], game)


if __name__ == "__main__":
    unittest.main()
