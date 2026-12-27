"""Room ballots across consent, reconnects, privacy and mixed versions."""
from pathlib import Path
import sys
from unittest import IsolatedAsyncioTestCase, TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import ballot
from yqk.common import BridgeError, MAX_LINE, PROTO_VERSION, decode, encode
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Server

URL = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
ALT = URL + "?p=2"
NEXT = "https://www.youtube.com/watch?v=abcdefghijk"


def messages(m):
    conn = m.conn
    while not conn.queue.empty():
        packet = conn.queue.get_nowait()
        if packet:
            conn.queued_bytes -= len(packet)
            yield decode(packet)


class Rounds(TestCase):
    def setUp(self):
        self.server = Server()
        self.a, self.b, self.c = [self.join(name) for name in ("Alpha", "Beta", "Gamma")]
        self.room = self.a.room
        self.board = self.room.ballot
        self.do(self.a, "start")

    def join(self, name, sid=None, legacy=False):
        conn = Conn(None, Mock())
        hello = dict(v=PROTO_VERSION, name=name, sid=sid or name + "_SID", room="test")
        if not legacy:
            hello["ballot"] = True
        self.assertTrue(self.server._accept_hello(conn, hello, "nonce"))
        return conn.member

    def do(self, m, op, **kwargs):
        args = {"op": op, "round": self.board.turn, **kwargs}
        return self.board.apply(m, args, 1000)

    def test_anonymous_fields_private_until_owner_reveals(self):
        self.server._on_ballot(self.b, dict(t="ballot", op="submit", round=self.board.turn, url=URL))
        self.assertEqual([], self.room.items)
        self.assertEqual(0, self.room.plrev)
        seen = list(messages(self.a))[-1]
        self.assertEqual("ballot", seen["t"])
        self.assertNotIn("Beta", str(seen))
        self.assertNotIn("_SID", str(seen))
        self.assertIsNone(seen["ballot"]["submitted"])
        self.assertEqual(1, list(messages(self.b))[-1]["ballot"]["submitted"])
        self.do(self.c, "submit", url=ALT, title="第二集", anonymous=False)
        self.do(self.c, "pick", id=1)
        self.assertEqual([None, "Gamma"], [i["by"] for i in self.board.state(self.a)["items"]])
        for op in ballot.HOST_OPS:
            with self.assertRaises(BridgeError):
                self.do(self.b, op)
        self.assertTrue(self.do(self.a, "reveal"))
        self.assertEqual("Beta", self.board.state(self.c)["items"][0]["by"])
        self.assertEqual("Beta", self.room.items[0]["by"])
        self.assertIsNone(self.room.current)
        self.assertTrue(self.room.paused)
        self.assertEqual(0, self.room.rev)

    def test_legacy_never_receives_ballot_traffic_only_normal_queue(self):
        old = self.join("Old", legacy=True)
        snapshot = next(msg for msg in messages(old) if msg["t"] == "room")
        self.assertNotIn("ballot", snapshot)
        list(messages(old))
        for m, op, args in ((old, "pick", {"id": 1}), (self.b, "submit", {"url": URL}),
                             (self.c, "pick", {"id": 1})):
            self.server._on_ballot(m, dict(t="ballot", round=self.board.turn, op=op, **args))
        self.assertEqual([], list(messages(old)))
        self.server._on_ballot(self.a, dict(t="ballot", round=self.board.turn, op="reveal"))
        one, = messages(old)
        self.assertEqual("playlist", one["t"])
        self.assertEqual(URL, one["items"][0]["uri"])
        self.assertIsNone(one["current"])
        self.assertEqual(1, self.room.plrev)

    def test_reconnect_changing_name_sid_or_cloning_socket_no_extra_vote(self):
        self.do(self.a, "submit", url=URL)
        self.do(self.b, "submit", url=ALT)
        self.do(self.b, "ban", id=1)
        self.do(self.b, "pick", id=2)
        # SID replacement before the old half-dead transport leaves.
        newer = self.join("Beta")
        self.assertIsNone(self.b.conn.member)
        self.assertEqual(1, self.board.state(newer)["banned"])
        self.server._leave(newer.conn)
        again = self.join("Beta")
        self.do(again, "pick", id=2)
        self.assertEqual(1, self.board.state(self.c)["items"][1]["votes"])
        for member in (again, self.join("Other", "Beta_SID"), self.join("Late")):
            with self.assertRaises(BridgeError):
                self.do(member, "ban", id=2)
            with self.assertRaises(BridgeError):
                self.do(member, "submit", url=NEXT)
        self.server._leave(again.conn)
        outsider = self.join("Beta", "new_SID")
        self.assertFalse(self.board.state(outsider)["eligible"])
        self.assertIsNone(self.board.state(outsider)["picked"])
        with self.assertRaises(BridgeError):
            self.do(outsider, "pick", id=2)

    def test_owner_departure_does_not_reveal_entrants(self):
        self.do(self.b, "submit", url=URL)
        old = self.board.turn
        self.server._leave(self.a.conn)
        self.assertIs(self.room.owner, self.b)
        self.assertNotEqual(old, self.board.turn)
        self.assertEqual("idle", self.board.phase)
        self.assertEqual([], self.board.rows)
        self.assertEqual([], self.room.items)
        self.do(self.b, "start")
        with self.assertRaises(BridgeError):
            self.do(self.b, "reveal", round=old)
        self.do(self.b, "cancel")
        self.assertEqual("idle", self.board.phase)

    def test_deduplicated_recast_and_veto(self):
        self.do(self.b, "submit", url=URL)
        for member, url in ((self.b, ALT), (self.c, URL)):
            with self.assertRaises(BridgeError):
                self.do(member, "submit", url=url)
        self.do(self.c, "submit", url=ALT)
        self.do(self.b, "pick", id=1)
        self.do(self.b, "pick", id=2)
        self.do(self.b, "pick", id=2)
        self.assertEqual([0, 1], [x["votes"] for x in self.board.state(self.a)["items"]])
        self.do(self.c, "ban", id=2)
        self.assertFalse(self.board.picks)
        with self.assertRaises(BridgeError):
            self.do(self.c, "ban", id=1)
        with self.assertRaises(BridgeError):
            self.do(self.a, "pick", id=2)
        self.do(self.b, "pick", id=1)
        self.do(self.a, "reveal")
        self.assertEqual(URL, self.room.items[0]["uri"])

    def test_tie_submission_order_separate_rounds_and_duplicate_reveal(self):
        self.do(self.b, "submit", url=URL)
        self.do(self.c, "submit", url=ALT)
        self.do(self.b, "pick", id=2)
        self.do(self.c, "pick", id=1)
        old = self.board.turn
        self.do(self.a, "reveal")
        self.assertEqual(1, self.board.winner)
        self.do(self.a, "start")
        self.assertFalse(self.board.rows or self.board.bans or self.board.picks)
        with self.assertRaises(BridgeError):
            self.do(self.a, "reveal", round=old)
        self.assertEqual(1, len(self.room.items))

    def test_no_votes_and_all_vetoed(self):
        for ban in (False, True):
            self.do(self.b, "submit", url=URL)
            if ban:
                self.do(self.a, "pick", id=1)
                self.do(self.b, "ban", id=1)
            self.assertFalse(self.do(self.a, "reveal"))
            self.assertIsNone(self.board.winner)
            self.assertEqual([], self.room.items)
            self.do(self.a, "start")

    def test_full_queue_keeps_round_open_and_anonymous_until_retry(self):
        self.do(self.c, "submit", url=URL)
        self.do(self.c, "pick", id=1)
        old = self.board.turn
        for cap, fits in ((0, True), (1000, False)):
            with patch.object(self.room, "fits", return_value=fits), self.assertRaises(BridgeError):
                self.board.apply(self.a, {"op": "reveal", "round": old}, cap)
            self.assertEqual("open", self.board.phase)
            self.assertIsNone(self.board.state(self.b)["items"][0]["by"])
            self.assertEqual(([], 1), (self.room.items, self.room.next_id))
        self.assertTrue(self.do(self.a, "reveal"))

    def test_existing_movie_before_current_moves_after_without_duplicate(self):
        self.room.items = [dict(id=i, kind="url", uri=url, by="Original")
                           for i, url in enumerate((URL, ALT, NEXT), 1)]
        self.room.next_id, self.room.current = 4, 2
        with self.assertRaises(BridgeError):
            self.do(self.b, "submit", url=ALT)
        self.do(self.b, "submit", url=URL)
        self.do(self.c, "pick", id=1)
        self.assertTrue(self.do(self.a, "reveal"))
        self.assertEqual([2, 1, 3], [i["id"] for i in self.room.items])
        self.assertEqual("Original", self.room.items[1]["by"])
        self.assertEqual(4, self.room.next_id)
        self.assertEqual(2, self.room.current)

    def test_payload_limits_and_wire_rate(self):
        self.do(self.a, "cancel")
        people = [self.join("Late" + str(i)) for i in range(13)]
        self.do(self.a, "start")
        for i, member in enumerate(people[:12]):
            self.do(member, "submit", url=URL + "?p=" + str(i + 2), title="映" * 60)
        with self.assertRaises(BridgeError):
            self.do(people[12], "submit", url=NEXT)
        self.assertLess(len(encode(self.board.state(self.a))), MAX_LINE // 8)
        list(messages(self.c))
        for i in range(40):
            self.server._on_ballot(self.b, dict(t="ballot", op="pick", round=self.board.turn, id=i % 2 + 1))
        self.assertLessEqual(len(list(messages(self.c))), 6)
        self.assertEqual(1, len(self.board.picks))

    def test_duplicate_retry_has_no_fanout_and_busy_room_can_still_cancel(self):
        self.do(self.a, "submit", url=URL)
        self.do(self.b, "pick", id=1)
        list(messages(self.c))
        self.server._on_ballot(self.b, dict(t="ballot", op="pick", id=1, round=self.board.turn))
        self.assertEqual([], list(messages(self.c)))
        self.board.limit.tokens = 0
        self.board.limit.rate = 0
        with self.assertRaises(BridgeError):
            self.do(self.c, "pick", id=1)
        self.do(self.a, "cancel")
        self.assertEqual("idle", self.board.phase)

    def test_untrusted_responses_filtered_before_ui(self):
        self.do(self.b, "submit", url=NEXT)
        data = self.board.state(self.a)
        for bad in (None, [], {}, dict(data, extra="secret"), dict(data, round=[]), dict(data, winner=1),
                    dict(data, items=[dict(data["items"][0], author="secret")]),
                    dict(data, items=[dict(data["items"][0], url="file:///secret")]),
                    dict(data, items=[dict(data["items"][0], votes=True)])):
            self.assertIsNone(ballot.read_state(bad))
        self.assertEqual(data, ballot.read_state(data))


class Desktop(IsolatedAsyncioTestCase):
    async def test_bad_input_stale_and_legacy_never_send(self):
        plugin = SyncPlugin()
        plugin._desktop = plugin.joined = True
        plugin.owner, plugin.my_name = "owner", "guest"
        plugin.current, plugin.items = None, []
        plugin._room_session = "session"
        plugin.net = Mock(connected=True)
        good = dict(room_session="session", op="submit", url=URL, round="a" * 16)
        plugin._ballot = None
        with self.assertRaises(BridgeError):
            await plugin.on_call("room.ballot", good)
        plugin._ballot = dict(phase="open", round=good["round"], eligible=True, items=[], submitted=None)
        for extra in (dict(room_session="old"), dict(round="b" * 16), dict(anonymous=1),
                      dict(url=URL + "?p=1"), dict(url=URL + "?p=2&token=secret"),
                      dict(url=ALT + "#x"), dict(url=URL + "\n"), dict(url="https://localhost/"),
                      dict(url=NEXT + "&t=30"), dict(url="file:///movie.mkv"),
                      dict(title="C:\\private.mkv"), dict(title="YQK2-private"), dict(title="x" * 61),
                      dict(title="<svg>"), dict(title="A\u202eB"), dict(title="token=test"),
                      dict(title="\udfff"), dict(path="secret"), dict(t="pl_add"), dict(op="pick", id=True)):
            with self.assertRaises(BridgeError):
                await plugin.on_call("room.ballot", dict(good, **extra))
        for args in (dict(op="reveal"), dict(op="ban", id=1), dict(op="pick", id=1)):
            with self.assertRaises(BridgeError):
                await plugin.on_call("room.ballot", dict(room_session="session", round=good["round"], **args))
        plugin.net.send.assert_not_called()
        await plugin.on_call("room.ballot", good)
        plugin.net.send.assert_called_once_with(dict(t="ballot", op="submit", url=URL, round="a" * 16))


if __name__ == "__main__":
    main()
