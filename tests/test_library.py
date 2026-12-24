"""Isolated personal view. Never use real media directories or account state."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_store as Q
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE


class TestLibrary(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="library-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = Q.QueueStore(tmp.name)
        self.local = self.folder / "Private_File_ABC.mp4"
        self.local.write_bytes(b"")
        records = [Q.make_item({"input": str(self.local), "title": "本地课程"})]
        for i in range(120):
            item = Q.make_item({"input": "https://video.example.org/%d?signature=HIDDEN" % i,
                                "title": "第 %03d 课 ＡbＣ" % i, "client_item_id": "internal-%d" % i})
            item.update(added_at=1600000000 + i, played=(i % 2 == 1))
            records.append(item)
        self.ids = self.store.add(records)["ids"]

    def search(self, **payload):
        return self.store.search(payload)

    def test_filter_before_pagination(self):
        self.assertEqual(self.search()["count"], 121)
        self.assertEqual(self.search(query="119  abc VIDEO.example.org")["items"][0]["index"], 120)
        a = self.search(status="played")
        b = self.search(status="played", offset=50)
        self.assertEqual((a["total"], len(a["items"]), len(b["items"])), (60, 50, 10))
        self.assertTrue(a["has_more"])
        self.assertFalse(b["has_more"])
        self.assertEqual([x["id"] for x in a["items"]+b["items"]], self.ids[2::2])
        self.assertEqual(self.search(kind="file", status="unplayed")["total"], 1)
        self.assertEqual(self.search(kind="file", status="played")["total"], 0)
        self.assertEqual(self.search(kind="url", offset=999)["items"], [])

    def test_browsing_formats_only_the_page_and_matches_the_search_view(self):
        self.store.privacy = "hash"
        for trash in (False, True):
            if trash:
                self.store.clear()
            for order in ("manual", "newest", "oldest"):
                args = dict(kind="url", trash=trash, sort=order, offset=32, limit=8)
                with patch.object(Q, "public_item", wraps=Q.public_item) as format_item:
                    page = self.search(**args)
                    self.assertEqual(format_item.call_count, 8)
                self.assertEqual(page, self.search(query="video.example.org", **args))
            hidden = self.search(kind="file", trash=trash)["items"]
            self.assertEqual(hidden[0]["title"], "（隐藏的文件名）")
            self.assertNotIn(self.folder.name, str(hidden))

    def test_only_public_strings_are_searchable(self):
        for term in ("signature", "HIDDEN", "internal", self.folder.name, "1600000001"):
            self.assertEqual(self.search(query=term)["total"], 0)
        self.assertEqual(self.search(kind="file", query="课程")["total"], 1)
        self.store.privacy = "hash"
        for trash in [False, True]:
            if trash:
                self.store.clear()
            for term in ["Private", "课程", "ABC.mp4"]:
                self.assertEqual(self.search(query=term, trash=trash, kind="file")["total"], 0)
            page = self.search(trash=trash)
            raw = json.dumps(page, ensure_ascii=False)
            for forbidden in ["Private", "internal", "HIDDEN", "课程", self.folder.name, "local_path", "uri"]:
                self.assertNotIn(forbidden, raw)
            self.assertEqual(self.search(kind="file", trash=trash)["items"][0]["title"], "（隐藏的文件名）")

    def test_sort_never_writes_or_changes_playback_order(self):
        self.store.move(self.ids[-1], 0)
        self.store.set_current(self.ids[15])
        saved = (self.folder / "queue.json").read_bytes()
        for order, first in [("newest", -1), ("oldest", 1), ("title", 1), ("manual", -1)]:
            row = self.search(kind="url", sort=order, limit=1)["items"][0]
            self.assertEqual(row["id"], self.ids[first])
        self.assertEqual((self.folder / "queue.json").read_bytes(), saved)

    def test_recycle_search_and_exact_restore_from_page_three(self):
        self.store.clear()
        row, = self.search(trash=True, query="119")["items"]
        self.assertEqual(row["id"], self.ids[-1])
        self.store.trash("queue.trash.restore", row)
        self.assertEqual(self.search(query="119")["total"], 1)
        self.assertEqual(self.search(trash=True, query="119")["total"], 0)
        self.assertEqual(self.search(trash=True, offset=119)["total"], 120)

    def test_limits_and_validation(self):
        for query in [None, 0, {}, "x"*129]:
            with self.assertRaises(BridgeError):
                self.search(query=query)
        for k in ["sort", "status", "kind", "trash"]:
            with self.assertRaises(BridgeError):
                self.search(**{k: "all+"})
        self.assertLess(len(json.dumps(self.search(limit=999), ensure_ascii=False).encode()), MAX_LINE)
        self.assertTrue(self.search(limit=999)["has_more"])

    async def test_desktop_only_and_capped_workers(self):
        b = Bridge.__new__(Bridge)
        b.store, b._library_reads = self.store, set()
        with self.assertRaises(BridgeError):
            await b.command("queue.library", {}, "entry:browser")
        jobs = [await b.command("queue.library", {}, "entry:desktop") for _ in range(4)]
        with self.assertRaises(BridgeError):
            await b.command("queue.library", {}, "entry:desktop")
        self.assertTrue(all(v["total"] == 121 for v in await asyncio.gather(*jobs)))
        self.assertFalse(b._library_reads)
        with patch.object(self.store, "search", side_effect=OSError("sensitive-path")):
            err = await (await b.command("queue.library", {}, "entry:desktop"))
        self.assertIsInstance(err, BridgeError)
        self.assertNotIn("sensitive-path", str(err))


if __name__ == "__main__":
    unittest.main()
