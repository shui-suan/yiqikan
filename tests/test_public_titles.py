"""Offline title lookup with real HTTP parsing over in-memory sockets."""
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import public_titles as titles
from yqk.common import MAX_TITLE
from yqk.media import normalize_url
from yqk.public_list import public_url


BV = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
AV = "https://www.bilibili.com/video/av941747210/"
YT = "https://www.youtube.com/watch?v=aB2_-CD333D"
SHORTS = "https://m.youtube.com/shorts/aB2_-CD333D"
EP = "https://www.bilibili.com/bangumi/play/ep279768"
SS = "https://www.bilibili.com/bangumi/play/ss28254"
CHANNEL = "https://www.twitch.tv/twitchdev"
VOD = "https://www.twitch.tv/videos/335921245"


def bili(**changes):
    data = dict(bvid="BV1qW4y1a7fU", aid=941747210, title="课程",
                pages=[dict(page=1, part="介绍"), dict(page=2, part="实操")])
    data.update(changes)
    return dict(code=0, data=data)


def youtube(title):
    return dict(provider_name="YouTube", type="video", title=title, html="<iframe>ignored</iframe>")


def twitch(url=VOD, title="Intro &amp; demos", kind="video.other", extra=""):
    return (f'<html><head><meta content="Twitch" property="og:site_name">'
            f'<meta property="og:type" content="{kind}"><meta property="og:url" content="{url}">'
            f'<meta content="{title}" property="og:title"/>{extra}</head><body></body></html>').encode()


class PublicTitles(unittest.TestCase):
    def setUp(self):
        self.requests = []

        class Received(BytesIO):
            def close(stream):
                if not stream.closed:
                    self.received = stream.tell()
                super().close()

        def connect(host, timeout):
            conn = HTTPConnection(host, timeout=timeout)
            self.sock = conn.sock = Mock()
            conn.sock.sendall.side_effect = self.requests.append
            conn.sock.makefile.return_value = Received(self.response)
            return conn

        self.connect = self.enterContext(patch.object(titles, "HTTPSConnection", side_effect=connect))

    def reply(self, doc, *, status=200, mime="application/json; charset=utf-8", extra=""):
        raw = doc if isinstance(doc, bytes) else json.dumps(doc, ensure_ascii=False).encode()
        self.response = (f"HTTP/1.1 {status} Test\r\nContent-Type: {mime}\r\n{extra}\r\n".encode() + raw)

    def test_keys_are_normalized_and_keep_parts(self):
        for url in (BV, BV + "?p=1", BV + "?p=2", "HTTP://M.BILIBILI.COM/video/bv1qW4y1a7fU?p=2",
                    AV, "http://bilibili.com/video/AV941747210?p=2", YT, SHORTS):
            self.assertEqual(titles.public_key(url), normalize_url(url))
        self.assertEqual(titles.public_key(SHORTS), YT)
        self.assertNotEqual(titles.public_key(BV), titles.public_key(BV + "?p=2"))
        self.connect.assert_not_called()

    def test_original_url_allowlist_applies_to_both_entry_points(self):
        for url in (None, True, {}, [], "", "file:///video/av1", r"C:\private\movie.mp4",
                    "https://127.0.0.1/watch?v=aB2_-CD333D", "https://example.org/dash.m3u8",
                    "https://live.bilibili.com/123", "https://b23.tv/abcdef", "https://youtu.be/aB2_-CD333D",
                    "https://www.youtube.com/live/aB2_-CD333D", "https://www.youtube.com/embed/aB2_-CD333D",
                    "https://www.youtube.com/@name/live", "https://youtube.com/playlist?list=abcdef",
                    BV.replace("www.", "other."), BV.replace(".com", ".com.example"),
                    BV.replace(".com", ".com:443"), BV.replace("www.", "x:y@www."),
                    BV + "a.m3u8", BV + "index_2.html", BV + "../av1", BV + "?p=0", BV + "?p=01",
                    BV + "?p=2&p=3", BV + "?p=2&token=private", BV + "?spm=123", BV + "?p=３",
                    YT + "&v=aB2_-CD333D", YT + "&si=private", YT + "#private", YT + "\r\n",
                    YT + "%00", SHORTS + "?t=20", " " + BV, AV + "#", AV + "?" + "0" * 2000):
            with self.subTest(url=url):
                self.assertEqual(titles.public_key(url), "")
                self.assertEqual(titles.fetch_title(url), "")
        self.connect.assert_not_called()

    def test_bili_sends_only_the_id_and_uses_the_requested_part(self):
        self.reply(bili())
        self.assertEqual(titles.fetch_title(BV + "?p=2"), "P2 · 实操 · 课程")
        self.connect.assert_called_once_with("api.bilibili.com", timeout=titles.TIMEOUT)
        lines = self.requests[0].decode().strip().splitlines()
        self.assertEqual(lines[0], "GET /x/web-interface/view?bvid=BV1qW4y1a7fU HTTP/1.1")
        self.assertCountEqual(lines[1:], ["Host: api.bilibili.com", "Accept-Encoding: identity",
                                          "User-Agent: " + titles.UA, "Referer: https://www.bilibili.com/"])
        self.sock.close.assert_called_once()
        self.assertEqual(titles.fetch_title(AV), "课程")
        self.assertTrue(self.requests[1].startswith(b"GET /x/web-interface/view?aid=941747210 HTTP/1.1\r\n"))
        self.assertEqual(titles.fetch_title(BV), "课程")

    def test_shorts_uses_first_party_oembed_and_only_the_title(self):
        self.reply(youtube("  Name 🎬  "))
        self.assertEqual(titles.fetch_title(SHORTS), "Name 🎬")
        self.connect.assert_called_once_with("www.youtube.com", timeout=titles.TIMEOUT)
        lines = self.requests[0].decode().strip().splitlines()
        self.assertEqual(lines[0], "GET /oembed?url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3DaB2_-CD333D"
                                   "&format=json HTTP/1.1")
        self.assertCountEqual(lines[1:], ["Host: www.youtube.com", "Accept-Encoding: identity",
                                          "User-Agent: " + titles.UA])

    def test_bangumi_picks_exact_episode_or_season(self):
        data = dict(season_id=28254, title="剧名", episodes=[dict(id=2, title="第一集")],
                    section=[dict(episodes=[dict(ep_id=279768, title="2", long_title="小节")])])
        self.reply(dict(code=0, result=data))
        self.assertEqual(titles.fetch_title(EP.replace("www.", "m.") + "/"), "第2集 · 小节 · 剧名")
        self.assertEqual(titles.fetch_title(SS), "剧名")
        self.assertTrue(self.requests[0].startswith(b"GET /pgc/view/web/season?ep_id=279768 HTTP/1.1\r\n"))
        self.assertTrue(self.requests[1].startswith(b"GET /pgc/view/web/season?season_id=28254 HTTP/1.1\r\n"))
        for bad in (dict(data, section=[]), dict(data, title="https://private"),
                    dict(data, episodes=None, section=[{"episodes": [dict(id=279768, title="<a>")]}])):
            self.reply(dict(code=0, result=bad))
            self.assertEqual(titles.fetch_title(EP), "")
        self.reply(dict(code=0, result=dict(data, season_id=5)))
        self.assertEqual(titles.fetch_title(SS), "")

    def test_no_signed_bangumi_or_twitch_urls_and_no_new_public_exports(self):
        for url in (EP + "?token=secret", SS + "#private", EP + "a", SS + "?",
                    CHANNEL + "?referrer=foo", CHANNEL + "/videos", VOD + "?t=1h", VOD + "#secret",
                    VOD + "/..", VOD.replace("www.", "a:b@"), CHANNEL.replace(".tv/", ".tv:443/"),
                    "https://www.twitch.tv/settings", "https://www.twitch.tv/videos/0",
                    "https://www.twitch.tv/login", "https://www.twitch.tv/videos/9%00",
                    "https://twitch.tv.evil/name", "https://clips.twitch.tv/name",
                    "https://twitch.tv/" + "a" * 26, "https://twitch.tv/sométhing", CHANNEL + "\n"):
            self.assertEqual(titles.public_key(url), "", url)
            self.assertEqual(titles.fetch_title(url), "", url)
        self.connect.assert_not_called()
        for url in (CHANNEL, VOD):
            self.assertIsNone(public_url(url))

    def test_twitch_bounded_head_no_extra_requests(self):
        self.reply(twitch(extra='<script src="https://example.invalid/"></script>') +
                   b"x" * titles.MAX_BYTES, mime="text/html")
        self.assertEqual(titles.fetch_title("http://m.twitch.tv/videos/335921245/"), "Intro & demos")
        self.connect.assert_called_once_with("www.twitch.tv", timeout=titles.TIMEOUT)
        lines = self.requests[0].decode().strip().splitlines()
        self.assertEqual(lines[0], "GET /videos/335921245 HTTP/1.1")
        self.assertCountEqual(lines[1:], ["Host: www.twitch.tv", "Accept-Encoding: identity",
                                          "User-Agent: " + titles.UA])
        self.assertLessEqual(self.received, titles.MAX_HEAD + 1024)
        self.reply(twitch(CHANNEL, "TwitchDev - Twitch", "profile"), mime="text/html; charset=UTF-8")
        self.assertEqual(titles.fetch_title("https://twitch.tv/TwitchDev/"), "TwitchDev - Twitch")
        self.assertTrue(self.requests[1].startswith(b"GET /twitchdev HTTP/1.1\r\n"))

    def test_twitch_wrong_page_head_or_markup_falls_back(self):
        for body in (twitch("https://www.twitch.tv/videos/1"), twitch(kind="profile"),
                     twitch(title="Twitch"), twitch(title="&lt;script&gt;"), twitch(title="https://example.com"),
                     twitch(extra='<meta property="og:title" content="Second title">'),
                     twitch(extra="x" * titles.MAX_HEAD), twitch().split(b"</head>")[0],
                     twitch().replace(b"<head>", b"<body>"), twitch().replace(b"og:site_name", b"foo")):
            self.reply(body, mime="text/html")
            self.assertEqual(titles.fetch_title(VOD), "")
        self.reply(twitch(), mime="text/html", status=301, extra="Location: https://example.invalid/\r\n")
        self.assertEqual(titles.fetch_title(VOD), "")
        self.assertTrue(all(b"example.invalid" not in request for request in self.requests))

    def test_response_size_limit_with_and_without_content_length(self):
        raw = json.dumps(youtube("Title")).encode()
        payload = raw.ljust(titles.MAX_BYTES)
        for extra in ("", f"Content-Length: {len(payload)}\r\n"):
            self.reply(payload, extra=extra)
            self.assertEqual(titles.fetch_title(YT), "Title")
        self.reply(payload + b" ")
        self.assertEqual(titles.fetch_title(YT), "")

    def test_missing_or_mismatched_metadata_is_ignored(self):
        for key, doc in [(AV, bili(aid=1)), (BV, bili(bvid="BV17Ky6zqETA")), (BV, dict(bili(), code=False)),
                         (BV, dict(bili(), code=-1)), (BV, []), (BV + "?p=3", bili()),
                         (BV + "?p=2", bili(pages=[{}, dict(page=3, part="错集")])),
                         (BV + "?p=2", bili(pages=[{}, dict(page=2, part="https://private")])),
                         (YT, dict(youtube("A"), type="error")), (YT, dict(youtube("A"), provider_name="other"))]:
            with self.subTest(key=key, doc=doc):
                self.reply(doc)
                self.assertEqual(titles.fetch_title(key), "")

    def test_title_policy_is_applied_before_truncation(self):
        for title in ("<a>", "  ", "x\nhidden", "x\u202ey", "token=private", ["ignored"],
                      "x" * MAX_TITLE + " https://private", "x" * MAX_TITLE + r" C:\private"):
            for url, doc in [(BV, bili(title=title)), (YT, youtube(title))]:
                self.reply(doc)
                self.assertEqual(titles.fetch_title(url), "")
        self.reply(youtube("长" * 500))
        self.assertEqual(titles.fetch_title(YT), "长" * MAX_TITLE)

    def test_status_encoding_size_and_malformed_json_fail_closed(self):
        for opts in (dict(status=302, extra="Location: https://example.org/\r\n"), dict(status=401),
                     dict(mime="text/html"), dict(extra="Content-Encoding: gzip\r\n"),
                     dict(extra="Content-Length: 9999999\r\n"), dict(extra="Content-Length: 1000\r\n")):
            self.reply(bili(), **opts)
            self.assertEqual(titles.fetch_title(BV), "")
            self.sock.close.assert_called_once()
        self.assertEqual(len(self.requests), 6)
        for raw in (b"{", b"\xff", b"[" * 2000):
            self.reply(raw)
            self.assertEqual(titles.fetch_title(BV), "")

    def test_timeout_and_late_body_are_silent(self):
        self.reply(bili())
        with patch.object(titles, "now", side_effect=[0, 0.5, 1, titles.TIMEOUT + 1]):
            self.assertEqual(titles.fetch_title(BV), "")
        self.sock.close.assert_called_once()
        self.connect.side_effect = TimeoutError("private")
        self.assertEqual(titles.fetch_title(YT), "")
        self.assertEqual(self.connect.call_count, 2)


if __name__ == "__main__":
    unittest.main()
