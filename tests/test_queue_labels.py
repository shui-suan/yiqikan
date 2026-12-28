"""Personal labels, identity, locking and all-or-nothing multi-part adds."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import queue_store as Q
from yqk.common import MAX_LINE, BridgeError, encode
from yqk.public_list import export_list, loads


BASE = "https://www.bilibili.com/video/BV17Ky6zqETA/"


def batch(count=5):
    return [dict(url=BASE + "?p=%d" % n, title="第 %d 集" % n,
                 duration=42 if n % 2 == 1 else None) for n in range(1, count + 1)]


class Labels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-labels-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.queue = self.root / "queue.json"
        self.store = Q.QueueStore(tmp.name)

    def test_unfiltered_summary_handles_empty_results_and_external_edits(self):
        ids = self.store.add_batch(batch(120))["ids"]
        self.store.labels(dict(ids=[ids[1]], group="周末"))
        self.store.labels(dict(ids=ids[102:], group="Ａbc"))
        self.store.labels(dict(ids=[ids[-1]], group="abc"))
        self.assertNotIn("groups", self.store.search({}))
        first = self.store.search(dict(labels=True, query="不存在"))
        self.assertEqual((first["items"], first["groups"]), ([], ["周末", "Ａbc"]))
        first["groups"].clear()
        with patch.object(Q, "_group_pages", side_effect=AssertionError("cached summary rebuilt")), \
             patch.object(Q, "_labels", wraps=Q._labels) as labels:
            page = self.store.search(dict(labels=True, limit=8, offset=40))
            self.assertEqual(labels.call_count, 8)
            self.assertEqual(page["total"], 120)
            self.assertEqual(page["items"][0]["index"], 40)
            self.assertEqual(page["groups"], ["周末", "Ａbc"])
        old = self.queue.stat()
        other = Q.QueueStore(self.root)
        other.labels(dict(ids=[ids[1]], group="周五"))
        os.utime(self.queue, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.assertEqual(self.store.search(dict(labels=True))["groups"], ["周五", "Ａbc"])
        other.remove(ids[1])
        self.assertEqual(self.store.search(dict(labels=True))["groups"], ["Ａbc"])
        self.assertEqual(self.store.search(dict(labels=True, trash=True))["groups"], ["周五"])

    def test_thousand_long_groups_fit_the_wire_and_are_complete(self):
        names = ["🎥" * 28 + "%04d" % i for i in range(1000)]
        self.store.add([dict(Q.make_item({"input": BASE, "title": "🍿" * 200}), local_group=n) for n in names])
        found, page = [], 0
        while True:
            part = self.store.search(dict(labels=True, groups_page=page))
            self.assertLess(len(encode(part)), MAX_LINE)
            self.assertTrue(part["items"])
            found.extend(part["groups"])
            if "groups_next" not in part:
                break
            self.assertEqual(part["groups_next"], page + 1)
            page += 1
        self.assertGreater(page, 0)
        self.assertEqual(found, names)
        for invalid in (-1, 1.5, False, {}, "1"):
            with self.assertRaises(BridgeError):
                self.store.search(dict(labels=True, groups_page=invalid))

    def test_connection_rows_do_not_poison_public_group_cache(self):
        self.store.add_batch(batch(1), group="本地分组")
        opts = dict(labels=True)
        self.assertEqual(self.store.search(opts)["groups"], ["本地分组"])
        key = self.store.add_private([{"id": "private-key", "name": "夜曲.mkv"}])["ids"][0]
        self.store.labels({"ids": [key], "group": "临时分组"})
        for local_names in (True, False):
            result = self.store.search(opts, local_names=local_names)
            self.assertEqual(result["groups"], ["本地分组", "临时分组"])
            self.assertNotIn("private-key", str(result))
            self.assertEqual(result["items"][-1]["title"], "夜曲.mkv" if local_names else "私有片库")
        self.assertEqual(self.store.search(dict(query="夜曲"))["total"], 0)
        with patch.object(Q, "_group_pages", side_effect=AssertionError("rebuilt mixed groups")):
            self.assertEqual(self.store.search(opts)["groups"], ["本地分组", "临时分组"])
        other = Q.QueueStore(self.root)
        other.labels({"ids": [other.load()["items"][0]["id"]], "group": "新分组"})
        self.assertEqual(self.store.search(opts)["groups"], ["新分组", "临时分组"])
        self.assertNotIn("临时分组", self.queue.read_text(encoding="utf-8"))
        self.store.forget_private()
        self.assertEqual(self.store.search(opts)["groups"], ["新分组"])

    def test_search_cache_is_scoped_to_view_and_verified_file(self):
        entry = self.store.add_batch(batch(1), group="周末", tags=["动漫"])["ids"][0]
        options = dict(query="动漫", labels=True)
        self.store.search(options)["items"][0]["tags"].clear()
        with patch.object(Q, "public_item", wraps=Q.public_item) as display:
            self.assertEqual(self.store.search(options)["items"][0]["tags"], ["动漫"])
            self.assertEqual(self.store.search(dict(query="动漫"))["total"], 0)
            display.assert_not_called()
        other = Q.QueueStore(self.root)
        stamp = self.queue.stat()
        other.labels(dict(ids=[entry], group="周三", tags=["电影"]))
        self.assertEqual(stamp.st_size, self.queue.stat().st_size)
        os.utime(self.queue, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.store.search(options)["total"], 0)
        self.assertEqual(self.store.search(dict(query="电影", labels=True))["items"][0]["group"], "周三")
        other.clear()
        self.assertEqual(self.store.search(dict(query="电影", labels=True))["total"], 0)
        self.assertEqual(self.store.search(dict(query="电影", labels=True, trash=True))["total"], 1)

    def test_search_privacy_and_concurrent_snapshot_change(self):
        private = self.root / "private.mkv"
        private.touch()
        entry = self.store.add([Q.make_item(dict(input=str(private), title="secret"))])["ids"][0]
        self.assertEqual(self.store.search(dict(query="secret"))["total"], 1)
        self.store.privacy = "hash"
        self.assertEqual(self.store.search(dict(query="secret"))["total"], 0)
        self.store.privacy = "raw"
        # Hold one worker's view across a write. Its results must neither
        # borrow the new view's labels nor poison subsequent lookups.
        old = self.store._snapshot()
        self.store.update(entry, title="fresh")
        self.assertEqual(self.store.search(dict(query="fresh"))["total"], 1)
        with patch.object(self.store, "_snapshot", return_value=old):
            self.assertEqual(self.store.search(dict(query="secret"))["total"], 1)
        self.assertEqual(self.store.search(dict(query="secret"))["total"], 0)
        self.assertEqual(self.store.search(dict(query="fresh"))["total"], 1)

    def test_scalar_compatibility_and_trash(self):
        private = self.root / "local.mkv"
        private.touch()
        file = Q.make_item(dict(input=str(private)))
        item = Q.make_item(dict(input=BASE))
        ids = [file["id"], item["id"]]
        self.queue.write_text(json.dumps(dict(items=[file, item])), encoding="utf8")
        before = self.queue.read_bytes()
        plain = self.store.labels(dict(ids=ids))
        self.assertEqual(plain["items"], [dict(id=i, group="", tags=[]) for i in ids])
        self.assertEqual(self.queue.read_bytes(), before)
        self.store.set_current(ids[0])
        change = self.store.labels(dict(ids=ids, group=" 隐私分组 ", tags=["收藏", "ＡBC", "abc", "  收藏 "]))
        self.assertEqual(change["items"], [dict(id=i, group="隐私分组", tags=["收藏", "ＡBC"]) for i in ids])
        self.assertEqual(self.store.labels(dict(ids=ids)), change)
        self.assertEqual(self.store.load()["current_id"], ids[0])
        disk = json.loads(self.queue.read_bytes())
        self.assertEqual(disk["v"], 1)
        for row in disk["items"]:
            self.assertFalse(any(isinstance(v, (list, dict)) for v in row.values()))
        self.assertNotIn("隐私分组", str(Q.public_item(self.store.get(ids[0]))))
        self.assertNotIn("收藏", str(self.store.page()))
        self.assertNotIn("隐私分组", str(export_list(self.store)))
        self.store.clear()
        self.assertNotIn("收藏", str(self.store.trash("queue.trash.list", {})))
        store = Q.QueueStore(self.root)
        page = store.search(dict(trash=True, labels=True, tag="abc"))
        self.assertEqual(page["total"], 2)
        for key in reversed(ids):
            store.trash("queue.trash.restore", dict(id=key))
        self.assertEqual(store.labels(dict(ids=ids))["items"], change["items"])
        self.assertEqual([r["id"] for r in store.load()["items"]], ids)

    def test_edits_are_atomic_and_optimistic(self):
        ids = self.store.add_batch(batch(3))["ids"]
        first = self.store.labels(dict(ids=ids, group="甲", tags=["a"]))
        a = self.store.labels(dict(ids=ids[1:], rev=first["rev"], tags=["b"]))
        self.assertEqual(a["rev"], first["rev"] + 1)
        self.assertEqual(self.store.labels(dict(ids=ids[1:], tags=["b"])), a)
        self.assertEqual(a["items"][0]["group"], "甲")
        before = self.queue.read_bytes()
        for fields in [dict(ids=ids, rev=first["rev"], tags=[]), dict(ids=[ids[0], "missing"], group="乙")]:
            with self.assertRaises(BridgeError) as e:
                self.store.labels(fields)
            self.assertEqual(e.exception.code, "STALE_QUEUE")
            self.assertEqual(before, self.queue.read_bytes())
        self.store.labels(dict(ids=ids, group=""))
        self.assertEqual(self.store.labels(dict(ids=ids))["items"][0]["tags"], ["a"])
        self.store.labels(dict(ids=ids, tags=[]))
        disk = self.queue.read_text("utf8")
        self.assertNotIn("local_group", disk)
        self.assertNotIn("local_tags", disk)

    def test_search_opt_in_filter_and_page_budget(self):
        ids = self.store.add_batch(batch(120))["ids"]
        self.store.labels(dict(ids=ids[60:80], group="新番", tags=["Q版", "🐱"]))
        self.assertEqual(self.store.search(dict(query="新番"))["total"], 0)
        self.assertEqual(self.store.search(dict(group=""))["total"], 100)
        self.assertEqual(self.store.search(dict(group="新番", tag="ｑ版"))["total"], 20)
        self.assertEqual(self.store.search(dict(group="新番", tag="未归档"))["total"], 0)
        result = self.store.search(dict(labels=True, query="第 新番 版", offset=12))
        self.assertEqual([row["id"] for row in result["items"]], ids[72:80])
        self.assertEqual(result["items"][0]["tags"], ["Q版", "🐱"])
        self.assertNotIn("local_group", str(result))
        self.assertNotIn("tags", self.store.search(dict(group="新番"))["items"][0])
        for key in ids[:8]:
            self.store.update(key, title="星" * 200)
        tags = ["🍿" * 15 + str(i) for i in range(8)]
        many = self.store.labels(dict(ids=ids[:50], group="🎬" * 32, tags=tags))
        self.assertLess(len(encode(many)), MAX_LINE)
        page = self.store.search(dict(labels=True, group="🎬" * 32))
        self.assertLess(len(encode(page)), MAX_LINE)
        self.assertTrue(page["has_more"])
        self.assertEqual(page["total"], 50)

    def test_bad_label_data_cannot_orphan_a_video(self):
        key = self.store.add_batch(batch(1))["ids"][0]
        doc = json.loads(self.queue.read_bytes())
        doc["items"][0].update(local_tags={"unexpected": "object"})
        raw = json.dumps(doc).encode()
        self.queue.write_bytes(raw)
        page = self.store.search(dict(labels=True))
        self.assertIn("warning", page)
        self.assertEqual(page["items"][0]["id"], key)
        self.assertEqual(page["items"][0]["tags"], [])
        self.assertEqual(self.queue.read_bytes(), raw)
        self.store.labels(dict(ids=[key], group="恢复"))
        self.assertEqual(next(self.root.glob("queue.broken-*.json")).read_bytes(), raw)
        self.assertEqual(self.store.labels(dict(ids=[key]))["items"][0]["group"], "恢复")

    def test_invalid_labels_or_ids_never_change_store(self):
        ids = self.store.add_batch(batch(1))["ids"]
        before = self.queue.read_bytes()
        for payload in [None, {}, {"ids": ids * 2}, {"ids": [0]}, {"ids": ids, "extra": 5},
                        {"ids": ids, "tags": [""]}, {"ids": ids, "tags": "x"}, {"ids": ids, "tags": [1]},
                        {"ids": ids, "tags": ["x"] * 9}, {"ids": ids, "tags": ["x" * 17]},
                        {"ids": ids, "group": 2}, {"ids": ids, "group": r"D:\private"},
                        {"ids": ids, "group": "x" * 33}, {"ids": ids, "group": " "},
                        {"ids": ids, "group": "猫\n狗"}, {"ids": ids, "tags": ["\ud800"]},
                        {"ids": ids, "rev": True}, {"ids": ids, "tags": ["\u200d"]}]:
            with self.assertRaises(BridgeError):
                self.store.labels(payload)
        for args in [dict(labels=1), dict(group=False), dict(tag=[])]:
            with self.assertRaises(BridgeError):
                self.store.search(args)
        self.assertEqual(before, self.queue.read_bytes())

    def test_add_once_in_order_and_skip_duplicates(self):
        rows = batch()
        with patch.object(Q, "write_json", wraps=Q.write_json) as writes:
            result = self.store.add_batch([rows[2], rows[0], rows[2], rows[1]], group="周末", tags=["看"])
            self.assertEqual(writes.call_count, 1)
            self.assertEqual(result["added"], 3)
            self.assertEqual(result["ids"][0], result["ids"][2])
            self.assertEqual(result["deduped"], [result["ids"][0]])
            duplicate = self.store.add_batch([dict(url=BASE, title="另一个")], group="新组")
            self.assertEqual(writes.call_count, 1)
            self.assertEqual(duplicate["added"], 0)
        self.store.set_current(result["ids"][0])
        self.assertEqual(self.store.add_batch(rows)["added"], 2)
        page = self.store.load()
        self.assertEqual(page["current_id"], result["ids"][0])
        self.assertEqual([i["title"] for i in page["items"]], ["第 %d 集" % i for i in [3, 1, 2, 4, 5]])
        self.assertEqual(page["items"][0]["dur"], 42)
        self.assertEqual(self.store.search(dict(group="周末"))["total"], 3)

    def test_all_or_nothing_at_capacity_and_interrupted_write(self):
        self.store.add_batch(batch(3))
        before = self.queue.read_bytes()
        with patch.object(Q, "MAX_ITEMS", 4):
            with self.assertRaises(BridgeError):
                self.store.add_batch(batch(5))
        for rows in [[], None, batch(201), batch(3) + [dict(url="file:///private")], [None]]:
            with self.assertRaises(BridgeError):
                self.store.add_batch(rows)
        with patch.object(Q.os, "replace", side_effect=OSError):
            with self.assertRaises(BridgeError) as err:
                self.store.add_batch(batch(4))
            self.assertEqual(err.exception.code, "STORAGE_ERROR")
        self.assertEqual(self.queue.read_bytes(), before)
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_concurrent_public_import_and_series_selection(self):
        rows = batch(200)
        content = json.dumps(dict(format="yiqikan.list", version=1, items=[
            dict(url=r["url"], title=r["title"]) for r in rows]), ensure_ascii=False)

        def save(n):
            return Q.QueueStore(self.root).add_batch(rows if n % 2 else loads(content))

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(save, range(6)))
        self.assertEqual(sum(r["added"] for r in results), 200)
        self.assertEqual({r["rev"] for r in results}, {1})
        self.assertTrue(all(r["ids"] == results[0]["ids"] for r in results))
        self.assertEqual(self.store.load()["current_id"], None)


if __name__ == "__main__":
    unittest.main()
