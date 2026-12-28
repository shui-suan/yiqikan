"""Screening routes: private pools, frozen seats, queue atomicity and mixed clients."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import spire_map as spire
from yqk.common import BridgeError, MAX_LINE, PROTO_VERSION, decode, encode
from yqk.server import Conn, Server

PUBLIC = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
OTHER = "https://www.youtube.com/watch?v=abcdefghijk"


def layer(kind, *ids):
    return dict(kind=kind, ids=list(ids))


def drain(m):
    conn = m.conn
    packets = []
    while not conn.queue.empty():
        packet = conn.queue.get_nowait()
        if packet:
            conn.queued_bytes -= len(packet)
            packets.append(decode(packet))
    return packets


class Local(TestCase):
    def setUp(self):
        self.board = spire.Spire()
        self.items = [dict(id="it_a", kind="file", name="Private.mkv", local_path="C:/Private.mkv"),
                      dict(id="it_b", kind="url", uri=PUBLIC, title="春日"),
                      dict(id="it_c", kind="url", uri=OTHER, title="晚风"),
                      dict(id="it_d", kind="url", uri=PUBLIC + "?p=3", title="星光")]
        self.layers = [layer("watch", "it_a"), layer("fork", "it_b", "it_c"), layer("blind", "it_d")]

    def move(self, op, **args):
        state = self.board.solo(dict(dict(round=self.board.turn, op=op), **args), self.items)
        self.assertEqual(state, spire.read_state(state, local=True))
        return state

    def finish(self):
        self.move("start", layers=self.layers)
        self.move("resolve")
        self.move("complete")
        self.move("pick", choice=2)
        self.move("resolve")
        self.move("complete")
        self.move("resolve")
        return self.move("complete")

    def test_receipt_never_includes_private_files_links_or_hidden_ids(self):
        original = deepcopy(self.items)
        end = self.finish()
        self.assertEqual(original, self.items)
        self.assertEqual("finished", end["phase"])
        self.assertEqual(dict(star=1, compass=1, moon=1), end["relics"])
        self.assertEqual("it_c", end["path"][1]["selected"])
        self.assertEqual("it_b", end["path"][1]["skipped"])
        report = spire.report(end, self.items)
        taken, missed = report.split("## 遗憾岔路")
        self.assertIn("晚风", taken)
        self.assertIn("星光", taken)
        self.assertIn("春日", missed)
        self.assertIn("罗盘 × 1", missed)
        for secret in ("Private", "it_", "https", "BV1", "p=3", ".mkv"):
            self.assertNotIn(secret, report)
        self.items[1].update(title="本地独享", local_no_export=True)
        self.items[2].update(uri=OTHER + "&auth=private", title="私密")
        self.items[3].update(title="＜script＞alert(1)")
        safe = spire.report(end, self.items)
        for secret in ("本地独享", "私密", "script", "private"):
            self.assertNotIn(secret, safe)
        self.assertEqual(4, safe.count("影片已隐藏"))
        self.items[3].update(title=None)
        self.assertEqual(safe, spire.report(end, self.items))
        self.assertNotIn("it_", spire.report(end, []))

    def test_local_start_check_and_snapshot_isolation(self):
        self.assertIsNotNone(spire.read_state(self.board.state(), local=True))
        for rows in ([], self.layers[:2], self.layers * 2,
                     self.layers[:2] + [layer("blind")], self.layers[:2] + [layer("watch", "it_c")],
                     self.layers[:2] + [layer("watch", "missing")],
                     self.layers[:2] + [layer("watch", "file:///X.mkv")],
                     self.layers[:2] + [dict(layer("watch", "it_d"), path="x")]):
            with self.assertRaises(BridgeError):
                self.move("start", layers=rows)
            self.assertEqual("idle", self.board.phase)
        old = self.move("start", layers=self.layers)
        self.assertNotIn("it_d", str(old))
        self.layers[0]["ids"].clear()
        old["layers"][0]["ids"].clear()
        stale = self.board.turn
        watch = self.move("resolve")
        self.assertEqual("it_a", watch["path"][0]["selected"])
        with self.assertRaises(BridgeError):
            self.move("complete", round=stale)
        self.move("complete")
        self.assertIsNone(watch["path"][0]["reward"])
        with self.assertRaises(BridgeError):
            self.move("resolve")
        with self.assertRaises(BridgeError):
            spire.report(watch, self.items)
        self.assertEqual("idle", self.move("cancel")["phase"])

    def test_repeat_awards_and_reject_invalid_wire(self):
        for i in range(5):
            self.items.append(dict(id=str(i), kind="file"))
        self.move("start", layers=[layer("watch", str(i)) for i in range(5)])
        for i in range(5):
            self.move("resolve")
            turn = self.board.turn
            end = self.move("complete")
            with self.assertRaises(BridgeError):
                self.move("complete", round=turn)
        self.assertEqual(5, end["relics"]["star"])
        for bad in (None, [], dict(end, phase="choosing"), dict(end, level=True), dict(end, votes=[1, 0]),
                    dict(end, path=[]), dict(end, round="abcd"), dict(end, sid="hidden"),
                    dict(end, relics=dict(end["relics"], star=2)), dict(end, pool=1)):
            self.assertIsNone(spire.read_state(bad, local=True))
        layers = [layer("watch", 1), layer("fork", 2, 3), layer("blind", 4)]
        for row in (layer("watch", 2**53), layer("watch", True), layer("watch", 0), layer("watch", []),
                    layer("watch", "x"), layer("fork", 2), layer("fork", 5, 5), layer("blind", *range(5, 18))):
            with self.assertRaises(BridgeError):
                spire.validate(dict(op="start", round=self.board.turn, layers=layers + [row]))


class Rooms(TestCase):
    def setUp(self):
        self.srv = Server()
        self.a, self.b, self.c = [self.join(name) for name in ("Host", "Friend", "Other")]
        self.room = self.a.room
        self.route = self.room.spire
        self.room.items = [dict(id=i, kind="url", uri=PUBLIC + "?p=" + str(i + 1), by="Original")
                           for i in range(1, 6)]
        self.room.next_id, self.room.current = 6, 2
        self.room.paused, self.room.pos = False, 77.0
        self.layers = [layer("blind"), layer("fork", 3, 4), layer("watch", 1)]

    def join(self, name, sid=None, legacy=False):
        conn = Conn(None, Mock())
        hello = dict(v=PROTO_VERSION, room="cinema", name=name, sid=name + "_SID" if sid is None else sid)
        if not legacy:
            hello["spire"] = True
        self.assertTrue(self.srv._accept_hello(conn, hello, "nonce"))
        return conn.member

    def do(self, m, op, capacity=1000, **kwargs):
        return self.route.apply(m, dict(dict(op=op, round=self.route.turn), **kwargs), capacity)

    def send(self, m, op, **kwargs):
        self.srv._handlers["spire"](m, dict(t="spire", op=op, round=self.route.turn, **kwargs))

    def test_room_eof_preserves_blind_pool_and_blocks_legacy_autoplay_only(self):
        self.send(self.a, "start", layers=self.layers)
        self.send(self.b, "submit", url=OTHER)
        before = self.route.state(self.b)
        rev = self.room.rev
        for peer in (self.a, self.b):
            drain(peer)
        self.srv._on_report(self.a, dict(item=2, rev=rev, pos=77, ended=True, auto_next=True))
        self.assertEqual((2, rev + 1, 0), (self.room.current, self.room.rev, self.room.plrev))
        self.assertEqual(before, self.route.state(self.b))
        self.assertTrue(self.a.report["auto_next"])
        for peer in (self.a, self.b):
            state, = drain(peer)
            self.assertEqual(("state", "pause", 77, True, True),
                             tuple(state[key] for key in ("t", "cause", "pos", "paused", "ended")))
        for autoplay in (True, False):
            self.srv._on_pl_next(self.b, {"from": 2, "autoplay": autoplay})
            self.assertEqual(2, self.room.current)
        self.send(self.a, "resolve")
        self.assertEqual("watching", self.route.phase)
        self.assertEqual(OTHER, self.room.items[2]["uri"])
        self.srv._on_pl_next(self.a, {"from": 2})
        self.assertEqual(self.route.path[-1]["selected"], self.room.current)
        self.assertFalse(self.room.ended)

    def test_watching_blocks_repeat_and_cancel_restores_owner_policy_for_guest_eof(self):
        self.layers[0] = layer("watch", 2)
        self.send(self.a, "start", layers=self.layers)
        self.send(self.a, "resolve")
        before = self.route.state(self.a)
        self.srv._on_report(self.a, dict(view="away", auto_next=True, repeat="single"))
        end = dict(item=2, rev=self.room.rev, pos=77, ended=True)
        self.srv._on_report(self.b, end)
        self.assertEqual((True, True, 77), (self.room.ended, self.room.paused, self.room.pos))
        self.assertEqual(before, self.route.state(self.a))
        self.send(self.a, "cancel")
        self.srv._on_report(self.b, end)  # a late duplicate must not replay the movie
        self.assertTrue(self.room.ended)
        self.srv._on_ctl(self.a, dict(op="play", pos=77))
        self.srv._on_ctl(self.a, dict(op="seek", pos=77))
        self.srv._on_report(self.b, dict(end, rev=self.room.rev))
        self.assertEqual((False, False, 0), (self.room.ended, self.room.paused, self.room.pos))

    def test_finished_route_resumes_playlist_loop(self):
        self.send(self.a, "start", layers=[layer("watch", i) for i in (2, 3, 4)])
        for _ in range(3):
            self.send(self.a, "resolve")
            self.send(self.a, "complete")
        self.assertEqual("finished", self.route.phase)
        self.room.current = 5
        self.srv._on_report(self.a, dict(item=5, rev=self.room.rev, pos=77, ended=True,
                                        auto_next=True, repeat="all"))
        self.assertEqual(1, self.room.current)
        self.assertFalse(self.room.paused)

    def test_private_draw_full_route_old_client_and_clock(self):
        old = self.join("Old", legacy=True)
        guest = self.join("NoSID", sid="")
        before = self.room.state_msg(99.0, "test")
        for peer in (old, guest):
            self.assertNotIn("spire", next(row for row in drain(peer) if row["t"] == "room"))
        self.assertIn("spire", next(row for row in drain(self.a) if row["t"] == "room"))
        self.send(self.a, "start", layers=self.layers)
        self.send(old, "submit", url=OTHER)
        self.send(guest, "submit", url=OTHER)
        self.send(self.b, "submit", url=PUBLIC, title="春日")
        self.send(self.c, "submit", url=OTHER, title="秘密")
        for peer in (self.a, self.b, self.c):
            rows = [row["spire"] for row in drain(peer) if row["t"] == "spire"]
            self.assertEqual(peer is not self.a, rows[-1]["submitted"])
            self.assertEqual(2, rows[-1]["pool"])
            for private in (PUBLIC, OTHER, "秘密", "春日", "_SID", "Friend", "Other"):
                self.assertNotIn(private, str(rows))
        self.assertEqual([], drain(old) + drain(guest))
        with patch.object(spire.secrets, "choice", side_effect=lambda choices: choices[0]):
            self.send(self.a, "resolve")
        for peer in (old, guest):
            only, = drain(peer)
            self.assertEqual("playlist", only["t"])
            self.assertEqual("盲盒", only["items"][2]["by"])
            self.assertEqual(PUBLIC, only["items"][2]["uri"])
            self.assertNotIn(OTHER, str(only))
        self.assertFalse(self.route.entries)
        self.send(self.a, "complete")
        self.send(self.b, "pick", choice=1)
        self.send(self.b, "pick", choice=2)
        self.assertIsNone(self.do(self.b, "pick", choice=2))
        self.send(self.c, "pick", choice=2)
        self.assertEqual([0, 2], self.route.state(self.a)["votes"])
        self.send(self.a, "resolve")
        self.send(self.a, "complete")
        self.send(self.a, "resolve")
        self.send(self.a, "complete")
        self.assertEqual([2, 1, 4, 6, 3, 5], [i["id"] for i in self.room.items])
        self.assertEqual(before, self.room.state_msg(99.0, "test"))
        self.assertEqual(3, self.room.plrev)
        for m in (self.a, self.b, self.c):
            rows = [row["spire"] for row in drain(m) if row["t"] == "spire"]
            for state in rows:
                self.assertIsNotNone(spire.read_state(state))
                self.assertLess(len(encode(state)), MAX_LINE // 8)
            self.assertEqual("finished", rows[-1]["phase"])
            self.assertEqual(dict(star=1, compass=1, moon=1), rows[-1]["relics"])
            self.assertNotIn(OTHER, spire.report(rows[-1], self.room.items))

    def test_hidden_seeds_and_deduplication_without_public_membership_oracle(self):
        self.layers[0] = layer("blind", 5)
        self.do(self.a, "start", layers=self.layers)
        self.assertEqual([], self.route.state(self.a)["layers"][0]["ids"])
        state = self.route.state(self.b)
        state["layers"][0]["ids"] = [5]
        self.assertIsNone(spire.read_state(state))
        self.do(self.a, "submit", url=PUBLIC + "?p=6")
        self.do(self.b, "submit", url=PUBLIC + "?p=6")
        self.do(self.c, "submit", url=PUBLIC + "?p=4")  # another planned level
        self.assertEqual(4, self.route.state(self.b)["pool"])
        with patch.object(spire.secrets, "choice", side_effect=lambda pool: pool[0]) as draw:
            self.do(self.a, "resolve")
            self.assertEqual(1, len(draw.call_args.args[0]))
        self.assertEqual(5, self.route.path[0]["selected"])
        self.assertEqual(5, len(self.room.items))

    def test_reconnect_spectators_owner_change_and_private_pool_erasure(self):
        self.do(self.a, "start", layers=self.layers)
        self.do(self.b, "submit", url=PUBLIC)
        replacement = self.join("Friend")
        self.assertTrue(self.route.state(replacement)["submitted"])
        self.assertIsNone(self.b.conn.member)
        stranger = self.join("Stranger", sid=replacement.sid)
        newer = self.join("Late")
        for m in (replacement, stranger, newer):
            with self.assertRaises(BridgeError):
                self.do(m, "submit", url=OTHER)
            with self.assertRaises(BridgeError):
                self.do(m, "resolve")
        self.assertFalse(self.route.state(stranger)["submitted"])
        turn = self.route.turn
        self.srv._leave(self.a.conn)
        self.assertEqual(("idle", {}, []), (self.route.phase, self.route.entries, self.route.layers))
        self.assertNotEqual(turn, self.route.turn)
        self.assertNotIn(PUBLIC, [it.get("uri") for it in self.room.items])
        self.do(self.room.owner, "start", layers=self.layers)
        self.join(self.room.owner.name, legacy=True)
        self.assertEqual("idle", self.route.phase)

    def test_playlist_full_or_deleted_retry_tie_and_no_double_commit(self):
        self.do(self.a, "start", layers=self.layers)
        self.do(self.b, "submit", url=OTHER)
        before = self.route.state(self.a)
        for capacity, fits in ((5, True), (10, False)):
            with patch.object(self.room, "fits", return_value=fits), self.assertRaises(BridgeError):
                self.do(self.a, "resolve", capacity)
            self.assertEqual(before, self.route.state(self.a))
            self.assertEqual((6, 5), (self.room.next_id, len(self.room.items)))
        self.do(self.a, "resolve")
        self.do(self.a, "complete")
        self.do(self.b, "pick", choice=2)
        self.do(self.c, "pick", choice=1)
        self.room.items.remove(next(row for row in self.room.items if row["id"] == 3))
        with self.assertRaises(BridgeError) as caught:
            self.do(self.a, "resolve")
        self.assertEqual("SPIRE_MISSING", caught.exception.code)
        self.assertEqual([1, 1], self.route.state(self.a)["votes"])
        self.do(self.c, "pick", choice=2)
        stale = self.route.turn
        self.do(self.a, "resolve")
        self.assertEqual(4, self.route.path[-1]["selected"])
        with self.assertRaises(BridgeError):
            self.do(self.a, "complete", round=stale)

    def test_active_routes_and_ballots_do_not_fight_for_next_up(self):
        self.a.conn.ballot = True

        def ballot(op):
            self.srv._on_ballot(self.a, dict(t="ballot", op=op, round=self.room.ballot.turn))

        ballot("start")
        self.send(self.a, "start", layers=self.layers)
        self.assertEqual("ballot_open", drain(self.a)[-1]["code"])
        self.assertEqual("idle", self.route.phase)
        ballot("cancel")
        self.send(self.a, "start", layers=self.layers)
        ballot("start")
        self.assertEqual("spire_active", drain(self.a)[-1]["code"])
        self.send(self.b, "submit", url=OTHER)
        self.send(self.a, "resolve")
        ballot("start")
        self.assertEqual("spire_active", drain(self.a)[-1]["code"])
        self.assertEqual("idle", self.room.ballot.phase)
        self.send(self.a, "cancel")
        ballot("start")
        self.assertEqual("open", self.room.ballot.phase)
        ballot("reveal")
        self.send(self.a, "start", layers=self.layers)
        self.assertEqual("choosing", self.route.phase)

    def test_current_selection_is_a_no_op_and_mixed_room_switch_is_private(self):
        self.layers[0] = layer("watch", self.room.current)
        self.send(self.a, "start", layers=self.layers)
        self.send(self.a, "resolve")
        self.assertEqual(0, self.room.plrev)
        self.send(self.a, "complete")
        self.send(self.b, "pick", choice=2)
        drain(self.b)
        self.srv._on_join(self.b, dict(room="elsewhere"))
        room, = [row for row in drain(self.b) if row["t"] == "room"]
        self.assertEqual("idle", room["spire"]["phase"])
        self.assertNotEqual(self.route.turn, room["spire"]["round"])
        self.send(self.a, "resolve")
        self.assertFalse(drain(self.b))

    def test_full_room_voting_together_all_count_and_tie_goes_left(self):
        for i in range(47):
            self.join("Seat" + str(i))
        self.do(self.a, "start", layers=[layer("fork", 1, 3), layer("watch", 4), layer("blind", 5)])
        for i, peer in enumerate(self.room.members.values()):
            self.do(peer, "pick", choice=1 + i % 2)
        state = self.route.state(self.a)
        self.assertEqual([25, 25], state["votes"])
        self.assertIsNotNone(spire.read_state(state))
        self.do(self.a, "resolve")
        self.assertEqual(1, self.route.path[0]["selected"])

    def test_pool_capacity_and_burst_limit(self):
        peers = [self.join("Member" + str(i)) for i in range(13)]
        self.do(self.a, "start", layers=self.layers)
        for i, m in enumerate(peers[:12]):
            self.do(m, "submit", url=PUBLIC + "?p=" + str(10 + i))
        self.assertEqual(12, self.route.state(self.a)["pool"])
        with self.assertRaises(BridgeError):
            self.do(peers[-1], "submit", url=OTHER)
        self.do(self.a, "resolve")
        self.do(self.a, "complete")
        drain(self.a)
        for i in range(40):
            self.send(self.b, "pick", choice=1 + i % 2)
        self.assertLessEqual(len(drain(self.a)), 17)
        self.assertEqual(1, sum(self.route.state(self.a)["votes"]))

    def test_bad_payloads_never_expose_or_enqueue(self):
        self.do(self.a, "start", layers=self.layers)
        for kwargs in (dict(url=PUBLIC + "?token=secret"), dict(url=PUBLIC, path="secret"),
                       dict(url=PUBLIC, title="邀请码 123"), dict(url=PUBLIC, title="C:/Secret.mkv"),
                       dict(url="javascript:evil()"), dict(url=PUBLIC, anonymous=False),
                       dict(url=PUBLIC, title="y" * 70), dict(url=PUBLIC, title="<script>alert()</script>")):
            with self.assertRaises(BridgeError):
                self.do(self.b, "submit", **kwargs)
        self.assertEqual(0, self.route.state(self.a)["pool"])
        self.send(self.a, "resolve")
        err = drain(self.a)[-1]
        self.assertEqual("spire_empty", err["code"])
        self.assertEqual(5, len(self.room.items))


if __name__ == "__main__":
    main()
