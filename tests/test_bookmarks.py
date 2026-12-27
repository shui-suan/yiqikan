"""Local bookmarks: corruption, shared writers, wire size and export privacy."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import history as B
from yqk.common import BridgeError
from yqk.queue_store import file_lock


class BookmarksTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="yqk-bookmarks-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = B.Bookmarks(self.root)
        self.path = Path(self.store.path)
        self.key = B.media_id(r"f:C:\Users\secret\movie.mkv")
        self.other = B.media_id("u:https://private.example/?token=SECRET")

    def fails(self, code, method, *args):
        with self.assertRaises(BridgeError) as why:
            method(*args)
        self.assertEqual(why.exception.code, code)
        self.assertNotIn(str(self.root), why.exception.message)

    def test_precision_order_restart_and_private_identity(self):
        late = self.store.add(self.key, 3601.00099, "  笑场  ")
        early = self.store.add(self.key, 0)
        other = self.store.add(self.other, 1)
        again = B.Bookmarks(self.root)
        self.assertEqual(set(late), {"id", "pos", "note", "highlight"})
        self.assertEqual(late["pos"], 3601.001)
        self.assertEqual(late["note"], "笑场")
        self.assertEqual(again.page(self.key)["items"], [early, late])
        self.assertEqual(again.get(self.key, early["id"]), early)
        text = self.path.read_text("utf-8")
        self.assertEqual(json.loads(text)["items"][0]["ms"], 3601001)
        for leak in ("Users", "secret", "SECRET", ".example", "movie.mkv", "token"):
            self.assertNotIn(leak, text)
        self.assertNotIn(self.key, json.dumps(again.page(self.key)))
        for method in (again.get, again.remove):
            self.fails("BOOKMARK_NOT_FOUND", method, self.key, other["id"])
        self.assertEqual(again.remove(self.key, late["id"])["items"], [early])
        self.assertEqual(self.store.get(self.other, other["id"]), other)
        self.fails("BOOKMARK_NOT_FOUND", again.get, self.key, late["id"])

    def test_invalid_input_does_not_create_storage(self):
        for pos in (None, False, True, -1, "12", float("nan"), float("inf"), 10**400, 1e7 + 1, {}, []):
            self.fails("BAD_REQUEST", self.store.add, self.key, pos)
        for note in (None, [], {}, 1, "x\n", "\0", "哈" * 81, "😀" * 61, "\ud800", "\u202e", "\u2029"):
            self.fails("BAD_REQUEST", self.store.add, self.key, 1, note)
        for key in ("", None, "u:https://example.org", "q" * 64, "a" * 65):
            self.fails("BAD_REQUEST", self.store.add, key, 1)
        self.fails("BAD_REQUEST", B.media_id, "\ud800")
        for invalid in ("true", 1, 0, None, ["high"]):
            self.fails("BAD_REQUEST", self.store.add, self.key, 1, "", invalid)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.store.add(self.key, 1e7, "😀" * 60)["pos"], 1e7)

    def test_file_lock_and_concurrent_writers(self):
        with file_lock(self.store.lock):
            self.fails("STORAGE_BUSY", B.Bookmarks(self.root, lock_timeout=0).add, self.key, 0)
        def save(i):
            return B.Bookmarks(self.root).add(self.key, i)
        with ThreadPoolExecutor(max_workers=6) as pool:
            expected = list(pool.map(save, range(18)))
        self.assertEqual(self.store.page(self.key)["items"], expected)

    def test_bound_keeps_full_list_in_one_desktop_frame(self):
        for i in range(B.BOOKMARKS_PER_MEDIA):
            self.store.add(self.key, i, "哈" * 80)
        before = self.path.read_bytes()
        page = self.store.page(self.key)
        self.assertLess(len(json.dumps(page, ensure_ascii=False).encode("utf-8")), 40 * 1024)
        self.fails("BOOKMARK_FULL", self.store.add, self.key, 42)
        with patch.object(B, "BOOKMARK_LIMIT", B.BOOKMARKS_PER_MEDIA):
            self.fails("BOOKMARK_FULL", self.store.add, self.other, 29)
        self.assertEqual(before, self.path.read_bytes())
        self.store.add(self.other, 0)

    def test_broken_json_preserved_before_repair(self):
        raw = b'\xffbad'
        self.path.write_bytes(raw)
        self.assertIn("warning", self.store.page(self.key))
        self.fails("STORAGE_ERROR", self.store.ticket, self.key, "未完")
        self.assertEqual(self.path.read_bytes(), raw)
        with patch.object(B, "preserve_damaged", side_effect=OSError(str(self.root))):
            self.fails("STORAGE_ERROR", self.store.add, self.key, 2)
        self.assertEqual(self.path.read_bytes(), raw)
        mark = self.store.add(self.key, 4)
        self.assertEqual([f.read_bytes() for f in self.root.glob("bookmarks.broken-*.json")], [raw])
        self.assertEqual(self.store.page(self.key)["items"], [mark])

    def test_bad_rows_are_quarantined(self):
        mark = self.store.add(self.key, 42)
        row = json.loads(self.path.read_bytes())["items"][0]
        data = [row, row, None, [], True]
        for j, change in enumerate((dict(ms=-1), dict(ms=True), dict(note="\n"),
                                    dict(note="x" * 81), dict(unknown=True), dict(media="private"))):
            data.append(dict(row, id="b_%024x" % j, **change))
        raw = json.dumps({"v": 1, "items": data}).encode()
        self.path.write_bytes(raw)
        page = self.store.page(self.key)
        self.assertEqual(page["items"], [mark])
        self.assertIn("warning", page)
        self.store.remove(self.key, mark["id"])
        self.assertEqual(self.store.page(self.key)["items"], [])
        self.assertEqual(next(self.root.glob("bookmarks.broken-*.json")).read_bytes(), raw)

    def test_unsupported_large_or_unwritable_archive_remains_untouched(self):
        for raw in (b'{"v": 2, "items": []}', b'x' * (B.BOOKMARK_BYTES + 1)):
            self.path.write_bytes(raw)
            self.fails("STORAGE_ERROR", self.store.add, self.key, 3)
            self.assertEqual(self.path.read_bytes(), raw)
        self.path.write_bytes(b'{"v":1,"items":[]}')
        with patch.object(B, "write_json", side_effect=OSError(str(self.root))):
            self.fails("STORAGE_ERROR", self.store.add, self.key, 3)
        self.assertEqual(self.path.read_bytes(), b'{"v":1,"items":[]}')
        self.assertFalse(list(self.root.glob("bookmarks.broken-*.json")))

    def test_ticket_only_contains_safe_label_and_ordered_times(self):
        mark = self.store.add(self.key, 3621.123, "https://private.example/SECRET?t=1")
        self.store.add(self.key, 0.001, r"C:\secret\notes")
        self.store.add(self.key, 3.234, "YQK4-local abc " + "x" * 43, highlight=True)
        self.store.add(self.other, 5.67)
        out = self.store.ticket(self.key, "星际穿越 第2集.mkv")
        self.assertIn("星际穿越 第2集", out)
        self.assertIn("00:00:03.234 · 高能 02", out)
        self.assertLess(out.index("00:00:00.001"), out.index("01:00:21.123"))
        for leak in ("secret", "SECRET", "YQK4", "x" * 43, "00:00:05.670", self.key, mark["id"]):
            self.assertNotIn(leak, out)

    def test_unsafe_title_is_replaced_whole(self):
        for value in (None, 42, [], "x" * 121, r"标题 C:\private\clip.mkv", r"\\NAS\movies",
                      "/home/you/secret", "file:///private", "https://host/video?access=abc",
                      "【示例】 //domain?token=secret", "name.net?pwd=123", "a%2Fb%3Ftoken",
                      "ＹＱＫ４－local", "YQK4-LAN secret", "A" * 43, "-" * 43, "标题" + "_" * 43,
                      "![name](target)", "<script>", "hidden\n# title", "foo\u202e", "\udfff"):
            with self.subTest(value=value):
                self.assertIn("本机影片", self.store.ticket(self.key, value))


if __name__ == "__main__":
    unittest.main(verbosity=2)
