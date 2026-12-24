"""Room lookup invariants under batch insertion and playlist edits."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.server import Conn, MAX_ITEMS, Member, Room, Server


class PlaylistLookups(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.room = Room("local")
        self.member = Member(Conn(None, Mock()), "user", "id")
        self.member.room = self.room
        self.room.members[self.member.name] = self.room.owner = self.member

    def add(self, *items, **options):
        self.server._on_pl_add(self.member, dict(items=list(items), queue_only=True, **options))

    def test_legacy_match_uses_first_row_in_final_order(self):
        legacy = dict(kind="file", name="Video.MKV")
        first = dict(legacy, size=1)
        second = dict(legacy, size=2)
        self.add(first, second)
        third = dict(kind="file", name="video.mkv", size=3)
        # A new edition precedes both old ones. A size-less row must resolve
        # to this one even though it did not exist before the batch.
        self.add(third, None, second, legacy, third, to=0, select=True, select_index=2)
        self.assertEqual([x["size"] for x in self.room.items], [3, 1, 2])
        self.assertEqual(self.room.current, 3)
        self.add(dict(legacy, size=4), legacy, to=1, select=True, select_index=1)
        self.assertEqual(self.room.current, 3)
        self.assertEqual([x["size"] for x in self.room.items], [3, 4, 1, 2])
        self.add(third, second, select=True, select_index=1)
        self.assertEqual(self.room.current, 2)

    def test_unknown_size_remains_a_wildcard_and_urls_keep_exact_query(self):
        video = dict(kind="file", name="A.mkv")
        link = dict(kind="url", uri="https://example.org/clip?k=A")
        self.add(video, link)
        self.add(dict(video, size=0), dict(video, size=42), link,
                 dict(link, uri="https://example.org/clip?k=a"), to=0)
        self.assertEqual([i["id"] for i in self.room.items], [3, 1, 2])
        self.assertIsNone(self.room.current)

    def test_overflow_discards_entire_batch_including_selection(self):
        room = self.room
        room.items = [dict(kind="file", name=f"{i}.mkv", id=i) for i in range(1, MAX_ITEMS)]
        room.next_id = MAX_ITEMS
        before = room.items.copy()
        self.add(dict(kind="file", name="A.mkv"), dict(kind="file", name="B.mkv"),
                 to=0, select=True)
        self.assertEqual(json.loads(self.member.conn.queue.get_nowait())["code"], "playlist_full")
        self.assertEqual(room.items, before)
        self.assertEqual((room.next_id, room.current, room.plrev), (MAX_ITEMS, None, 0))
        self.add(dict(kind="file", name="A.mkv"), dict(kind="file", name="a.mkv"))
        self.assertEqual(room.items[-1]["id"], MAX_ITEMS)

    def test_reports_follow_current_id_after_move_remove_restore_and_clear(self):
        room, member = self.room, self.member
        self.add(*(dict(kind="file", name=f"{i}.mkv") for i in (1, 2, 3)), select=True, select_index=2)

        def report():
            self.server._on_report(member, {"item": 3, "file": {"name": "private.mkv"}})
            self.assertEqual(member.report["file"], {"name": "3.mkv"})

        report()
        self.server._on_pl_move(member, {"id": 3, "to": 1})
        report()
        self.server._on_pl_remove(member, {"id": 1})
        report()
        self.server._on_trash(member, {"op": "restore", "id": 1})
        report()
        self.server._on_pl_clear(member, {})
        self.assertEqual(room.find(3), -1)
        self.server._on_report(member, {"item": 3, "file": {"name": "private.mkv"}})
        self.assertIsNone(member.report["file"])


if __name__ == "__main__":
    unittest.main()
