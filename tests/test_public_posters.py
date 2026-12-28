"""Offline tests for direct, anonymous, user-selected public video covers."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import public_posters as posters, public_titles as titles
from yqk.common import RateLimit


YT = "https://www.youtube.com/watch?v=aB2_-CD333D"
BV = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
EP = "https://www.bilibili.com/bangumi/play/ep123"
SS = "https://www.bilibili.com/bangumi/play/ss789"
COVER = "http://i1.hdslb.com/bfs/archive/" + "0a" * 20 + ".jpg"
PART = "https://i0.hdslb.com/bfs/storyff/n240624saepgjv1k8px5xihl1ctgl3wg_firsti.jpg"


def field(tag, body):
    return bytes([255, tag]) + (len(body) + 2).to_bytes(2, "big") + body


# One grey component. Each 8x8 block codes a zero DC delta and AC end marker.
TABLE = b"\x01" + bytes(16)
FRAME = field(0xc0, b"\x08\x00\xb4\x01\x40\x01\x01\x11\x00")
JPEG = (b"\xff\xd8" + field(0xdb, b"\0" + bytes([1]) * 64) + FRAME
        + field(0xc4, b"\0" + TABLE + b"\x10" + TABLE)
        + field(0xda, b"\x01\x01\x00\x00\x3f\x00") + bytes(230) + b"\xff\xd9")


def bili(pic=COVER):
    return dict(code=0, data=dict(title="公开课", bvid="BV1qW4y1a7fU", pic=pic,
                                  pages=[{}, dict(page=2, part="第二段", first_frame=PART)]))


class PublicPosters(unittest.TestCase):
    def setUp(self):
        self.sent = []
        def connect(host, timeout):
            conn = HTTPConnection(host, timeout=timeout)
            conn.sock = Mock()
            conn.sock.sendall.side_effect = self.sent.append
            conn.sock.makefile.return_value = BytesIO(self.raw)
            return conn

        self.enterContext(patch.multiple(posters, _CACHE=OrderedDict(), _GATE=RateLimit(2, 6), _PENDING={}))
        self.enterContext(patch.object(titles, "_COVERS", OrderedDict()))
        self.read = self.enterContext(patch.object(titles, "_read", return_value=bili()))
        self.connect = self.enterContext(patch.object(posters, "HTTPSConnection", side_effect=connect))
        self.reply()

    def reply(self, data=JPEG, status=200, mime="image/jpeg", extra=""):
        self.raw = (f"HTTP/1.1 {status} Test\r\nContent-Type: {mime}\r\n{extra}\r\n".encode() + data)

    def test_title_hints_reuse_only_validated_image_id(self):
        self.assertEqual(titles.fetch_title(BV), "公开课")
        self.assertIn("第二段", titles.fetch_title(BV + "?p=2"))
        self.connect.assert_not_called()  # do not download every poster on playlist add
        self.assertEqual(posters.fetch(BV), ("image/jpeg", JPEG))
        self.assertEqual(posters.fetch(BV + "?p=2"), ("image/jpeg", JPEG))
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual([call.args[0] for call in self.connect.call_args_list], ["i1.hdslb.com", "i0.hdslb.com"])
        for payload, picture in zip(self.sent, (COVER, PART)):
            self.assertEqual(payload.splitlines()[0], b"GET /" + picture.split("/", 3)[3].encode()
                             + b"@320w_180h_1c.jpg HTTP/1.1")

    def test_bangumi_identity_checked_before_caching(self):
        self.read.return_value = dict(code=0, result=dict(
            title="片名", season_id=789, cover=COVER, episodes=[dict(title="1", id=123, cover=PART)]))
        self.assertIsNone(posters.fetch(EP + "4"))
        self.assertIsNone(posters.fetch(SS + "0"))
        self.connect.assert_not_called()
        self.assertTrue(posters.fetch(EP))
        self.assertTrue(posters.fetch(SS))
        self.assertIn(b"storyff/", self.sent[0])
        self.assertIn(b"archive/", self.sent[1])

    def test_youtube_direct_request_strips_image_metadata_and_reuses_cache(self):
        decorated = JPEG[:2] + field(0xe1, b"Exif location") + field(0xfe, b"comment") + JPEG[2:]
        self.reply(decorated, extra="Set-Cookie: test=ignored\r\n")
        short = "http://m.youtube.com/shorts/aB2_-CD333D"
        self.assertEqual(posters.public_key(short), YT)
        self.assertEqual(posters.fetch(short), ("image/jpeg", JPEG))
        self.assertEqual(posters.fetch(YT), ("image/jpeg", JPEG))
        self.connect.assert_called_once()
        self.read.assert_not_called()
        self.assertEqual(self.sent[0].decode().strip().splitlines()[0],
                         "GET /vi/aB2_-CD333D/mqdefault.jpg HTTP/1.1")
        self.assertCountEqual(self.sent[0].decode().strip().splitlines()[1:],
                              ["Host: i.ytimg.com", "Accept: image/jpeg", "Accept-Encoding: identity",
                               "User-Agent: " + posters.UA])

    def test_no_network_for_non_public_inputs(self):
        for uri in (None, [], 0, "file:///movie.mkv", "https://example.org/video",
                    "https://www.twitch.tv/twitchdev", "https://live.bilibili.com/123",
                    YT + "&token=private", YT + "#secret", YT + "\r\n", YT + "&v=01234567890",
                    BV + "?p=2&sign=private", BV + "?p=01", BV.replace("www.", "user@www."),
                    YT.replace(".com", ".com:443"), COVER, PART):
            self.assertEqual(posters.public_key(uri), "")
            self.assertIsNone(posters.fetch(uri))
        self.connect.assert_not_called()
        self.read.assert_not_called()

    def test_metadata_cannot_redirect_or_inject(self):
        for pic in (COVER + "?x=private", COVER + "#frag", COVER + "\n", COVER + "%00",
                    COVER.replace("i1.", "attacker."), COVER.replace("i1.", "x@y.i1."),
                    COVER.replace(".com/", ".com:8080/"), COVER.replace("archive/", "archive/../"),
                    COVER.replace("http:", "file:"), COVER.replace("archive", "config"),
                    "https://127.0.0.1/cover.jpg", None, {"url": COVER}):
            self.read.return_value = bili(pic)
            self.assertIsNone(titles.cover_source(BV))
        self.read.return_value = bili()
        self.assertIsNone(posters.fetch(BV.replace("BV1q", "BV1x")))
        self.assertIsNone(posters.fetch(BV + "?p=3"))
        self.connect.assert_not_called()

    def test_bad_images_and_transport_fail_quietly(self):
        for body in (JPEG[:-2], b"<svg/>", JPEG + JPEG, b"\xff\xd8\xff\xd9",
                     JPEG.replace(FRAME, FRAME.replace(b"\x01\x40", b"\xff\xff")),
                     JPEG.replace(FRAME, b""), JPEG.replace(b"\xff\xda", b"\xff\xe1")):
            self.assertIsNone(posters._jpeg(body))
        for args in (dict(data=JPEG + bytes(posters.MAX_JPEG)), dict(status=302, extra="Location: https://example.org\r\n"),
                     dict(mime="text/html"), dict(extra="Content-Encoding: gzip\r\n"),
                     dict(extra="Content-Length: 42001\r\n"), dict(extra="Content-Length: 42000\r\n")):
            self.reply(**args)
            posters._CACHE.clear()
            self.assertIsNone(posters.fetch(YT))
        self.assertEqual(self.connect.call_count, 6)
        self.assertTrue(all(call.args[0] == "i.ytimg.com" for call in self.connect.call_args_list))

    def test_foreground_click_during_prefetch_shares_one_result(self):
        started, release = Event(), Event()

        def download(*_):
            started.set()
            return JPEG if release.wait(2) else None

        with patch.object(posters, "_download", side_effect=download) as work, ThreadPoolExecutor(2) as pool:
            first = pool.submit(posters.fetch, YT)
            self.assertTrue(started.wait(2))
            second = pool.submit(posters.fetch, YT)
            release.set()
            self.assertEqual(first.result(2), ("image/jpeg", JPEG))
            self.assertEqual(second.result(2), ("image/jpeg", JPEG))
            work.assert_called_once()

    def test_rate_limit_deadline_and_negative_cache(self):
        def download(*_):
            raise TimeoutError("must not propagate")

        with patch.object(posters, "_download", side_effect=download) as work:
            self.assertIsNone(posters.fetch(YT))
            self.assertIsNone(posters.fetch(YT))
            work.assert_called_once()
        with patch.object(posters, "now", side_effect=[10, 16, 17]):
            self.assertIsNone(posters.fetch(BV))
        self.connect.assert_not_called()
        self.assertFalse(posters._PENDING)
        with patch.object(posters, "LIMIT", 2), patch.object(posters, "now", return_value=25), \
                patch.object(posters, "_GATE", RateLimit(1, 3)):
            for i in range(4):
                self.assertEqual(bool(posters.fetch(YT[:-1] + str(i))), i < 3)
            self.assertEqual(len(posters._CACHE), 2)


if __name__ == "__main__":
    unittest.main()
