"""No network or desktop needed. Exercise real server joins, state and decisions."""
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import coop_map as coop
from yqk.common import BridgeError, MAX_LINE, PROTO_VERSION, decode, encode
from yqk.plugins.room_api import RoomApi
from yqk.server import Conn, Server
from yqk.spire_client import coop_query

EXTRA = "https://www.youtube.com/watch?v=abcdefghijk"


def layer(kind, *ids):
    return dict(kind=kind, ids=list(ids))


def drain(peer):
    messages = []
    c = peer.conn
    while not c.queue.empty():
        frame = c.queue.get_nowait()
        if frame:
            messages.append(decode(frame))
            c.queued_bytes -= len(frame)
    return messages


class Map(TestCase):
    def join(self, name, sid=None, coop=True):
        conn = Conn(None, Mock())
        hello = dict(v=PROTO_VERSION, room="test", name=name, sid=name + "_SID" if sid is None else sid,
                     spire=True, coop=coop, afterglow=True, ballot=True, chain=True)
        self.assertTrue(self.srv._accept_hello(conn, hello, "nonce"))
        return conn.member

    def setUp(self):
        self.srv = Server()
        self.a, self.b = self.join("Host"), self.join("Guest")
        self.r = self.a.room
        self.map = self.r.coop
        self.r.items = [dict(id=i, kind="url", by="Original", title="电影%d" % i,
                             uri="https://www.bilibili.com/video/av%d/" % i) for i in range(1, 14)]
        self.r.current, self.r.next_id, self.r.pos = 1, 14, 45
        self.r.paused = False
        self.layers = [layer("fork", 2, 3, 4), layer("rest"), layer("blind"), layer("finale", 5)]
        drain(self.a)
        drain(self.b)

    def move(self, peer, op, **fields):
        changed = self.map.apply(peer, dict({"round": self.map.turn, "op": op}, **fields), 1000)
        state = self.map.state(peer)
        self.assertIsNotNone(coop.read_state(state), state)
        return changed

    def wire(self, peer, op, **fields):
        self.srv._handlers["coop"](peer, dict({"t": "coop", "round": self.map.turn, "op": op}, **fields))

    def test_plan_is_not_a_shuffle(self):
        draft = coop_query(dict(op="plan", ids=[3, 12, 4]), None, self.r.items)
        self.assertEqual(draft["layers"], [layer("watch", i) for i in (3, 12, 4)])
        self.assertEqual(coop_query(dict(op="plan", layers=self.layers), None, self.r.items)["layers"], self.layers)
        before = deepcopy(self.r.items)
        self.move(self.a, "start", **draft)
        self.assertEqual(before, self.r.items)
        self.move(self.a, "cancel")
        self.assertEqual(before, self.r.items)
        for bad in ([], [1, True], [1, 1], [200], [1.0], ["2"], list(range(1, 14))):
            with self.assertRaises(BridgeError):
                coop_query(dict(op="plan", ids=bad), None, self.r.items)

    def test_malformed_or_missing_map(self):
        for rows in ([layer("rest")], [layer("fork", 1)], [layer("fork", *range(1, 6))],
                     [layer("blind", 1), layer("watch", 1)], [layer("watch", True)],
                     [layer("watch", 1), layer("rest"), layer("rest"), layer("watch", 2)],
                     [layer("finale", 2), layer("watch", 3)], [layer("watch", 999)],
                     [layer("watch", 2**53)], [layer("watch", 1) | {"title": "<script>"}]):
            with self.assertRaises(BridgeError):
                self.move(self.a, "start", layers=rows)
            self.assertEqual(self.map.phase, "idle")

    def test_weights_exact_tickets_and_animation(self):
        winners = []
        for n in range(6):
            with patch.object(coop.secrets, "randbelow", return_value=n) as random:
                result = coop.draw([2, 0, 3, 1])
                random.assert_called_once_with(6)
            winners.append(result["winner"])
            self.assertEqual((result["seed"] + result["steps"]) % 4, result["winner"] - 1)
            self.assertEqual(1800, result["duration_ms"])
        self.assertEqual(winners, [1, 1, 3, 3, 3, 4])

    def test_votes_changed_only_once_and_legacy_does_not_veto(self):
        old = self.join("Legacy", coop=False)
        drain(old)
        self.wire(self.a, "start", layers=self.layers)
        late = self.join("Late")
        self.assertFalse(self.map.state(late)["eligible"])
        with self.assertRaises(BridgeError):
            self.move(late, "pick", choice=1)
        self.wire(self.a, "pick", choice=1)
        self.wire(self.a, "pick", choice=3)
        self.assertIsNone(self.move(self.a, "pick", choice=3))
        cur = self.map.state(self.b)
        self.assertEqual((cur["votes"], cur["voters"]), ([0, 0, 1], [[], [], [1]]))
        self.wire(self.b, "pick", choice=3)
        outcome = self.map.state(self.a)
        self.assertEqual(outcome["phase"], "watching")
        self.assertEqual(outcome["result"]["weights"], [0, 0, 2])
        self.assertEqual(outcome["result"]["duration_ms"], 0)
        self.assertEqual([i["id"] for i in self.r.items[:5]], [1, 4, 2, 3, 5])
        self.assertEqual((self.r.current, self.r.pos, self.r.paused), (1, 45, False))
        self.assertEqual([m["t"] for m in drain(old) if m["t"] != "members"], ["playlist"])
        with self.assertRaises(BridgeError):
            self.move(self.a, "resolve", round=cur["round"])

    def test_same_identity_replacement_keeps_seat_not_two_votes(self):
        self.move(self.a, "start", layers=self.layers)
        self.move(self.b, "pick", choice=2)
        fresh = self.join("Guest")
        self.assertEqual(self.map.state(fresh)["picked"], 2)
        self.srv._leave(self.b.conn)
        self.assertEqual(self.map.state(fresh)["votes"], [0, 1, 0])
        self.srv._leave(fresh.conn)
        other = self.join("Guest", sid="new")
        self.assertIsNone(self.map.state(other)["me"])
        self.assertFalse(any(self.map.state(self.a)["votes"]))
        self.srv._leave(self.a.conn)
        self.assertEqual(self.map.phase, "idle")

    def test_downgrade_during_vote_does_not_precede_joined(self):
        self.wire(self.a, "start", layers=self.layers)
        self.wire(self.a, "pick", choice=3)
        drain(self.a)
        old = self.join("Guest", coop=False)
        messages = drain(old)
        self.assertEqual([m["t"] for m in messages[:2]], ["joined", "room"])
        self.assertNotIn("coop", messages[1])
        self.assertEqual(self.map.phase, "watching")
        self.assertEqual(self.r.items[1]["id"], 4)
        self.assertEqual([m["t"] for m in drain(self.a)][:2], ["playlist", "coop"])

    def test_host_resolve_missing_and_atomic_failure(self):
        self.move(self.a, "start", layers=self.layers)
        self.move(self.a, "pick", choice=2)
        self.move(self.b, "pick", choice=3)
        with self.assertRaises(BridgeError):
            self.move(self.b, "resolve")
        self.r.items.remove(self.r.items[2])
        before = self.map.state(self.b)
        with self.assertRaises(BridgeError):
            self.move(self.a, "resolve")
        self.assertEqual(self.map.state(self.b), before)
        with self.assertRaises(BridgeError):
            self.move(self.b, "pick", choice=2)
        self.assertEqual(self.map.state(self.b), before)
        self.move(self.a, "pick", choice=3)
        self.assertEqual(self.map.phase, "watching")

    def test_blind_no_redisclosure_or_silent_reveal(self):
        self.move(self.a, "start", layers=[layer("blind")])
        self.move(self.b, "submit", url=EXTRA, title="彩蛋")
        state = self.map.state(self.a)
        self.assertNotIn("彩蛋", str(state))
        self.assertNotIn(EXTRA, str(state))
        with self.assertRaises(BridgeError):
            self.map.apply(self.a, dict(op="resolve", round=self.map.turn), len(self.r.items))
        self.assertEqual(self.map.state(self.a), state)
        self.srv._leave(self.b.conn)
        self.assertFalse(self.map.state(self.a)["pool"])
        with self.assertRaises(BridgeError):
            self.move(self.a, "resolve")

    def test_report_includes_all_forks_without_identifying_viewer(self):
        self.r.items[1].update(title="私人电影.mkv", kind="file")
        self.r.items[2].update(title="https://private.invalid/?pass=1")
        self.move(self.a, "start", layers=self.layers)
        self.move(self.b, "pick", choice=3)
        self.move(self.a, "resolve")
        self.move(self.a, "complete")
        self.assertEqual(self.map.phase, "resting")
        self.move(self.a, "complete")
        self.move(self.b, "submit", url=EXTRA, title="彩蛋")
        self.move(self.a, "resolve")
        self.move(self.a, "complete")
        self.move(self.a, "resolve")
        self.move(self.a, "complete")
        self.srv._leave(self.b.conn)
        state = self.map.state(self.a)
        self.assertNotIn("Guest", str(state))
        text = coop.report(state, self.r.items)
        for s in ("Guest", "Host", "私人", "https", "private", "pass=", "_SID"):
            self.assertNotIn(s, text)
        for s in ("第 1 项", "第 2 项", "电影4", "中场小憩", "彩蛋", "终幕", "遗憾岔路"):
            self.assertIn(s, text)

    def test_eof_and_conflicts(self):
        self.wire(self.a, "start", layers=self.layers)
        self.srv._on_report(self.a, dict(item=1, rev=self.r.rev, pos=self.r.pos, ended=True, auto_next=True))
        self.assertEqual(self.r.current, 1)
        self.assertTrue(self.r.ended)
        self.srv._step(self.a, {"from": 1, "autoplay": True}, 1)
        self.assertEqual(self.r.current, 1)
        self.srv._on_spire(self.a, dict(t="spire", op="start"))
        self.srv._on_ballot(self.a, dict(t="ballot", op="start"))
        self.srv._on_social(self.a, dict(t="chain", op="start"))
        self.assertEqual([m["code"] for m in drain(self.a) if m["t"] == "error"],
                         ["coop_active", "coop_active", "chain_conflict"])

    def test_received_state_rejects_malicious_payload(self):
        self.move(self.a, "start", layers=self.layers)
        self.move(self.a, "pick", choice=2)
        view = self.map.state(self.a)
        for payload in (dict(view, me=True), dict(view, voters=[[1], [1], []], votes=[1, 1, 0]),
                        dict(view, picked=3), dict(view, seats=[{"name": "Host", "seat": 1, "sid": "secret"}]),
                        dict(view, pool=1), dict(view, phase="watching"), dict(view, path=[{}])):
            self.assertIsNone(coop.read_state(payload))
        self.move(self.a, "resolve")
        view = self.map.state(self.b)
        for key, val in (("winner", True), ("seed", -1), ("weights", [0, 0, 1]), ("steps", 50000)):
            bad = deepcopy(view)
            bad["result"][key] = val
            self.assertIsNone(coop.read_state(bad))
        self.assertIsNone(coop.read_state(dict(view, result=None)))
        self.assertIsNone(coop.read_state(dict(view, path=[])))

    def test_name_truncated_at_internal_space_is_a_valid_seat(self):
        guest = self.join("a" * 31 + " xy")
        self.move(self.a, "start", layers=self.layers)
        self.assertEqual(coop.read_state(self.map.state(guest))["me"], 3)

    def test_full_room_votes_and_slow_connections(self):
        peers = [self.a, self.b] + [self.join("成员" + str(n)) for n in range(48)]
        self.wire(self.a, "start", layers=self.layers)
        for peer in peers:
            drain(peer)
        self.b.conn.queued_bytes = MAX_LINE
        self.wire(self.a, "ping", level=1, choice=2)
        self.assertEqual(drain(self.b), [])
        self.assertEqual(drain(self.a)[0]["t"], "coop_signal")
        self.b.conn.queued_bytes = 0
        for peer in peers:
            self.wire(peer, "pick", choice=2)
        self.assertEqual(self.map.state(self.a)["result"]["weights"], [0, 50, 0])
        self.assertTrue(all(not p.conn.closed for p in peers))
        self.assertLess(len(encode(self.map.state(self.a))), MAX_LINE)

    def test_stale_room_and_old_server(self):
        api = RoomApi()
        api._in_room = lambda: True
        api._desktop = True
        api._room_session = "live"
        api._coop = None
        for session, code in [("live", "NO_COOP"), ("stale", "STALE_ROOM")]:
            with self.assertRaises(BridgeError) as e:
                asyncio.run(api._do_coop(dict(op="get", room_session=session)))
            self.assertEqual(e.exception.code, code)


if __name__ == "__main__":
    main()
