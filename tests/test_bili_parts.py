"""Bilibili part identity from browser links to private and room playlist views."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import danmaku
from yqk.control import _display_page
from yqk.history import key_of
from yqk.media import desktop_label, normalize_url, same_target
from yqk.plugins.room_api import RoomApi
from yqk.queue_store import QueueStore, make_item, same_media


BV = "BV17Ky6zqETA"
BASE = "https://www.bilibili.com/video/" + BV + "/"
EMBED = "https://player.bilibili.com/player.html?"


class Parts(unittest.TestCase):
    def test_watch_queries_paths_and_embeds_resolve_to_same_target(self):
        expected = BASE + "?p=3"
        for url in (BASE + "?spm=1&p=3&token=private", BASE + "?spm=1&amp;p=3",
                    BASE + "?page=3", BASE + "p3/", BASE + "index_3.html",
                    BASE + "p2?p=3&page=8", "https://m.bilibili.com/video/bv17Ky6zqETA?p=003",
                    EMBED + "bvid=" + BV + "&aid=999&cid=123&page=3&autoplay=1",
                    EMBED + "theme=dark&amp;bvid=" + BV + "&amp;p=3",
                    "https://www.bilibili.com/list/ml123?bvid=" + BV + "&p=3&oid=789"):
            with self.subTest(url=url):
                self.assertEqual(normalize_url(url), expected)
                self.assertTrue(same_target(expected, url))
                self.assertEqual(make_item({"input": url})["uri"], expected)
        av = "https://www.bilibili.com/video/av123/?p=2"
        self.assertEqual(normalize_url(EMBED + "aid=123&page=2"), av)
        self.assertEqual(normalize_url("https://www.bilibili.com/list/abc?aid=123&p=2"), av)
        limit = BASE + "?p=9007199254740991"
        self.assertEqual(normalize_url(limit), limit)
        self.assertEqual(normalize_url("https://m.bilibili.com/video/AV123/index_2.html"), av)

    def test_only_valid_positive_numbers_and_watch_pages(self):
        for value in ("1", "000", "", "-1", "1.5", "2e3", "²", "９", "123X", "9007199254740992", "9" * 5000):
            self.assertEqual(normalize_url(BASE + "?p=" + value), BASE)
        for url in ("https://example.com/video/" + BV + "/index_3.html?spm=1&amp;p=3",
                    "https://notbilibili.com/video/" + BV + "/?p=2&sig=ABC%2B%3D",
                    "https://player.bilibili.com.example.org/player.html?aid=123&page=2",
                    EMBED + "bvid=other&cid=22&page=3",
                    "https://www.bilibili.com/list/ml123?cid=111&p=3",
                    "https://cdn.example/movie.mp4?v=1&page=3&sig=z%2b&n=2&n=1"):
            self.assertEqual(normalize_url(url), url)
            self.assertNotIn("P3", desktop_label({"kind": "url", "uri": url}))

    def test_parts_have_distinct_identity_and_select_matching_danmaku(self):
        first, second = (make_item({"input": BASE + "?p=" + p}) for p in ("1", "2"))
        self.assertFalse(same_media(first, second))
        self.assertNotEqual(key_of(first), key_of(second))
        self.assertFalse(same_target(first["uri"], second["uri"]))
        pages = [{"cid": 111, "part": "首段"}, {"cid": 222, "part": "后续"}]
        with patch.object(danmaku, "_json", return_value={"data": {"pages": pages, "title": "课程"}}):
            self.assertEqual(danmaku.resolve(second["uri"]), (222, "课程  P2 后续"))

    def test_labels_are_display_only_and_keep_signed_input_hidden(self):
        rows = [{"kind": "url", "id": 1, "uri": BASE + "?p=2&token=private"},
                {"kind": "url", "id": 2, "uri": BASE + "?p=3", "title": "课程"},
                {"kind": "url", "id": 3, "uri": BASE + "?p=4", "title": "课程 p04 第四课"}]
        original = json.dumps(rows)
        personal = _display_page({"items": rows})["items"]
        view = SimpleNamespace(items=rows, my_name="甲", current=1, _playlist_rev=1)
        room = RoomApi._playlist_page(view)["items"]
        self.assertEqual([r["title"] for r in personal], ["P2 · B站视频", "P3 · 课程", "课程 p04 第四课"])
        self.assertEqual([r["title"] for r in personal], [r["label"] for r in room])
        self.assertEqual(json.dumps(rows), original)
        for value in ("private", "uri", BV):
            self.assertNotIn(value, json.dumps(personal))
        self.assertEqual(desktop_label({"kind": "file", "name": "#abc"}), "（隐藏的文件名）")

    def test_labels_match_whole_part_not_substrings(self):
        item = {"kind": "url", "uri": BASE + "?p=2"}
        for title in ("剧集 P02", "P20 p0002!", "上集p2后续"):
            self.assertEqual(desktop_label(item, title), title)
        for title in ("剧集 P20", "AP2", "P0023", "5p2", "P" + "8" * 5000):
            self.assertTrue(desktop_label(item, title).startswith("P2 · "))

    def test_search_and_trash_retain_part_labels_without_storing_them(self):
        with tempfile.TemporaryDirectory() as folder:
            store = QueueStore(folder)
            store.add([make_item({"input": BASE + "?p=2"}), make_item({"input": BASE + "p3"})])
            self.assertNotIn("title", store.load()["items"][0])
            self.assertEqual(store.search({"query": "p2"})["items"][0]["title"], "P2 · B站视频")
            store.clear()
            self.assertEqual(store.search({"query": "P3", "trash": True})["items"][0]["title"], "P3 · B站视频")


if __name__ == "__main__":
    unittest.main()
