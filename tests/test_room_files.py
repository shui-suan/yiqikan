"""Room file matching. Only test-owned files, never the user's configured folders."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.media import FileFinder, privacy_name
from yqk.plugins.sync import SyncPlugin
from yqk.server import Server, Member, Room


class Matching(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = self.root / "first" / "片段.mkv"
        self.b = self.root / "second" / self.a.name
        for index, path in enumerate((self.a, self.b)):
            path.parent.mkdir()
            path.write_bytes(b"x" * (20 + index))
        self.dirs = [str(self.a.parent), str(self.b.parent)]

    def test_name_and_size_select_the_right_copy(self):
        for mode in ("raw", "hash"):
            with self.subTest(mode=mode):
                finder = FileFinder(self.dirs, mode)
                name = privacy_name(self.a.name, mode)
                self.assertEqual(finder.find(name), str(self.a))
                self.assertEqual(finder.find(name, 21), str(self.b))
                self.assertEqual(finder.find(name, 20), str(self.a))
                self.assertIsNone(finder.find(name, 22))
                self.assertIsNone(finder.find(name, 0))

    def test_recheck_index_after_rename_or_removal(self):
        finder = FileFinder([str(self.root)], "hash")
        name = privacy_name(self.a.name, "hash")
        found = Path(finder.find(name))
        size = found.stat().st_size
        found.unlink()
        self.assertIsNone(finder.find(name, size))
        fallback = Path(finder.find(name))
        self.assertNotEqual(fallback, found)
        fallback.write_bytes(b"")
        self.assertIsNone(finder.find(name, 21))
        self.assertEqual(finder.find(name, 0), str(fallback))

    def test_explicit_shares_take_priority_over_an_older_scan(self):
        finder = FileFinder([str(self.a.parent)], "hash")
        name = privacy_name(self.a.name, "hash")
        self.assertEqual(finder.find(name), str(self.a))
        finder.note_path(self.b)
        self.assertEqual(finder.find(name, 21), str(self.b))
        self.assertEqual(finder.find(name, 20), str(self.a))
        self.b.unlink()
        self.assertIsNone(finder.find(name, 21))

    def test_only_bare_names_even_with_an_older_server(self):
        finder = FileFinder([self.dirs[0]])
        for name in (str(self.b), os.path.relpath(self.b, self.dirs[0]), "", "..", None,
                     self.a.name + "\x00", "x/y", "x\\y"):
            with self.subTest(name=name):
                self.assertIsNone(finder.find(name))

    def test_overlapping_roots_do_not_drop_deeper_media_or_count_files_twice(self):
        deep = self.a.parent / "sub"
        deep.mkdir()
        target = deep / "find.mkv"
        target.touch()
        finder = FileFinder([str(self.root), self.dirs[0], str(self.root)], "hash")
        finder.MAX_DEPTH = 1
        name = privacy_name(self.a.name, "hash")
        self.assertEqual(finder.find(privacy_name(target.name, "hash")), str(target))
        self.assertCountEqual(finder._index[name], [str(self.a), str(self.b)])

    def test_index_budget_also_applies_to_a_single_directory(self):
        finder = FileFinder(self.dirs[:1])
        finder.MAX_FILES = 4
        for i in range(9):
            (self.a.parent / str(i)).touch()
        with self.assertLogs(level="WARNING"):
            finder._rebuild()
        self.assertEqual(len(finder._index), 4)

    def test_invalidation_while_walking_survives_publication(self):
        finder = FileFinder([self.dirs[0]], "hash")
        walk = finder._files

        def scan():
            yield from walk()
            finder.note_path(self.b.parent / "another-file.mkv")

        finder._files = scan
        name = privacy_name(self.a.name, "hash")
        self.assertIsNone(finder.find(name, 21))
        self.assertEqual(finder.find(name, 21), str(self.b))

    def test_room_can_keep_both_versions_and_undo_without_name_collision(self):
        server = Server()
        room = Room("观影")
        user = Member(Mock(), "A", "user")
        user.room = room
        room.members[user.name] = room.owner = user
        items = [dict(kind="file", name=self.a.name, size=size) for size in (20, 21, 20)]
        server._on_pl_add(user, dict(items=items, queue_only=True))
        self.assertEqual([it["size"] for it in room.items], [20, 21])
        server._on_pl_add(user, dict(items=[items[1]], select=True))
        self.assertEqual(room.current, room.items[1]["id"])
        target = room.items[0]["id"]
        server._on_pl_remove(user, dict(id=target))
        self.assertEqual([it["size"] for it in room.items], [21])
        server._on_trash(user, dict(op="restore", id=target))
        self.assertEqual([it["size"] for it in room.items], [20, 21])
        self.assertEqual(room.current, room.items[1]["id"])
        # An older publisher may omit size. That alone isn't a new copy.
        server._on_pl_add(user, dict(items=[dict(kind="file", name=self.a.name)], queue_only=True))
        self.assertEqual(len(room.items), 2)


class RoomSelection(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_size_already_open_is_not_the_shared_item(self):
        with tempfile.TemporaryDirectory() as root:
            opened = Path(root) / "clip.mp4"
            opened.write_bytes(b"first")
            s = SyncPlugin()
            ctx = Mock()
            ctx.bridge.m = {"path": str(opened), "file-size": 5, "pause": False}
            ctx.bridge.mpv.set = AsyncMock()
            ctx.bridge.mpv.command = AsyncMock()
            ctx.bridge.cfg.str.return_value = "raw"
            ctx.bridge.cfg.list.return_value = [root]
            ctx.bridge.cfg.bool.return_value = False
            await s.on_enable(ctx)
            ctx.bridge.plugins = {"sync": s}
            ctx.bridge.post = lambda fn, *args: asyncio.create_task(fn(*args))
            s.net = Mock(connected=True)
            s._changed = Mock()
            s.joined, s._desktop = True, True
            s.current = 1
            s.items = [dict(kind="file", id=1, name=opened.name, size=6)]
            s._apply = AsyncMock()
            future = await s._ensure_loaded()
            self.assertEqual(await future, {"found": False})
            self.assertEqual(s.missing, 1)
            self.assertIsNone(s.loaded_item)
            s.mpv.command.assert_not_called()
            s._apply.assert_not_awaited()
            s._report(12)
            report = s.net.send.call_args.args[0]
            self.assertIsNone(report["file"])
            self.assertIsNone(report["pos"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
