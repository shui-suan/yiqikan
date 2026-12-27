"""Consent, ageing, clock continuity and legacy boundaries for room.nitro."""
import sys
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase, main
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError, RateLimit, decode
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Member, Nitro, Room, Server


class Consent(TestCase):
    def setUp(self):
        self.t = 500.
        clock = patch("yqk.server.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        self.server = Server()
        self.room = r = Room("room")
        self.server.rooms[r.name] = r
        r.items = [dict(id=i, kind="file", name=f"{i}.mkv") for i in (1, 2)]
        r.current, r.rev, r.paused = 1, 4, False
        r.at, r.rate = self.t, 1.25
        self.owner = r.owner = self.member("owner")
        self.peer = self.member("peer")

    def member(self, name):
        m = Member(Conn(None, Mock()), name, name)
        m.conn.member = m
        m.conn.nitro = True
        m.room = self.room
        self.room.members[m.name] = m
        self.report(m)
        return m

    def report(self, m, **fields):
        payload = dict(item=self.room.current, rev=self.room.rev, pos=self.room.pos_now(self.t),
                       at=self.t, paused=False, synced=True)
        self.server._on_report(m, dict(payload, **fields))

    def vote(self, m, held=True, **fields):
        payload = dict(item=self.room.current, rev=self.room.rev, round=self.room.nitro.turn,
                       held=held, at=self.t)
        self.server._on_nitro(m, dict(payload, **fields))

    def start(self):
        self.vote(self.owner)
        self.vote(self.peer)
        self.assertEqual(self.room.nitro.step, 1)

    def test_three_unanimous_ramp_release_and_preserved_clock(self):
        r = self.room
        third = self.member("third")
        r.control_mode = "host"
        self.vote(self.peer)
        self.vote(third)
        self.assertEqual(r.effective_rate(), 1.25)
        self.assertTrue(self.owner.conn.queue.empty())
        self.assertEqual(r.members_msg()["nitro"]["count"], 2)
        self.vote(self.owner)
        expected, last = 0., 1.25
        for step in range(1, 5):
            rate = r.effective_rate()
            self.assertGreater(rate, last)
            self.assertEqual(r.nitro.step, step)
            self.t += .25
            expected += rate * .25
            self.server._advance_nitro(r, self.t)
            self.assertAlmostEqual(r.pos_now(self.t), expected)
            last = rate
        self.assertEqual(last, 2)
        self.vote(third, False)
        self.assertEqual(r.effective_rate(), 1.25)
        self.assertAlmostEqual(r.pos_now(self.t + 1), expected + 1.25)
        self.assertEqual(r.rev, 4)
        self.assertFalse(r.nitro.votes)

    def test_only_current_fresh_playing_members_can_vote(self):
        m = self.owner
        for invalid in (dict(round=1), dict(rev=3), dict(item=2), dict(at=0),
                        dict(at=self.t+3), dict(at=float("inf")), dict(held=1), dict(item=True)):
            self.vote(m, **invalid)
        self.assertFalse(self.room.nitro.votes)
        for fields in (dict(view="away"), dict(view="waiting"), dict(buffering=True),
                       dict(view="catching_up"), dict(paused=True), dict(missing=1)):
            self.report(m, **fields)
            self.vote(m)
            self.assertFalse(self.room.nitro.votes)
            self.assertFalse(self.room.nitro.step)
        self.report(m)
        self.room.live = True
        self.vote(m)
        self.assertFalse(self.room.nitro.votes)

    def test_buffering_invalidates_all_votes_and_late_renewals(self):
        self.start()
        self.report(self.peer, buffering=True)
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.report(self.peer)
        self.vote(self.owner, round=0)
        self.vote(self.peer, round=0)
        self.assertFalse(self.room.nitro.votes)

    def test_lease_expires_even_if_one_sender_keeps_holding(self):
        self.start()
        self.t += 1.2
        self.vote(self.peer)
        self.t += .7
        self.vote(self.owner)
        self.assertFalse(self.room.nitro.votes)
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.start()
        self.t += Nitro.LEASE
        self.server._advance_nitro(self.room, self.t)
        self.assertFalse(self.room.nitro.votes)

    def test_release_bypasses_press_limit(self):
        self.start()
        for _ in range(60):
            self.vote(self.owner)
        self.assertEqual(self.owner.holds.tokens, 0)
        self.vote(self.owner, False)
        self.assertEqual(self.room.effective_rate(), 1.25)

    def test_host_policy_change_or_disconnect_resets_clock(self):
        self.start()
        self.server._on_policy(self.peer, {"mode": "host"})
        self.assertEqual(self.room.nitro.step, 1)  # unauthorized
        self.server._on_policy(self.owner, {"mode": "host"})
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.start()
        self.server._on_ctl(self.peer, {"op": "pause", "pos": 0, "rev": 4})
        self.assertEqual(self.room.nitro.step, 1)
        self.t += 1
        self.server._leave(self.owner.conn)
        self.assertIs(self.room.owner, self.peer)
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.assertAlmostEqual(self.room.pos_now(self.t), 1.4375)
        self.assertIsNone(self.room.members_msg()["nitro"])

    def test_legacy_join_initial_snapshot_has_base_speed(self):
        self.start()
        old = Conn(None, Mock())
        self.server._join(old, "old", self.room.name, "old")
        self.assertEqual(decode(old.queue.get_nowait())["t"], "joined")
        initial = decode(old.queue.get_nowait())["state"]
        self.assertEqual(initial["rate"], 1.25)
        self.assertIsNone(initial["nitro"])
        for m in self.room.members.values():
            self.report(m)
            self.vote(m)
        self.assertFalse(self.room.nitro.votes)

    def test_replaced_socket_cannot_hold_after_reconnect(self):
        self.start()
        newer = Conn(None, Mock())
        newer.nitro = True
        self.server._join(newer, "peer", self.room.name, "peer")
        self.assertIsNone(self.peer.conn.member)
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.vote(newer.member)
        self.assertFalse(self.room.nitro.votes)

    def test_pause_seek_and_load_retire_round(self):
        self.start()
        self.t += .5
        self.server._on_ctl(self.owner, dict(op="pause", rev=4, pos=0))
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.assertAlmostEqual(self.room.pos, .71875)
        self.server._on_ctl(self.owner, dict(op="play", rev=5, pos=0))
        for member in self.room.members.values():
            self.report(member)
        self.start()
        self.server._on_ctl(self.owner, dict(op="seek", rev=6, pos=10))
        self.assertEqual(self.room.pos_now(self.t), 10)
        self.assertFalse(self.room.nitro.votes)
        for member in self.room.members.values():
            self.report(member)
        self.start()
        self.server._set_current(self.room, 2, "owner")
        self.assertEqual(self.room.effective_rate(), 1.25)
        self.assertFalse(self.room.nitro.votes)


class Desktop(IsolatedAsyncioTestCase):
    def setUp(self):
        p = self.p = SyncPlugin()
        p._desktop = p.joined = True
        p.current = p.loaded_item = 7
        p._room_session = "new"
        p._nitro_limit = RateLimit(4, 3)
        p.m = {}
        p.waiting = p.private = False
        p.loading = None
        p.net = Mock(connected=True)
        p.net.server_now.return_value = 5
        p.bridge = Mock(seek_stalled=False)
        p.rs = dict(paused=False, rev=8)
        self.good = dict(needed=2, round=5, count=1, active=False, base=1.25)
        p._take_nitro(self.good)
        self.args = dict(item=7, room_session="new", held=True, round=5)

    async def test_dead_socket_without_disconnect_stops_locally(self):
        p = self.p
        p._take_nitro(dict(self.good, count=2, active=True))
        p.rs.update(pos=1., at_local=10., rate=2.)
        p._room_clock_at = 10.
        p.user_speed, p._trim_rate, p.slowing = 1.25, 2., False
        p.mpv = AsyncMock()
        p._changed = Mock()
        with patch("yqk.plugins.room_api.now", return_value=12.6), \
                patch("yqk.plugins.sync.now", return_value=12.6):
            await p._expire_nitro()
        self.assertIsNone(p._nitro)
        self.assertAlmostEqual(p.rs["pos"], 6.2)
        self.assertEqual(p.rs["rate"], 1.25)
        p.mpv.set.assert_awaited_once_with("speed", 1.25)
        p.net.send.assert_not_called()

    async def test_old_server_and_malformed_metadata(self):
        for value in (None, {}, dict(self.good, needed=1), dict(self.good, base=float("nan")),
                      dict(self.good, count=3), dict(self.good, active=True)):
            self.p._take_nitro(value)
            self.assertIsNone(self.p._nitro_status())
            with self.assertRaises(BridgeError):
                await self.p._do_nitro(self.args)
        self.p.net.send.assert_not_called()

    async def test_stale_rejected_and_private_fields_not_sent(self):
        for changes in (dict(room_session="old"), dict(round=4), dict(item=3), dict(held=1),
                        dict(path="private"), dict(rate=4), dict(item=True)):
            with self.assertRaises(BridgeError):
                await self.p._do_nitro(dict(self.args, **changes))
        self.p.net.send.assert_not_called()
        self.assertEqual(await self.p._do_nitro(self.args), {"submitted": True})
        self.p.net.send.assert_called_once_with(dict(t="nitro", item=7, held=True, round=5, at=5, rev=8))
        self.p.private = True
        with self.assertRaises(BridgeError):
            await self.p._do_nitro(self.args)
        await self.p._do_nitro(dict(self.args, held=False))
        self.assertFalse(self.p.net.send.call_args.args[0]["held"])


if __name__ == "__main__":
    main()
