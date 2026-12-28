"""Ephemeral personal queue rows, no persistent site, filename, token or relay."""
from pathlib import Path
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import private_library as dav, queue_store as queue
from yqk.common import BridgeError


def movie(n):
    return dict(id=f"{n:032x}", name=f"私密影片 EP{n}.mkv", folder=False, size=n)


class PrivateQueue(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = queue.QueueStore(tmp.name, privacy="hash")
        self.b = SimpleNamespace(plugins={}, store=self.q, _queue_changed=Mock())
        self.s = dav.Session(self.b)
        self.s.library = Mock()
        self.s.page = dict(snapshot="one", folder="", parent=None,
                           items=[dict(id="f"*32, folder=True, name="电影", size=None)]
                           + [movie(i) for i in range(1, 101)])

    def cmd(self, command, **kw):
        return self.s.command("library." + command, dict(snapshot="one", **kw))

    def durable(self, n):
        return self.q.add([queue.make_item(dict(input=f"https://example.org/{n}"))])["ids"][0]

    def check_disk(self):
        text = Path(self.q.path).read_text(encoding="utf-8")
        for token in ("私密", ":dav:", "_dav", movie(1)["id"], "/yqk-dav/"):
            self.assertNotIn(token, text)

    async def test_view_filters_whole_directory_and_never_calls_server(self):
        res = await self.cmd("view", query="私密 ｅＰ９", sort="large")
        self.assertEqual([x["size"] for x in res["items"]], list(range(99, 89, -1)) + [9])
        res = await self.cmd("view", sort="reverse", offset=40)
        self.assertEqual(res["items"][0], movie(61))
        res = await self.cmd("view", sort="small")
        self.assertTrue(res["items"][0]["folder"])
        self.assertEqual(res["items"][1], movie(1))
        self.assertFalse(self.s.library.mock_calls)

    async def test_reject_stale_foreign_folder_and_bad_shapes(self):
        for args in ({"snapshot": "old"}, {"sort": "random"}, {"path": "local"},
                     {"offset": False}, {"query": "a"*97}):
            with self.assertRaises(BridgeError):
                await self.s.command("library.view", dict({"snapshot": "one"}, **args))
        for ids in (["f"*32], [], [movie(130)["id"]], [movie(1)["id"]]*2,
                    [str(i) for i in range(201)], ["../x"], ["https://example.org/"]):
            with self.assertRaises(BridgeError):
                await self.cmd("add", ids=ids)
        self.assertEqual(self.q.load()["items"], [])

    async def test_private_queue_dedup_visible_only_locally_and_atomic_limit(self):
        a = self.durable(1)
        ids = [movie(i)["id"] for i in (7, 1)]
        with patch.object(queue, "MAX_ITEMS", 2), self.assertRaises(BridgeError):
            await self.cmd("add", ids=ids)
        self.assertEqual(self.q.page()["total"], 1)
        result = await self.cmd("add", ids=ids)
        self.assertEqual((await self.cmd("add", ids=ids))["added"], 0)
        self.b._queue_changed.assert_called_once()
        for local in (False, True):
            page = self.q.page(local_names=local)
            self.assertEqual([x["id"] for x in page["items"]], [a] + result["ids"])
            self.assertNotIn(ids[0], str(page))
            self.assertNotIn(":dav:", str(page))
            self.assertEqual("私密" in str(page), local)
            self.assertEqual(self.q.search({"query": "私密"}, local_names=local)["total"], 2 if local else 0)
        self.check_disk()
        self.assertEqual(queue.QueueStore(self.q.dir).page()["total"], 1)
        self.assertTrue(self.q.forget_private())
        self.assertEqual(self.q.page()["total"], 1)
        self.assertEqual(self.q.search({"query": "私密"}, local_names=True)["total"], 0)

    def test_move_trash_restore_and_detach_preserve_other_rows(self):
        a = self.durable(1)
        x, y = self.q.add_private([movie(1), movie(2)])["ids"]
        b = self.durable(2)
        self.q.move(y, 0)
        self.q.remove(a)
        self.q.remove(x)
        self.check_disk()
        self.q.trash("queue.trash.restore", {"id": a})
        self.q.trash("queue.trash.restore", {"id": x})
        self.assertEqual([r["id"] for r in self.q.load()["items"]], [y, a, x, b])
        self.q.remove(b)
        self.q.remove(y)
        self.q.forget_private()
        self.q.trash("queue.trash.restore", {"id": b})
        self.assertEqual([r["id"] for r in self.q.load()["items"]], [a, b])
        self.check_disk()

    def test_private_trash_never_evicts_a_durable_record(self):
        with patch.object(queue, "TRASH_LIMIT", 1):
            a = self.durable(1)
            self.q.remove(a)
            self.q.add_private([movie(1)])
            self.q.clear()
            self.q.forget_private()
            self.assertEqual(self.q.page(trash=True)["items"][0]["id"], a)

    def test_corrupt_trash_slot_does_not_break_private_undo(self):
        a = self.durable(1)
        self.q.remove(a)
        data = json.loads(Path(self.q.path).read_bytes())
        data["trash"][0]["slot"] = 100
        queue.write_json(self.q.path, data)
        self.q.add_private([movie(1)])
        self.assertEqual(self.q.page(trash=True)["total"], 1)
        self.assertEqual(self.q.page()["total"], 1)
        self.assertTrue(list(Path(self.q.dir).glob("queue.broken-*.json")))
        self.check_disk()

    def test_disconnect_during_background_expiry_cannot_restore_session(self):
        self.q.remove(self.durable(1))
        self.q.add_private([movie(1)])
        write = queue.write_json

        def close_before_commit(path, data):
            self.q.forget_private()
            return write(path, data)

        with patch.object(queue, "write_json", close_before_commit), patch.object(queue, "TRASH_AGE", -1):
            self.q.search({})
        self.assertEqual(self.q.load()["items"], [])
        self.check_disk()


if __name__ == "__main__":
    unittest.main()
