"""Delayed room reports must not drive the clock or outlive their playback."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import decode
from yqk.server import Conn, Member, Room, Server


class ReportClock(unittest.TestCase):
    def setUp(self):
        self.t = 500.0
        clock = patch("yqk.server.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        self.server = Server()
        self.room = room = Room("test")
        for name in ("owner", "guest"):
            m = Member(Conn(None, Mock()), name, name)
            room.members[name] = m
            m.room = room
        self.owner = room.owner = room.members["owner"]
        self.guest = room.members["guest"]
        room.items = [dict(id=i, kind="file", name=f"{i}.mkv") for i in (1, 2)]
        room.current = 1
        room.at, room.rate, room.paused = 490, 1.5, False

    def report(self, member, **kwargs):
        msg = dict(item=self.room.current, rev=self.room.rev, pos=self.room.pos_now(self.t),
                   at=self.t, paused=False, synced=True, file=dict(dur=15))
        msg.update(kwargs)
        self.server._on_report(member, msg)

    def sync(self):
        self.server._sync_room(self.room, self.t)
        return decode(self.owner.conn.queue.get_nowait())

    def test_expiry_includes_transit_time_and_lag_uses_room_speed(self):
        self.report(self.guest, at=499.75, pos=14.625)
        self.assertEqual(self.sync()["lags"], {"guest": 0})
        self.t = 503.25
        self.assertEqual(self.sync()["lags"], {"guest": 0})
        self.t += .01
        msg = self.sync()
        self.assertEqual(msg["lags"], {})
        self.assertAlmostEqual(msg["pos"], 19.89)
        self.assertFalse(msg["paused"])
        self.assertEqual(msg["rev"], 0)
        # Clients still measuring the clock offset have no sample timestamp.
        self.report(self.guest, at=None)
        self.assertEqual(self.sync()["lags"], {"guest": 0})

    def test_expired_packet_does_not_set_lag(self):
        self.report(self.owner, at=496.4, pos=1)
        self.assertEqual(self.sync()["lags"], {})

    def test_stale_eof_cannot_finish_playback(self):
        self.report(self.owner, at=496.4, ended=True)
        self.assertFalse(self.room.ended)
        self.report(self.owner, ended=True)
        self.assertTrue(self.room.ended)

    def test_only_confirmed_room_end_persists_through_sync_until_replay(self):
        # A viewer may receive the end pause just before the last local EOF.
        self.server._on_ctl(self.owner, dict(op="pause", pos=15))
        self.assertFalse(self.room.state_msg(self.t, "snapshot").get("ended"))
        self.server._on_ctl(self.owner, dict(op="play", pos=15))
        self.report(self.owner, ended=True)
        self.assertTrue(self.room.ended)
        for cause in ("pause", "snapshot", "sync"):
            msg = self.room.state_msg(self.t, cause)
            self.assertIs(msg.get("ended"), True)
            self.assertTrue(msg["paused"])
        self.server._on_ctl(self.owner, dict(op="play", pos=15))
        self.assertFalse(self.room.state_msg(self.t, "play").get("ended"))
        self.assertEqual(self.room.pos, 0)
        self.t += 10
        self.report(self.owner, ended=True)
        self.assertTrue(self.room.ended)
        self.server._on_ctl(self.owner, dict(op="seek", pos=9))
        self.assertFalse(self.room.state_msg(self.t, "seek").get("ended"))

    def test_buffering_is_not_synced_and_a_fresh_report_recovers(self):
        self.report(self.guest, buffering=True)
        self.assertTrue(self.guest.public()["buffering"])
        self.assertFalse(self.guest.public()["synced"])
        self.assertEqual(self.sync()["lags"], {})
        self.report(self.guest, buffering=False)
        self.assertTrue(self.guest.public()["synced"])
        self.assertFalse(self.guest.public()["buffering"])
        self.assertEqual(self.sync()["lags"], {"guest": 0})

    def test_stalled_report_expires_even_when_room_paused(self):
        self.room.paused = True
        self.report(self.guest, buffering=True)
        self.room.members_dirty = False
        self.t += 4
        self.sync()
        self.assertTrue(self.room.members_dirty)
        self.assertFalse(self.guest.public()["buffering"])
        self.assertIsNone(self.guest.public()["item"])

    def test_selection_clears_old_file_and_rejects_report_from_first_playback(self):
        self.report(self.guest, buffering=True)
        self.report(self.owner, loading=1)
        self.server._on_pl_select(self.owner, dict(id=2))
        snapshot = self.room.snapshot(self.t)
        for member in snapshot["members"]:
            self.assertFalse(member["buffering"])
            for field in ("item", "loading", "file"):
                self.assertIsNone(member[field])
        self.server._on_pl_select(self.owner, dict(id=1))
        self.report(self.guest, rev=0, buffering=True)
        self.assertIsNone(self.guest.public()["item"])
        self.report(self.guest)
        self.assertEqual(self.guest.public()["item"], 1)

    def test_switch_preserves_lobby_but_discards_previous_loading_id(self):
        self.report(self.guest, view="waiting", loading=1)
        self.server._on_pl_select(self.owner, dict(id=2))
        self.assertIsNone(self.guest.public()["loading"])
        self.assertEqual(self.guest.public()["view"], "waiting")
        self.report(self.guest, view="waiting", loading=1, rev=None)
        self.assertIsNone(self.guest.public()["loading"])

    def test_owner_preferences_survive_expiry_without_blocking_guest_eof(self):
        self.report(self.owner, at=497, buffering=True, auto_next=True)
        self.t += 1
        self.sync()
        self.assertFalse(self.owner.public()["buffering"])
        self.report(self.guest, ended=True, pos=15)
        self.assertEqual(self.room.current, 2)
        self.assertFalse(self.room.paused)


if __name__ == "__main__":
    unittest.main()
