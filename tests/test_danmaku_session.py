"""Exercise a whole danmaku viewing session without connecting to a third party."""
import asyncio
import gzip
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import danmaku as dm
from yqk.plugins.danmaku import DanmakuPlugin

URL = "https://www.bilibili.com/video/av1"
XML = "<i><d p='1,1,25,65535'>没问题</d></i>".encode()


class Parse(unittest.TestCase):
    def test_wire(self):
        for raw in (XML, gzip.compress(XML), zlib.compress(XML), b"\xef\xbb\xbf" + XML):
            self.assertEqual(dm._decode(raw), XML.decode())
        for raw in (b"", b"bad!", gzip.compress(XML)[:-9]):
            with self.assertRaises(dm.DanmakuError):
                dm._decode(raw)

    def test_size_and_declarations(self):
        with patch.object(dm, "MAX_XML", 256), patch.object(dm, "MAX_RESPONSE", 128):
            for raw in (gzip.compress(b"0" * 257), zlib.compress(b"x" * 500), b"x" * 129):
                with self.assertRaises(dm.DanmakuError):
                    dm._decode(raw)
        for xml in ("<!DOCTYPE i><i/>", "<!EN\x00TITY text 'test'><i/>", "<d/>" * 50001):
            with self.assertRaises(dm.DanmakuError):
                dm.parse(xml)

    def test_bad_values_do_not_take_down_track(self):
        invalid = ["inf,1,25,0", "NaN,1,25,255", "2,3,8,-8", "-1,4,25,0", "0,4,123456,5", "2,4,25,9876543210"]
        body = "".join("<d p='%s'>bad</d>" % a for a in invalid)
        body += "<d p='2,1,25,65535'>%s</d>" % ("长" * 513)
        self.assertEqual(dm.parse("<i>%s%s</i>" % (body, XML.decode())), [(1., 1, 25, 65535, "没问题")])

    def test_area_and_lanes(self):
        source = [(0, i, 25, 0xffffff, str(i)) for i in (1, 5, 4, 6)]
        ass, kept, lost = dm.to_ass(source, width=1280, height=720, size=50, area=.5)
        self.assertEqual((kept, lost), (4, 0))
        self.assertIn(r"\pos(640,60)", ass)
        self.assertIn(r"\pos(640,360)", ass)
        self.assertIn(r"\move(-28,120,1280,120)", ass)
        one_lane = dm.to_ass(source, height=120, size=50, area=.5)
        self.assertEqual(one_lane[1:], (1, 3))

    def test_cache_scope_and_failed_save(self):
        source = dm.SessionSource()
        with tempfile.TemporaryDirectory() as root, \
                patch.object(dm, "resolve", side_effect=[(1, "A"), (2, "B"), (2, "B")]) as resolve, \
                patch.object(dm, "_wire", return_value=XML) as xml:
            for size in [38, 48, 50, 38]:
                dm.build(URL, root, source=source, size=size)
            self.assertEqual((resolve.call_count, xml.call_count), (1, 1))
            dm.build(URL + "?p=2", root, source=source, size=50)
            self.assertEqual((resolve.call_count, xml.call_count), (2, 2))
            source.expires = 0
            with patch.object(os, "replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
                dm.build(URL + "?p=2", root, source=source, size=52)
            self.assertEqual((resolve.call_count, xml.call_count), (3, 3))
            self.assertFalse(list(Path(root).glob("*.tmp")))

    def test_large_data_does_not_hold_entire_tree(self):
        source = dm.SessionSource()
        raw = gzip.compress(b"<i>" + XML * 5001 + b"</i>")
        with patch.object(dm, "_wire", return_value=raw) as xml:
            self.assertEqual(len(source.items(1, "")), 5001)
            self.assertIsNone(source.parsed)
            self.assertEqual(len(source.items(1, "")), 5001)
            self.assertEqual(xml.call_count, 1)


class Pending(unittest.IsolatedAsyncioTestCase):
    async def test_rapid_edits_and_unload(self):
        calls, posted = [], []
        started, release = threading.Event(), threading.Event()
        def render(path, *args, **opts):
            calls.append(opts["size"])
            if len(calls) == 1:
                started.set()
                release.wait(4)
            return ("rendered.ass", "", opts["size"], 0)

        async def wait(condition):
            async def loop():
                while not condition():
                    await asyncio.sleep(.01)
            await asyncio.wait_for(loop(), 2)

        p = DanmakuPlugin()
        p.token = 0
        p.cache, p.url = "", None
        p.options = {"size": 38}
        p.cfg = SimpleNamespace(str=lambda key: "")
        p.ctx = SimpleNamespace(bridge=SimpleNamespace(entry=5), post=lambda fn, *args: posted.append(args))
        with patch.object(dm, "build", side_effect=render):
            try:
                p._start(URL)
                await wait(started.is_set)
                for i in range(40, 70):
                    p.options["size"] = i
                    p._start(URL)
                await asyncio.sleep(.05)
                self.assertEqual(calls, [38])
                release.set()
                await wait(lambda: len(posted) == 2)
                self.assertEqual(calls, [38, 69])
                self.assertEqual(posted[-1][0], p.token)
                await p._done(*posted[0])  # a late completion cannot access mpv
                await p.on_event("mpv.event", {"event": "end-file", "playlist_entry_id": 4})
                self.assertIsNotNone(p.source)
                await p.on_event("mpv.event", {"event": "end-file", "playlist_entry_id": 5})
                self.assertIsNone(p.source)
                await p._done(*posted[1])
            finally:
                release.set()


if __name__ == "__main__":
    unittest.main(verbosity=2)
