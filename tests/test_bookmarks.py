"""Local bookmarks: corruption, shared writers, wire size and export privacy."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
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

    def test_clip_range_persistence_and_point_replay(self):
        mark = self.store.add(self.key, 1, "单点")
        clip = self.store.add(self.key, 1, "片段", True, 26.0001)
        self.assertNotIn("end_pos", mark)
        self.assertEqual(clip["end_pos"], 26)
        self.assertEqual(B.Bookmarks(self.root).page(self.key)["items"], [mark, clip])
        text = self.store.ticket(self.key, "电影")
        self.assertIn("00:00:01.000–00:00:26.000", text)
        rows, counts = self.store.replay_rows(self.key, 100, 100)
        self.assertEqual(rows, [dict(pos=1, note="片段", highlight=True)])
        self.assertEqual(counts, dict(merged=1))
        for end in (True, 0, 1.0999, "26", float("inf"), float("nan"), 1e7+1):
            self.fails("BAD_REQUEST", self.store.add, self.key, 1, "", False, end)
        data = json.loads(self.path.read_bytes())
        for end in (False, None, -1, 1099, 1100.1, 10_000_000_001, "26000"):
            data["items"][1]["end_ms"] = end
            self.path.write_text(json.dumps(data), encoding="utf8")
            page = self.store.page(self.key)
            self.assertEqual(page["items"], [mark])
            self.assertIn("warning", page)

    def test_last_page_isolated_from_other_readers_edits_and_restore(self):
        original = self.store.add(self.key, 4.5, "first")
        raw = self.path.read_bytes()
        stamp = self.path.stat()
        page = self.store.page(self.key)
        page["items"][0]["note"] = "forged"
        with patch.object(B, "personal_json", wraps=B.personal_json) as decode:
            hit = self.store.page(self.key)
            decode.assert_not_called()
            self.assertEqual(hit["items"], [original])
            hit["items"][0].clear()
            self.assertEqual(self.store.page(self.key)["items"], [original])
        self.assertEqual(self.store.page(self.other)["items"], [])
        self.assertEqual(self.store.page(self.key)["items"], [original])
        # A second instance or restore can keep both mtime and length.
        self.path.write_bytes(raw.replace(b"first", b"other"))
        os.utime(self.path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.store.page(self.key)["items"][0]["note"], "other")
        self.path.write_bytes(raw)
        self.assertEqual(self.store.page(self.key)["items"], [original])
        with patch.object(B, "write_json", side_effect=OSError):
            self.fails("STORAGE_ERROR", self.store.remove, self.key, original["id"])
        self.assertEqual(self.store.page(self.key)["items"], [original])
        B.Bookmarks(self.root).remove(self.key, original["id"])
        self.assertEqual(self.store.page(self.key)["items"], [])

    def test_last_page_never_masks_corruption_or_deletion(self):
        self.store.add(self.key, 1, "test")
        self.store.page(self.key)
        self.path.write_bytes(b"!")
        for _ in range(2):
            self.assertIn("warning", self.store.page(self.key))
        self.path.write_bytes(b'{"v":2,"items":[]}')
        self.fails("STORAGE_ERROR", self.store.page, self.key)
        self.path.unlink()
        self.assertEqual(self.store.page(self.key)["items"], [])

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
            self.store.add(self.key, i, "哈" * 80, end_pos=9_999_999.999)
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
            self.assertNotIn(leak, self.store.ticket(self.key, "影片", include_notes=True))

    def test_ticket_notes_are_opt_in_and_plain_text(self):
        note = "伏笔：<b>惊喜</b> & **敲黑板** [回看](这里) | @friend"
        self.store.add(self.key, 42, note, highlight=True)
        self.store.add(self.key, 43)
        self.store.add(self.key, 44, "回到 12:34 用 1.5 倍速。留意对白")
        self.store.add(self.key, 45, "It's a quote. #24")
        self.store.add(self.other, 44, "不属于这里")
        plain = self.store.ticket(self.key, "测试")
        self.assertEqual(plain, self.store.ticket(self.key, "测试", include_notes=False))
        self.assertNotIn("伏笔", plain)
        rich = self.store.ticket(self.key, "测试", include_notes=True)
        self.assertIn(r"高能 01 · 伏笔：&lt;b&gt;惊喜&lt;/b&gt; &amp; \*\*敲黑板\*\* \[回看\]\(这里\) \| \@friend", rich)
        self.assertIn("书签 02\n", rich)
        self.assertIn("回到 12:34 用 1.5 倍速。留意对白", rich)
        self.assertIn(r"It&#x27;s a quote. \#24", rich)
        self.assertNotIn("不属于这里", rich)
        self.assertEqual(self.store.page(self.key)["items"][0]["note"], note)
        for bad in (0, 1, [], {}, "true", None):
            with self.assertRaises(BridgeError) as failure:
                self.store.ticket(self.key, "测试", include_notes=bad)
            self.assertEqual(failure.exception.code, "BAD_REQUEST")

    def test_notes_suppress_entire_sensitive_fragments(self):
        for note in (r"路径 C:\Users\SECRET x\episode", "文件 /home/me/SECRET", "共享 \\\\NAS\\SECRET",
                     "ＹＱＫ４－local SECRET", "1.2.3.4:1111 SECRET", "host.example/watch?auth=SECRET",
                     "https://site.test/v?token=SECRET", "file%3A%2FSECRET", "[点开](javascript:SECRET)",
                     "token=SECRET", "邀请码 SECRET", "h\u200dttps：／／safe。example／SECRET",
                     "token = SECRET", "password: SECRET", "Authorization: Bearer SECRET"):
            self.store.add(self.key, 1, note)
        rich = self.store.ticket(self.key, "测试", include_notes=True)
        self.assertNotIn("SECRET", rich)
        self.assertNotIn("Users", rich)
        self.assertIn("已隐藏", rich)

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
