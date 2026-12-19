"""Interleaved callbacks from two desktops must not count a fast-forward twice."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.server import Member, Room, Server  # noqa: E402


class RelativeSeeks(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.room = room = Room("local")
        room.current, room.pos, room.rev = 1, 4, 10
        for name in ("Alice", "Bob", "Charlie"):
            member = Member(Mock(), name, name)
            member.room = room
            room.members[name] = member
        room.owner = room.members["Alice"]

    def tap(self, name, rev, time_ms, delta=5):
        with patch("yqk.server.now", return_value=100 + time_ms / 1000):
            self.server._on_ctl(self.room.members[name], {
                "op": "seek", "item": 1, "pos": max(0, self.room.pos + delta),
                "delta": delta, "rev": rev, "duration": 180,
            })

    def test_two_taps_each_with_ack_between_taps(self):
        self.tap("Alice", 10, 0)
        self.tap("Bob", 10, 1)
        self.tap("Alice", 11, 6)
        self.tap("Bob", 10, 9)
        self.assertEqual((self.room.pos, self.room.rev), (14, 12))

    def test_different_local_revision_within_same_gesture(self):
        self.tap("Bob", 10, 0)
        self.tap("Bob", 11, 4)
        self.tap("Alice", 12, 25)
        self.tap("Alice", 12, 27)
        self.assertEqual(self.room.pos, 14)
        self.tap("Charlie", 12, 400)
        self.assertEqual(self.room.pos, 19)

    def test_lagged_peer_then_independent_action(self):
        self.tap("Alice", 10, 0)
        self.tap("Alice", 11, 100)
        self.tap("Bob", 10, 300)
        self.tap("Bob", 10, 360)
        self.assertEqual(self.room.pos, 14)
        self.tap("Bob", 12, 520)
        self.assertEqual(self.room.pos, 19)
        self.tap("Bob", 12, 550, -5)
        self.tap("Bob", 12, 570, -5)
        self.assertEqual(self.room.pos, 9)

    def test_next_gesture_counts_once_after_a_pause(self):
        self.tap("Alice", 10, 0)
        self.tap("Bob", 11, 20)
        self.tap("Bob", 11, 800)
        self.tap("Alice", 12, 840)
        self.assertEqual(self.room.pos, 14)
        self.tap("Alice", 12, 860)
        self.assertEqual(self.room.pos, 19)


if __name__ == "__main__":
    unittest.main()
