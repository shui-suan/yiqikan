"""Standalone room owner continuity and mixed-client policy, no network required."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yiqikan_secure_server import SecureServer
from yqk.common import PROTO_VERSION, decode, now
from yqk.server import Conn, Server

KEY = "ab" * 32
URL = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
LAYERS = [dict(kind="fork", ids=[2, 3]), dict(kind="watch", ids=[4]), dict(kind="blind", ids=[5])]


def drain(conn):
    out = []
    while not conn.queue.empty():
        data = conn.queue.get_nowait()
        if data:
            out.append(decode(data))
            conn.queued_bytes -= len(data)
    return out


class Continuity(unittest.TestCase):
    def connect(self, name="host", sid="A", key=KEY, *, ok=True, room="test"):
        c = Conn(None, Mock())
        msg = dict(name=name, sid=sid, room=room, v=PROTO_VERSION, ballot=True, coop=True,
                   spire=True, afterglow=True, chain=True, nitro=True)
        if key is not None:
            msg["resume_key"] = key
        self.assertIs(self.server._accept_hello(c, msg, "nonce"), ok)
        if not ok:
            self.assertEqual(drain(c)[0]["code"], "seat_reserved")
        return c

    def setUp(self):
        self.server = SecureServer()
        self.host = self.connect()
        self.peer = self.connect("guest", "B", "bc" * 32)
        self.r = self.host.member.room
        self.r.items = [dict(id=i, kind="url", uri=URL + "?p=" + str(i), title=str(i)) for i in range(1, 6)]
        self.r.current, self.r.next_id = 1, 6
        self.r.control_mode = "host"

    def send(self, kind, op, **params):
        activity = getattr(self.r, kind)
        self.server._handlers[kind](self.host.member, dict(t=kind, op=op, round=activity.turn, **params))
        self.assertFalse([m for m in drain(self.host) if m["t"] == "error"])

    def resume(self, kind):
        before = getattr(self.r, kind).state(self.host.member)
        self.assertNotEqual(before["phase"], "idle")
        self.server._connection_lost(self.host)
        self.assertIsNone(self.host.member)
        self.assertTrue(self.r.policy()["owner_reconnecting"])
        self.assertFalse(self.server._allow(self.peer.member))
        self.assertIn("host", self.r.members)
        self.host = self.connect()
        self.assertIs(self.host.member, self.r.owner)
        self.assertNotIn("owner_reconnecting", self.r.policy())
        frames = drain(self.host)
        self.assertEqual(frames[1][kind], before)
        self.assertNotIn(KEY, str(frames + drain(self.peer)))
        self.assertEqual(self.r.control_mode, "host")

    def test_ballot(self):
        self.send("ballot", "start")
        self.send("ballot", "submit", url="https://www.youtube.com/watch?v=abcdefghijk")
        self.send("ballot", "pick", id=1)
        self.resume("ballot")

    def test_spire(self):
        self.send("spire", "start", layers=LAYERS)
        self.send("spire", "pick", choice=2)
        self.resume("spire")

    def test_coop(self):
        self.send("coop", "start", layers=LAYERS)
        self.send("coop", "pick", choice=2)
        self.resume("coop")

    def test_blind_review_and_chain(self):
        self.send("chain", "start")
        self.send("afterglow", "start", item=1)
        self.send("afterglow", "submit", text="留到最后", mood="love")
        self.resume("afterglow")
        self.assertEqual(self.r.chain.phase, "active")
        self.resume("chain")
        self.assertFalse(self.r.afterglow.state(self.peer.member)["cards"])

    def test_bad_key_same_sid_alias_and_duplicate_name(self):
        self.connect(key=None, ok=False)
        self.server._connection_lost(self.host)
        deadline = self.r.owner_until
        for bad in (None, "cf" * 32, True, "嗨" * 64):
            self.connect(key=bad, ok=False)
        self.connect(name="other", key=KEY, ok=False)
        impostor = self.connect(sid="C", key=None)
        self.assertEqual(impostor.member.name, "host_2")
        self.assertFalse(self.server._allow(impostor.member, owner_only=True))
        self.assertEqual(self.r.owner_until, deadline)
        self.assertIs(self.connect().member, self.r.owner)

    def test_expiry_before_next_tick_cannot_reclaim(self):
        self.send("ballot", "start")
        self.send("afterglow", "start", item=1)
        self.server._connection_lost(self.host)
        end = self.r.owner_until
        self.server._expire_owner(self.r, end - .001)
        self.assertEqual(self.r.ballot.phase, "open")
        with patch("yqk.server.now", return_value=end):
            late = self.connect()
        self.assertIsNot(late.member, self.r.owner)
        self.assertIs(self.r.owner, self.peer.member)
        self.assertEqual((self.r.ballot.phase, self.r.afterglow.phase), ("idle", "idle"))
        self.assertEqual(self.r.owner_until, 0)
        self.assertEqual(len([m for m in drain(self.peer) if (m.get("event") or {}).get("kind") == "leave"]), 1)

    def test_stale_socket_and_deadline_do_not_evict_replacement(self):
        old = self.host
        self.host = self.connect()
        self.server._connection_lost(old)
        self.assertFalse(self.r.owner_until)
        self.r.nitro.votes[self.host.member] = now() + 3
        self.r.nitro.step = 1
        self.server._connection_lost(self.host)
        deadline = self.r.owner_until
        self.assertFalse(self.r.nitro.votes or self.r.nitro.step)
        self.host = self.connect()
        self.server._expire_owner(self.r, deadline + 100)
        self.assertIs(self.r.owner, self.host.member)

    def test_deliberate_move_legacy_and_embedded_leave_immediately(self):
        self.server._on_join(self.host.member, dict(room="moved"))
        self.assertIs(self.r.owner, self.peer.member)
        self.assertFalse(self.r.owner_until)
        for server, key in ((SecureServer(), None), (SecureServer(host_grace=0), KEY), (Server(), KEY)):
            self.server = server
            conn = self.connect(key=key)
            room = conn.member.room
            guest = self.connect("other", "B", None)
            self.server._connection_lost(conn)
            self.assertIs(room.owner, guest.member)
            self.assertFalse(room.owner_until)

    def test_capacity_honors_reservation_until_deadline_and_allows_resume(self):
        self.server = SecureServer(host_grace=60, max_rooms=1)
        host = self.connect()
        room = host.member.room
        with patch("yqk.server.now", return_value=100):
            self.server._connection_lost(host)
        self.assertEqual(room.owner_until, 160)
        with patch("yqk.server.now", return_value=159.99):
            blocked = Conn(None, Mock())
            self.assertFalse(self.server._join(blocked, "G", "other", "B"))
            self.assertEqual(drain(blocked)[0]["code"], "too_many_rooms")
            host = self.connect()
            self.assertIs(room.owner, host.member)
            self.server._connection_lost(host)
        with patch("yqk.server.now", return_value=room.owner_until):
            self.connect(room="other")
        self.assertEqual(list(self.server.rooms), ["other"])

    def test_failed_move_keeps_owner_and_activity_then_sole_occupant_can_move(self):
        self.server.max_rooms = 1
        self.send("ballot", "start")
        self.server._on_join(self.host.member, {"room": "other"})
        self.assertEqual(drain(self.host)[-1]["code"], "too_many_rooms")
        self.assertIs(self.r.owner, self.host.member)
        self.assertFalse(self.host.closed)
        self.assertEqual(self.r.ballot.phase, "open")
        self.server._leave(self.peer)
        self.server._on_join(self.host.member, {"room": "other"})
        self.assertEqual(list(self.server.rooms), ["other"])
        self.assertIs(self.host.member.room, self.server.rooms["other"])

    def test_no_guest_left(self):
        self.server._connection_lost(self.peer)
        self.server._connection_lost(self.host)
        self.server._cleanup_rooms(force=True)
        self.assertIn("test", self.server.rooms)
        self.server._expire_owner(self.r, self.r.owner_until)
        self.assertFalse(self.r.members)
        self.assertEqual(self.r.control_mode, "free")
        self.assertIsNotNone(self.r.empty_since)


if __name__ == "__main__":
    unittest.main()
