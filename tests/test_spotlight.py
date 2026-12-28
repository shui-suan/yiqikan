"""Offline coverage of the negotiated spotlight poll, gestures and next-up cursor."""
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import spotlight
from yqk.common import PROTO_VERSION, BridgeError, decode, now
from yqk.plugins.room_api import RoomApi
from yqk.server import Server, Conn


def drain(member):
    c = member.conn
    out = []
    while not c.queue.empty():
        b = c.queue.get_nowait()
        if b:
            c.queued_bytes -= len(b)
            out.append(decode(b))
    return out


class Light(TestCase):
    def join(self, name, support=True):
        c = Conn(None, Mock())
        msg = dict(name=name, sid=name + "_SID", room="light", v=PROTO_VERSION, spotlight=support,
                   afterglow=True, chain=True, ballot=True, spire=True, coop=True)
        self.assertTrue(self.s._accept_hello(c, msg, "nonce"))
        return c.member

    def setUp(self):
        self.s = Server()
        self.a, self.b = self.join("Host"), self.join("Guest")
        self.r = self.a.room
        self.p = self.r.spotlight
        self.r.items = [dict(id=i, kind="url", by="Host", title=str(i),
                             uri=f"https://www.bilibili.com/video/av{i}/") for i in range(1, 9)]
        self.r.current, self.r.next_id = 1, 9
        drain(self.a)
        drain(self.b)

    def apply(self, member, op, **args):
        changed = self.p.apply(member, dict(dict(round=self.p.turn, op=op), **args))
        state = self.p.state(member)
        self.assertIsNotNone(spotlight.read_state(state), state)
        return changed

    def wire(self, member, op, **args):
        self.s._on_spotlight(member, dict(dict(round=self.p.turn, t="spotlight", op=op), **args))

    def unanimous(self):
        self.apply(self.a, "start", ids=[2, 8])
        self.apply(self.a, "pick", choice=2)
        self.apply(self.b, "pick", choice=2)

    def step(self):
        self.s._on_pl_next(self.a, {"from": self.r.current})
        return self.r.current

    def finish(self, repeat="off", auto=True):
        t = self.r.at = now()
        self.r.paused, self.r.pos = False, 40
        self.a.report = dict(item=self.r.current, rev=self.r.rev, at=t, view=None, buffering=False,
                             file={"dur": 40}, pos=40, auto_next=auto, repeat=repeat)
        self.s._finish(self.a, t)

    def test_default_candidates_and_consensus(self):
        orig = deepcopy(self.r.items)
        self.apply(self.a, "start")
        self.assertEqual(self.p.ids, [2, 3, 4, 5, 6, 7])
        self.apply(self.b, "pick", choice=1)
        self.assertFalse(self.apply(self.b, "pick", choice=1))
        self.apply(self.b, "pick", choice=4)
        self.apply(self.a, "pick", choice=4)
        self.assertEqual((self.r.current, self.p.pending, self.p.result["duration_ms"]), (1, 5, 0))
        self.assertEqual([self.step() for _ in range(7)], [5, 2, 3, 4, 6, 7, 8])
        self.assertEqual(self.r.items, orig)
        self.assertFalse(self.p.has_next(self.r))

    def test_override_at_physical_end_and_repeat_draw(self):
        self.unanimous()
        self.s._on_pl_select(self.a, {"id": 8})
        self.assertEqual(self.p.state(self.a)["next_id"], 2)
        self.apply(self.a, "start")
        self.assertEqual(self.p.ids, [2, 3, 4, 5, 6, 7])
        self.apply(self.a, "pick", choice=3)
        self.apply(self.b, "pick", choice=3)
        self.assertEqual([self.step() for _ in range(6)], [4, 2, 3, 5, 6, 7])
        self.assertEqual(self.step(), 7)
        self.s._on_pl_next(self.a, {"from": 7, "loop": True})
        self.assertEqual(self.r.current, 1)

    def test_default_wrap_and_lobby(self):
        self.r.current = 7
        self.apply(self.a, "start")
        self.assertEqual(self.p.ids[0], 8)
        self.apply(self.a, "cancel")
        self.r.current = None
        self.apply(self.a, "start")
        self.apply(self.b, "pick", choice=2)
        self.apply(self.a, "resolve")
        self.assertEqual([self.step(), self.step()], [2, 1])

    def test_insert_during_detour_preserves_explicit_position(self):
        self.unanimous()
        self.assertEqual(self.step(), 8)
        self.r.items.insert(2, dict(self.r.items[0], id=9))
        self.r.next_id = 10
        self.p.playlist_changed(self.r, "add", False)
        self.assertEqual(self.p.tail, [2, 9, 3, 4, 5, 6, 7])
        self.s._on_pl_select(self.a, {"id": 4})
        self.assertIsNone(self.p.tail)
        self.assertEqual(self.step(), 5)

    def test_full_room_and_slow_receiver(self):
        peers = [self.a, self.b] + [self.join("Other%d" % i) for i in range(48)]
        self.wire(self.a, "start")
        for member in peers:
            drain(member)
        for _ in range(32):
            self.b.conn.send({"t": "busy"})
        self.wire(self.a, "cursor", x=1, y=0)
        self.assertEqual(len(drain(self.b)), 32)
        self.assertEqual(drain(self.a)[0]["t"], "spotlight_signal")
        for member in peers:
            self.wire(member, "pick", choice=6)
        self.assertEqual(self.p.pending, 7)
        for member in peers:
            self.assertFalse(member.conn.closed)
            final = drain(member)[-1]["spotlight"]
            self.assertIsNotNone(spotlight.read_state(final))
            self.assertEqual(final["voters"][5], list(range(1, 51)))
            self.assertNotIn("_SID", str(final))

    def test_empty_timeout_obeys_end_preference(self):
        for mode, expected in (("off", 2), ("single", 1)):
            self.setUp()
            self.apply(self.a, "start")
            self.finish(mode)
            self.assertTrue(self.r.ended)
            self.s._tick_spotlight(self.r, self.p.until + 0.01)
            self.assertEqual((self.r.current, self.r.paused, self.p.phase), (expected, False, "idle"))

    def test_draw_defers_real_eof_and_legacy_cannot_interrupt(self):
        prev = self.join("Old", False)
        self.wire(self.a, "start")
        self.wire(self.a, "pick", choice=1)
        self.wire(self.b, "pick", choice=2)
        self.finish()
        with patch("yqk.coop_map.secrets.randbelow", return_value=1):
            self.wire(self.a, "resolve")
        self.assertEqual((self.p.result["duration_ms"], self.p.pending), (1800, 3))
        self.s._tick_spotlight(self.r, self.p.until - 0.05)
        for v in (False, True):
            self.s._on_pl_next(prev, {"from": 1, "autoplay": v})
        self.assertEqual(self.r.current, 1)
        with patch("yqk.server.now", return_value=self.p.until + 0.01):
            self.s._tick_spotlight(self.r, self.p.until + 0.01)
        self.assertEqual((self.r.current, self.r.paused), (3, False))
        self.assertFalse(any("spotlight" in str(msg) for msg in drain(prev)))

    def test_pause_no_stale_autoplay(self):
        self.unanimous()
        self.finish(auto=False)
        self.s._on_pl_next(self.a, {"from": 1, "autoplay": True})
        self.assertTrue(self.r.ended)
        self.assertEqual(self.r.current, 1)
        self.apply(self.a, "cancel")
        self.apply(self.a, "start")
        self.finish()
        self.apply(self.b, "pick", choice=4)
        self.r.selection_rev += 1
        self.s._tick_spotlight(self.r, self.p.until + 1)
        self.assertEqual(self.r.current, 1)

    def test_weighted_tickets_and_no_rerolls(self):
        c = self.join("Third")
        for ticket, win in enumerate((1, 1, 2)):
            self.apply(self.a, "start", ids=[2, 4, 6])
            for peer, choice in ((self.a, 1), (self.b, 1), (c, 2)):
                self.apply(peer, "pick", choice=choice)
            with patch("yqk.coop_map.secrets.randbelow", return_value=ticket) as rng:
                self.apply(self.a, "resolve")
                rng.assert_called_once_with(3)
            res = self.p.result
            self.assertEqual(res["winner"], win)
            self.assertEqual((res["seed"] + res["steps"]) % 3 + 1, win)
            self.assertEqual(self.p.state(c)["result"], res)
            with self.assertRaises(BridgeError):
                self.apply(self.a, "resolve")
            self.apply(self.a, "cancel")

    def test_guards_and_stale_round(self):
        old = self.p.turn
        for ids in ([1, 2], [2, 9], [3], [2, 2], [2, True], [2, 3.0], list(range(2, 9))):
            with self.assertRaises(BridgeError):
                self.apply(self.a, "start", ids=ids)
        with self.assertRaises(BridgeError):
            self.apply(self.b, "start")
        self.apply(self.a, "start")
        with self.assertRaises(BridgeError):
            self.apply(self.a, "resolve")
        for fields in (dict(choice=2, round=old), dict(choice=True), dict(choice=0),
                       dict(choice=7), dict(choice=2, seat=2)):
            with self.assertRaises(BridgeError):
                self.apply(self.a, "pick", **fields)
        for op in ("resolve", "cancel"):
            with self.assertRaises(BridgeError):
                self.apply(self.b, op)

    def test_pending_approval_and_late_spectator(self):
        self.apply(self.a, "start")
        self.apply(self.b, "pick", choice=2)
        self.s._leave(self.b.conn)
        self.assertFalse(self.p.picks)
        newcomer = self.join("Late")
        self.assertFalse(self.p.state(newcomer)["eligible"])
        with self.assertRaises(BridgeError):
            self.apply(newcomer, "pick", choice=1)
        back = self.join("Guest")
        self.assertEqual(self.p.state(back)["me"], 2)
        self.assertIsNone(self.p.state(back)["picked"])
        self.s._leave(self.a.conn)
        self.assertEqual(self.p.phase, "idle")

    def test_gestures_are_bounded_and_never_steal_a_vote(self):
        self.wire(self.a, "start")
        self.wire(self.a, "pick", choice=3)
        drain(self.b)
        self.wire(self.a, "pull", target=2)
        self.wire(self.a, "pull", target=2)
        msg, = drain(self.b)
        event = spotlight.read_event(msg["signal"], self.p.state(self.b))
        self.assertEqual((event["choice"], event["target"], event["ttl_ms"]), (3, 2, 900))
        self.assertIsNone(self.p.state(self.b)["picked"])
        self.assertIsNone(spotlight.read_event(dict(event, choice=1), self.p.state(self.b)))
        for fields in (dict(x=True, y=0), dict(x=-0.1, y=0), dict(x=1, y=1, msg="abc"),
                       dict(x=0, y=0, seat=1), dict(x=0, y=2), dict(x=1, y=1, round="old")):
            self.wire(self.a, "cursor", **fields)
        self.wire(self.a, "stroke", points=[[0, 0]] * 25)
        self.wire(self.a, "pull", target=1)
        self.assertEqual(drain(self.b), [])
        self.wire(self.a, "cursor", x=0.12345678, y=0.5)
        self.assertEqual(drain(self.b)[0]["signal"]["x"], 0.1235)
        self.apply(self.a, "cancel")
        self.assertIsNone(spotlight.read_event(event, self.p.state(self.b)))

    def test_votes_cannot_smuggle_fields(self):
        self.unanimous()
        good = self.p.state(self.b)
        for change in (dict(name="extra"), dict(votes=[0, 1]), dict(voters=[[], [1, 1]]),
                       dict(me=True), dict(picked=2.0), dict(until=float("inf")),
                       dict(pending=4, next_id=4), dict(result=dict(good["result"], seed=True)),
                       dict(result=dict(good["result"], duration_ms=1))):
            self.assertIsNone(spotlight.read_state(dict(good, **change)))

    def test_playlist_change_and_mutual_exclusion(self):
        for activity, phase in (("coop", "choosing"), ("spire", "watching"), ("ballot", "open"),
                                ("chain", "active")):
            obj = getattr(self.r, activity)
            prior, obj.phase = obj.phase, phase
            with self.assertRaises(BridgeError):
                self.apply(self.a, "start")
            obj.phase = prior
        self.unanimous()
        self.p.playlist_changed(self.r, "title", False)
        self.assertEqual(self.p.pending, 8)
        self.r.items.pop()
        self.p.playlist_changed(self.r, "remove", False)
        self.assertEqual(self.p.phase, "idle")
        self.assertEqual(self.step(), 2)

    def test_bridge_session_and_old_server(self):
        api = RoomApi()
        api._in_room = lambda: True
        api._desktop, api._room_session, api.owner, api.my_name = True, "valid", "Host", "Host"
        api._spotlight = None
        api.net = Mock()
        api._tell = Mock()
        query = dict(op="get", room_session="valid")
        with self.assertRaises(BridgeError):
            asyncio.run(api._do_spotlight(query))
        api._spotlight = self.p.state(self.a)
        api.net.server_now.return_value = None
        self.assertIsNone(asyncio.run(api._do_spotlight(query))["remaining_ms"])
        with self.assertRaises(BridgeError):
            asyncio.run(api._do_spotlight(dict(query, room_session="expired")))
        api._tell.assert_not_called()
        asyncio.run(api._do_spotlight(dict(query, op="start", round=self.p.turn)))
        api._tell.assert_called_once_with({"t": "spotlight", "op": "start", "round": self.p.turn})


if __name__ == "__main__":
    main()
