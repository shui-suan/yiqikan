# -*- coding: utf-8 -*-
"""Watch history on its own: when something is remembered, when it counts as
seen, what the page may see, and that a cleared entry does not come back.

Run:  python tests/test_history.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))

from yqk import history as H  # noqa: E402
from yqk.common import BridgeError  # noqa: E402


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="yqk-hist-")
        self.media = os.path.join(self.dir, "私人 影片", "Secret.Movie.2024.mkv")
        self.h = H.History(os.path.join(self.dir, "data"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def play(self, h, item, pos, dur, ended=False, title=None):
        h.begin(item, title)
        h.track(pos, dur)
        return h.note(ended)

    def file(self):
        return H.item_for(self.media)

    def test_thresholds(self):
        self.assertTrue(H.finished(9500, 10000))           # 95 %
        self.assertTrue(H.finished(9950, 10000))           # less than 60 s left
        self.assertFalse(H.finished(9000, 10000))          # 1000 s left
        self.assertFalse(H.finished(35, 90))               # a short clip stopped early can be resumed
        self.assertTrue(H.finished(82, 90))                # less than 10 % left
        self.assertFalse(H.finished(70, 90))               # 20 s = 22 % left

    def test_short_or_barely_started_is_not_remembered(self):
        self.assertFalse(self.play(self.h, self.file(), 30, 45))        # clip shorter than a minute
        self.assertFalse(self.play(self.h, self.file(), 5, 6000))       # opened and closed again
        self.assertEqual(self.h.load(), [])
        self.assertTrue(self.play(self.h, self.file(), 600, 6000))      # new entry: the page is told
        self.assertFalse(self.h.note())                                 # same place in the list: not again
        e = self.h.load()[0]
        self.assertEqual((e["pos"], e["dur"], e["done"]), (600.0, 6000.0, False))

    def test_finished_then_watched_again(self):
        self.play(self.h, self.file(), 600, 6000)
        self.h.track(5990, 6000)
        self.assertTrue(self.h.note(ended=True))          # done changes what "continue" shows
        self.assertTrue(self.h.load()[0]["done"])
        self.assertEqual(self.h.to_item(self.h.load()[0])["start_pos"], 0.0)   # seen: from the start
        self.h.track(100, 6000)
        self.assertTrue(self.h.note())                    # sought back: not done any more
        item = self.h.to_item(self.h.load()[0])
        self.assertEqual(item["start_pos"], 98.0)         # a little before where it stopped
        self.assertEqual(item["local_path"], os.path.abspath(self.media))

    def test_page_shows_no_path_or_address(self):
        self.play(self.h, self.file(), 600, 6000)
        url = "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2&token=SECRET"
        self.play(self.h, {"kind": "url", "uri": url}, 700, 1400, title="第二集 预告")
        raw = json.dumps(self.h.page(), ensure_ascii=False)
        for leak in ("私人 影片", self.dir, "SECRET", "BV17Ky6zqETA", "local_path", "uri", "key"):
            self.assertNotIn(leak, raw)
        items = self.h.page()["items"]
        self.assertEqual([x["title"] for x in items], ["第二集 预告", "Secret.Movie.2024.mkv"])
        self.assertEqual(items[0]["host"], "bilibili.com")
        self.assertNotIn("host", items[1])
        self.assertEqual(set(items[0]), {"id", "title", "kind", "host", "pos", "dur", "updated", "done"})

    def test_hidden_file_names(self):
        hidden = H.History(os.path.join(self.dir, "data"), privacy="hash")
        self.play(hidden, self.file(), 600, 6000)
        raw = json.dumps(hidden.page(), ensure_ascii=False)
        self.assertNotIn("Secret", raw)
        self.assertEqual(hidden.page()["items"][0]["title"], "（隐藏的文件名）")

    def test_url_title_never_shows_an_address(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.h.begin({"kind": "url", "uri": url}, url)            # mpv's title is the address itself
        self.h.learn_title("C:\\Users\\someone\\video.mp4")      # or a path
        self.h.track(700, 1400)
        self.h.note()
        self.assertEqual(self.h.page()["items"][0]["title"], "youtube.com")

    def test_cleared_entry_does_not_come_back(self):
        self.play(self.h, self.file(), 600, 6000)
        hid = self.h.load()[0]["id"]
        self.assertEqual(self.h.remove(hid)["items"], [])
        self.h.track(700, 6000)
        self.assertFalse(self.h.note())                   # same playback: stays removed
        self.assertEqual(self.h.load(), [])
        self.play(self.h, self.file(), 800, 6000)         # opened again later: remembered again
        self.assertEqual(len(self.h.load()), 1)
        self.h.clear()
        self.h.track(900, 6000)
        self.assertFalse(self.h.end())
        self.assertEqual(self.h.load(), [])
        with self.assertRaises(BridgeError):
            self.h.remove(hid)

    def test_order_limit_and_broken_file(self):
        for n in range(H.LIMIT + 5):
            self.play(self.h, {"kind": "url", "uri": "https://example.org/v/%d" % n}, 100, 1000)
        items = self.h.load()
        self.assertEqual(len(items), H.LIMIT)
        self.assertEqual(items[0]["uri"], "https://example.org/v/%d" % (H.LIMIT + 4))   # newest first
        self.assertEqual(len(self.h.page()["items"]), H.PAGE)
        self.assertEqual(len(self.h.page(500)["items"]), H.LIMIT)
        self.play(self.h, {"kind": "url", "uri": "https://example.org/v/0"}, 200, 1000)
        self.assertEqual(self.h.load()[0]["uri"], "https://example.org/v/0")   # watched again: moves up
        with open(self.h.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(self.h.page()["items"], [])      # a broken file is not fatal
        self.assertTrue(self.play(self.h, self.file(), 600, 6000))

    def test_switched_off(self):
        off = H.History(os.path.join(self.dir, "data"), enabled=False)
        self.assertFalse(self.play(off, self.file(), 600, 6000))
        self.assertEqual(off.page(), {"enabled": False, "items": []})
        self.assertFalse(os.path.exists(off.path))


if __name__ == "__main__":
    unittest.main()
