"""Exercise optional room activities through server handlers and the bridge gate."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase, main
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import social
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE, PROTO_VERSION, decode, encode, now
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Server


def drain(m):
    packets = []
    while not m.conn.queue.empty():
        frame = m.conn.queue.get_nowait()
        if frame:
            m.conn.queued_bytes -= len(frame)
            packets.append(decode(frame))
    return packets


def items():
    return [
        {"kind": "url", "id": 1, "uri": "https://example.invalid/?token=private"},
        {"kind": "file", "id": 2, "name": "secret.mkv", "title": "机密"},
        {"kind": "url", "id": 3, "uri": "https://www.bilibili.com/video/BV1qW4y1a7fU/", "title": "流星"},
        {"kind": "url", "id": 4, "uri": "https://www.youtube.com/watch?v=abcdefghijk&token=private",
         "title": "私密标题"}]


class Activity(TestCase):
    def join(self, name, sid=None, **flags):
        conn = Conn(None, Mock())
        hello = dict(v=PROTO_VERSION, room="room-secret", sid=sid or name + "_sid",
                     name=name, ballot=True, spire=True, afterglow=True, chain=True)
        self.assertTrue(self.server._accept_hello(conn, dict(hello, **flags), "nonce"))
        return conn.member

    def setUp(self):
        self.server = Server()
        self.owner, self.peer = self.join("Alpha"), self.join("Beta")
        self.room = self.owner.room
        self.room.items = items()
        self.room.next_id = 5
        self.server._set_current(self.room, 1, self.owner.name)
        self.board = getattr(self.room, self.kind)

    def play(self, member, op, **args):
        turn = self.board.turn
        self.server._on_social(member, {"t": self.kind, "op": op, "round": turn, **args})

    def get(self, peer):
        data = self.board.state(peer)
        self.assertIsNotNone(social.read_state(self.kind, data))
        return data

    def fail(self, code, member, op, **args):
        before = self.get(member)
        self.play(member, op, **args)
        self.assertEqual(code, drain(member)[-1]["code"])
        self.assertEqual(before, self.get(member))


class Afterglow(Activity):
    kind = "afterglow"

    def test_only_counts_before_unanimous_reveal_and_local_export(self):
        old = self.join("legacy", afterglow=False)
        self.play(self.owner, "start", item=1)
        drain(self.owner)
        self.play(self.peer, "submit", mood="love", text="好看 *2*")
        packet, = drain(self.owner)
        self.assertEqual("afterglow", packet["t"])
        self.assertEqual(2, packet["afterglow"]["total"])
        self.assertEqual(1, packet["afterglow"]["count"])
        self.assertNotIn("好看", str(packet))
        self.assertNotIn("love", str(packet))
        self.assertNotIn("Beta", str(packet))
        self.assertFalse(self.get(self.owner)["submitted"])
        self.assertTrue(self.get(self.peer)["submitted"])
        with self.assertRaises(BridgeError):
            social.report(self.kind, self.get(self.owner), self.room.items)
        self.fail("afterglow_seat", self.peer, "submit", text="重发", mood="wow")
        self.play(self.owner, "submit", mood="think", text="🎞️ 还想再看")
        state = self.get(self.owner)
        self.assertEqual("revealed", state["phase"])
        self.assertEqual(["Alpha", "Beta"], [card["by"] for card in state["cards"]])
        self.assertEqual(state, self.get(self.peer))
        self.assertNotIn("afterglow", str(drain(old)))
        self.assertNotIn("cards", social.summary(state))
        doc = social.report(self.kind, state, self.room.items)["markdown"]
        self.assertIn("好看 \\*2\\*", doc)
        for word in ("Alpha", "Beta", "sid", "room-secret", "private", "mkv", "://"):
            self.assertNotIn(word, doc)

    def test_stale_round_and_host_reveal(self):
        self.fail("forbidden", self.peer, "start", item=1)
        self.fail("afterglow_phase", self.owner, "start", item=2)
        self.play(self.owner, "start", item=1)
        token = self.board.turn
        self.play(self.peer, "submit", mood="laugh", text="好" * 80)
        self.fail("forbidden", self.peer, "reveal")
        self.play(self.owner, "reveal")
        self.assertEqual(1, len(self.get(self.owner)["cards"]))
        self.play(self.owner, "start", item=1)
        self.fail("stale_social", self.peer, "submit", round=token, text="迟到", mood="calm")
        self.play(self.owner, "cancel")
        self.assertFalse(self.board.cards)
        self.assertFalse(self.board.seats)

    def test_malformed_text_rejected_before_read_or_write(self):
        for text in ("打 8.5 分", "OP：真好听", "喜欢这首 BGM: 太抓耳了", "ED：9.5 分"):
            self.assertTrue(social._text(text), text)
        self.play(self.owner, "start", item=1)
        state = self.get(self.owner)
        for text in (None, 1, [], "", " ", "好" * 81, "\n", "a\nb", "a\u202eb", "\ud800",
                     "http://foo", "ｈｔｔｐ：／／foo", "javascript:alert()", "<b>", "[x](foo)",
                     "pw=123", "d:\\private", "10.0.0.1", "YQK4-A2", "YQK4\u200d-abc", "邀请码 abc",
                     "hello.com", "hello@example.org", "&#32;", "a%2Fb", "\u200d",
                     "OP: https://a.example", "ED：127.0.0.1", "BGM: javascript:alert()"):
            with self.assertRaises(BridgeError, msg=repr(text)):
                self.board.apply(self.peer, dict(op="submit", round=state["round"], text=text, mood="calm"))
            self.assertIsNone(social.read_state(self.kind, dict(
                state, phase="revealed", count=1, cards=[dict(by="Alpha", mood="calm", text=text)])))
        for extra in ({"mood": "unknown"}, {"mood": {}}, {"by": "spoof"}, {"payload": "/secret"}):
            self.fail("bad_request", self.peer, "submit", **dict({"text": "ok", "mood": "moved"}, **extra))
        self.assertEqual({}, self.board.cards)
        self.play(self.owner, "submit", mood="love", text="好看啊。B站 [重播] 100%!")
        self.play(self.owner, "reveal")
        doc = social.report(self.kind, self.get(self.peer), self.room.items)["markdown"]
        self.assertIn("好看啊。B站 \\[重播\\] 100%\\!", doc)

    def test_leave_reconnect_and_owner_departure_erase_blind_reviews(self):
        self.play(self.owner, "start", item=1)
        self.play(self.peer, "submit", mood="love", text="心事")
        self.assertTrue(self.get(self.join("Beta"))["submitted"])
        again = self.room.members["Beta"]
        self.server._leave(again.conn)
        self.assertFalse(self.get(self.join("Beta", sid="new"))["eligible"])
        self.assertFalse(self.get(self.join("Clone", sid="Beta_sid"))["eligible"])
        self.assertEqual("open", self.board.phase)
        self.server._leave(self.owner.conn)
        self.assertEqual("idle", self.board.phase)
        self.assertFalse(self.board.cards)
        self.assertNotIn("心事", str(drain(self.room.owner)))

    def test_spectators_and_unnegotiated_clients_cannot_read_cards(self):
        self.play(self.owner, "start", item=1)
        spectator = self.join("Spectator")
        self.fail("afterglow_seat", spectator, "submit", mood="wow", text="迟到")
        self.play(self.owner, "submit", mood="think", text="不开给路人")
        self.play(self.owner, "reveal")
        for guest in (spectator, self.join("Late")):
            state = self.get(guest)
            self.assertEqual([], state["cards"])
            self.assertNotIn("不开给路人", str(drain(guest)))
            with self.assertRaises(BridgeError):
                social.report(self.kind, state, self.room.items)
        legacy = self.join("Legacy", afterglow=False, chain=False)
        self.play(legacy, "cancel")
        self.assertNotIn("afterglow", str(drain(legacy)))
        self.assertEqual("revealed", self.board.phase)

    def test_confirmed_eof_starts_blind_round_without_blocking_next(self):
        def end(item, **kwargs):
            self.room.pos, self.room.paused, self.room.at = 42, False, now()
            args = dict(ended=True, item=item, rev=self.room.rev, auto_next=True, pos=42)
            self.server._on_report(self.owner, dict(args, **kwargs))
        end(1, buffering=True)
        end(1, rev=self.room.rev - 1)
        end(1, file={"dur": 300})
        self.assertEqual("idle", self.board.phase)
        end(1)
        self.assertEqual(2, self.room.current)
        self.assertFalse(self.room.paused)
        self.assertEqual(1, self.get(self.owner)["item"])
        self.play(self.peer, "submit", mood="calm", text="第一集")
        token = self.board.turn
        end(2)
        self.assertEqual(token, self.board.turn)
        self.assertEqual(3, self.room.current)
        self.play(self.owner, "reveal")
        end(3, auto_next=False)
        self.assertTrue(self.room.ended)
        self.assertEqual(3, self.get(self.peer)["item"])
        self.assertEqual("open", self.board.phase)

    def test_legacy_host_or_live_movie_never_opens_auto_review(self):
        self.room.live = True
        self.fail("afterglow_phase", self.owner, "start", item=1)
        self.room.live = False
        self.owner.conn.afterglow = False
        self.room.pos, self.room.paused = 12, False
        self.server._on_report(self.owner, dict(ended=True, item=1, rev=self.room.rev, pos=12))
        self.assertTrue(self.room.ended)
        self.assertEqual("idle", self.board.phase)

    def test_sized_for_full_room(self):
        peers = [self.owner, self.peer] + [self.join(str(n)) for n in range(48)]
        self.play(self.owner, "start", item=1)
        for m in peers:
            self.play(m, "submit", mood="moved", text="🌟" * 80)
        state = self.get(self.owner)
        self.assertEqual("revealed", state["phase"])
        self.assertEqual(50, len(state["cards"]))
        self.assertLess(len(encode(state)), MAX_LINE)
        self.assertNotIn("_sid", str(state))
        # Model a room whose other negotiated fields nearly fill the
        # original 1 MiB line. A reconnect must still get all 50 cards.
        self.room.items += [{"kind": "file", "name": "a", "id": i} for i in range(5, 71)]
        snapshot = self.room.snapshot(now())
        snapshot["padding"] = "x" * (MAX_LINE * 16 - len(encode(snapshot)) - 4096)
        self.room.snapshot = lambda t: snapshot.copy()
        packets = drain(self.join("Beta"))
        self.assertEqual(["joined", "room", "afterglow", "chain"], [p["t"] for p in packets[:4]])
        self.assertLessEqual(len(encode(packets[1])), MAX_LINE * 16)
        self.assertEqual({}, social.initial("afterglow", packets[1]))
        self.assertEqual(state, packets[2]["afterglow"])


class Chain(Activity):
    kind = "chain"

    def test_authoritative_order_and_path_keep_current_playback(self):
        legacy = self.join("Legacy", chain=False, afterglow=False)
        before = self.room.rev, self.room.current, self.room.paused
        self.fail("forbidden", self.peer, "start")
        self.play(self.owner, "start")
        turn = self.board.turn
        self.fail("forbidden", self.peer, "skip")
        self.fail("chain_turn", self.peer, "pick", id=2)
        self.fail("chain_choice", self.owner, "pick", id=1)
        self.play(self.owner, "pick", id=3)
        self.fail("stale_social", self.owner, "pick", round=turn, id=2)
        self.assertEqual("Beta", self.get(self.owner)["next"])
        self.fail("chain_choice", self.peer, "pick", id=3)
        self.play(self.peer, "pick", id=2)
        self.play(self.owner, "pick", id=4)
        self.play(self.owner, "finish")
        self.assertEqual([1, 3, 2, 4], [it["id"] for it in self.room.items])
        self.assertEqual(before, (self.room.rev, self.room.current, self.room.paused))
        state = self.get(self.peer)
        self.assertEqual("finished", state["phase"])
        self.assertEqual([3, 2, 4], [step["id"] for step in state["path"]])
        self.assertFalse(state["eligible"])
        self.assertNotIn("path", social.summary(state))
        self.assertNotIn("choices", social.summary(state))
        self.assertNotIn("chain", [p["t"] for p in drain(legacy)])
        doc = social.report(self.kind, state, self.room.items)["markdown"]
        self.assertIn("流星", doc)
        self.assertEqual(2, doc.count("影片已隐藏"))
        for token in ("http", "token", "Alpha", "Beta", "私密标题", "secret", "mkv", "机密"):
            self.assertNotIn(token, doc)

    def test_deleted_or_new_choices_and_wrong_phase_refused(self):
        self.room.items = self.room.items[:1]
        self.fail("chain_empty", self.owner, "start")
        self.room.items = items()
        self.play(self.owner, "start")
        self.room.items = [self.room.items[0], dict(self.room.items[1], id=6)]
        self.fail("chain_choice", self.owner, "pick", id=2)
        self.fail("chain_choice", self.owner, "pick", id=6)
        for value in (True, {}, None, [], "2"):
            self.fail("bad_request", self.owner, "pick", id=value)
        with self.assertRaises(BridgeError):
            social.report(self.kind, self.get(self.owner), self.room.items)

    def test_skip_reconnect_and_departure(self):
        c = self.join("Gamma")
        self.play(self.owner, "start")
        self.play(self.owner, "skip")
        old = self.board.turn
        self.assertTrue(self.get(self.join("Beta"))["eligible"])
        self.assertEqual(old, self.board.turn)
        self.server._leave(self.room.members["Beta"].conn)
        self.assertNotEqual(old, self.board.turn)
        self.assertTrue(self.get(c)["eligible"])
        self.play(c, "pick", id=3)
        self.assertTrue(self.get(self.owner)["eligible"])
        self.play(self.owner, "skip")
        self.assertTrue(self.get(c)["eligible"])
        self.join("Alpha", chain=False)
        self.assertEqual("idle", self.board.phase)

    def test_ballot_spire_and_chain_cannot_race_for_next_slot(self):
        self.room.ballot.phase = "open"
        self.fail("chain_conflict", self.owner, "start")
        self.room.ballot.phase = "idle"
        self.room.spire.phase = "watching"
        self.fail("chain_conflict", self.owner, "start")
        self.room.spire.reset()
        self.play(self.owner, "start")
        for kind in ("ballot", "spire"):
            self.server._handlers[kind](self.owner, {"op": "start"})
            self.assertEqual("chain_active", drain(self.owner)[-1]["code"])

    def test_stale_malformed_and_duplicate_state(self):
        self.play(self.owner, "start")
        state = self.get(self.owner)
        for values in (dict(round=[]), dict(path={}), dict(next=None), dict(next=[]), dict(choices=[True]),
                       dict(choices=[2, 2]), dict(path=[{"id": 2, "by": "Overridden"}], count=1),
                       dict(choices=[3] * 1001), dict(extra="bad"), dict(eligible=1)):
            self.assertIsNone(social.read_state(self.kind, dict(state, **values)))

    def test_fifty_turn_cap_and_throttling(self):
        self.room.items = [{"id": i} for i in range(1, 1001)]
        self.play(self.owner, "start")
        self.board.limit.tokens = self.board.limit.burst = 60
        for n in range(2, 52):
            turn = self.owner if n % 2 == 0 else self.peer
            self.board.apply(turn, dict(op="pick", round=self.board.turn, id=n))
            self.assertLess(len(encode(self.get(turn))), MAX_LINE)
        self.assertEqual("finished", self.board.phase)
        self.assertFalse(self.get(self.peer)["eligible"])
        for _ in range(20):
            self.play(self.owner, "cancel")
        self.assertEqual("busy", drain(self.owner)[-1]["code"])


class Desktop(IsolatedAsyncioTestCase):
    async def test_unsolicited_or_malformed_social_event_ignored(self):
        p = SyncPlugin()
        p._desktop = p.joined = True
        p.net = Mock(connected=True)
        p._changed = Mock()
        blind = dict(phase="revealed", round="a" * 16, eligible=True, submitted=True,
                     count=1, total=1, item=1, cards=[dict(by="Alpha", text="喜欢", mood="love")])
        p._afterglow = social.initial("afterglow", {})
        await p._on_server({"t": "afterglow", "afterglow": blind})
        self.assertIsNone(p._afterglow)
        p._afterglow = social.initial("afterglow", {"afterglow": True})
        for bad in (dict(blind, phase="open"), dict(blind, eligible=False), dict(blind, count=0)):
            await p._on_server({"t": "afterglow", "afterglow": bad})
        self.assertEqual({}, p._afterglow)
        p._changed.assert_not_called()
        await p._on_server({"t": "afterglow", "afterglow": blind})
        p._changed.assert_called_once_with()
        self.assertEqual(blind, p._afterglow)

    async def test_private_desktop_gate_with_and_without_room_prefix(self):
        base = SimpleNamespace(mpv=SimpleNamespace(path="yiqikan-desktop-x"))
        for action in ("afterglow", "chain", "room.afterglow", "room.chain"):
            with self.assertRaises(BridgeError) as exc:
                await Bridge.command(base, "plugin.call", dict(plugin_id="sync", action=action), "entry:browser-ext")
            self.assertEqual("FORBIDDEN", exc.exception.code)

    async def test_session_and_local_export_do_not_leak_or_send(self):
        p = SyncPlugin()
        p._desktop = p.joined = True
        p._room_session = "current"
        p.my_name = p.owner = "Alpha"
        p.current, p.items, p.rs = 1, items(), {}
        p.net = Mock(connected=True)
        p._chain = p._afterglow = None
        args = {"room_session": "current", "op": "get"}
        for kind in ("chain", "afterglow"):
            with self.assertRaises(BridgeError) as exc:
                await p.on_call("room." + kind, args)
            self.assertEqual("NO_" + kind.upper(), exc.exception.code)
        p._afterglow = dict(phase="revealed", round="a" * 16, eligible=True, submitted=True,
                            count=1, total=1, item=1, cards=[dict(by="Alpha", text="喜欢", mood="love")])
        self.assertIn("喜欢", (await p.on_call("room.afterglow", dict(args, op="export")))["markdown"])
        for extra in (dict(room_session="stale"), dict(op="submit"), dict(t="pl_add"), dict(op="start", item=2)):
            with self.assertRaises(BridgeError):
                await p.on_call("room.afterglow", dict(args, **extra))
        p.net.send.assert_not_called()
        result = await p.on_call("room.afterglow", dict(args, op="start", item=1, round="a" * 16))
        self.assertEqual({"submitted": True}, result)
        p.net.send.assert_called_once_with(dict(t="afterglow", op="start", item=1, round="a" * 16))


if __name__ == "__main__":
    main()
