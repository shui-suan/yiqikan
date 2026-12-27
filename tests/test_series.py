"""Only loopback traffic. No credentials, external player, browser or user files."""
import asyncio
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import series
from yqk.common import BridgeError


WEB = "https://www.bilibili.com"
BASE = WEB + "/video/BV1qW4y1a7fU/"
SPACE = "https://space.bilibili.com/123/"
API = "/x/web-interface/view?bvid=BV1qW4y1a7fU"


def pages(count=2):
    return dict(title="课程", pages=[dict(page=i + 1, part=f"课程 {i + 1}", duration=i + 20)
                                   for i in range(count)])


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.server.calls.append((self.command, self.path, dict(self.headers)))
        self.send_response(302)
        self.send_header("Location", self.server.redirect)
        self.end_headers()

    def do_GET(self):
        self.server.calls.append((self.command, self.path, dict(self.headers)))
        self.server.started.set()
        self.server.proceed.wait(3)
        data = self.server.reply(self.path)
        raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            pass  # timeout or deliberate client abort


class ResolverTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        cls.thread = threading.Thread(target=cls.site.serve_forever, args=(.02,), daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        cls.site.server_close()
        cls.thread.join(2)

    def setUp(self):
        self.site.reply = lambda _: dict(code=0, data=pages())
        self.site.redirect = BASE + "?p=3&token=private"
        self.site.calls = []
        self.site.started = threading.Event()
        self.site.proceed = threading.Event()
        self.site.proceed.set()
        self.hosts = []
        self.r = series.SeriesResolver(None)
        self.addCleanup(self.r.close)
        self.addCleanup(self.site.proceed.set)

        def connect(host, timeout):
            self.hosts.append(host)
            return HTTPConnection(*self.site.server_address, timeout=timeout)

        guard = patch.object(series, "HTTPSConnection", connect)
        guard.start()
        self.addCleanup(guard.stop)

    async def reject(self, code, url=BASE):
        with self.assertRaises(BridgeError) as error:
            await self.r.resolve(url)
        self.assertEqual(error.exception.code, code)
        self.assertNotIn("private", str(error.exception))

    async def test_short_link_and_sanitized_requests(self):
        with patch.dict(os.environ, HTTPS_PROXY="http://private:private@localhost:1"):
            result = await self.r.resolve("http://b23.tv/aB12?key=private#private")
        self.assertEqual(self.hosts, ["b23.tv", "api.bilibili.com"])
        self.assertEqual([(m, uri) for m, uri, _ in self.site.calls], [("HEAD", "/aB12"), ("GET", API)])
        self.assertNotIn("private", repr(self.site.calls))
        for _, _, headers in self.site.calls:
            self.assertEqual(set(headers), {"Host", "Accept-Encoding", "User-Agent", "Referer"})
        self.assertEqual(result, [dict(title="课程 1", duration=20, url=BASE),
                                  dict(title="课程 2", duration=21, url=BASE + "?p=2")])

    async def test_input_allowlist_before_io(self):
        for bad in ("file:///c:/video/av1", WEB + "/live/3", WEB + "/video/av1/../../",
                    "https://www.bilibili.com:7000/video/av1", "https://private@b23.tv/path",
                    "https://evil.bilibili.com/video/av1", "https://b23.tv.evil.test/short", WEB + "/video/av١",
                    "https://www.bilibili.com.evil.test/video/av1", "https://b23.tv//localhost",
                    SPACE + "lists/12?type=private", SPACE + "channel/seriesdetail?sid=13&sid=31",
                    WEB + "/video/av1?x=\r\nprivate", "https://b23.tv/aa%2fbb",
                    WEB + "/video/av1?" + "x" * 2000, None, {}, [], True):
            with self.subTest(bad=bad):
                await self.reject("SERIES_URL", bad)
        self.assertFalse(self.site.calls)
        self.assertFalse(self.hosts)

    async def test_redirect_never_contacts_unapproved_host_or_chains(self):
        for target, code in [("https://127.0.0.1/video/av1", "SERIES_URL"),
                             ("https://b23.tv/more", "SERIES_UNAVAILABLE")]:
            self.site.redirect = target
            await self.reject(code, "https://b23.tv/aB12")
        self.assertEqual(self.hosts, ["b23.tv", "b23.tv"])

    async def test_mirror_pages_share_an_immutable_cache(self):
        for url in [BASE, BASE + "?p=4", BASE + "index_2.html", WEB + "/list/ml123?bvid=BV1qW4y1a7fU",
                    "https://m.bilibili.com/video/bv1qW4y1a7fU/?p=2",
                    "https://player.bilibili.com/player.html?bvid=BV1qW4y1a7fU&cid=123"]:
            rows = await self.r.resolve(url)
            self.assertEqual(rows[0]["url"], BASE)
            rows[0]["url"] = "private"
        self.assertEqual(len(self.site.calls), 1)
        with patch.object(series, "CACHE_SECONDS", 0):
            await self.r.resolve(BASE)
        self.assertEqual(len(self.site.calls), 2)

    async def test_ugc_and_part_priority(self):
        data = pages(1)
        items = [dict(aid=3, title="标题", page=dict(page=i, duration=30 + i), url="file:///private")
                 for i in (1, 2)]
        data["ugc_season"] = dict(ep_count=2, sections=[dict(episodes=items)])
        self.site.reply = lambda _: dict(code=0, data=data)
        rows = await self.r.resolve(BASE)
        self.assertEqual(rows, [dict(url=WEB + "/video/av3/", title="标题", duration=31),
                                dict(url=WEB + "/video/av3/?p=2", title="标题", duration=32)])
        data.update(pages())
        self.assertEqual((await self.r.resolve(WEB + "/video/AV3"))[1]["title"], "课程 2")
        self.assertEqual(self.site.calls[-1][1], "/x/web-interface/view?aid=3")

    async def test_av_canonical_bv_deduplication(self):
        data = dict(pages(), aid=941747210, bvid="BV1qW4y1a7fU")
        self.site.reply = lambda _: dict(code=0, data=data)
        self.assertEqual(await self.r.resolve(BASE), await self.r.resolve(WEB + "/video/av941747210"))
        await self.reject("SERIES_UNAVAILABLE", WEB + "/video/av941747211")
        await self.reject("SERIES_UNAVAILABLE", WEB + "/video/BV1qW4y1a7fV")
        data["bvid"] = "BV1qW4y1a7fU?private"
        with patch.object(series, "CACHE_SECONDS", 0):
            await self.reject("SERIES_UNAVAILABLE")

    async def test_bangumi_and_untrusted_page_fields(self):
        episodes = [dict(id=45, duration=1450111, url="file:///private", share_copy="第 1 话"),
                    dict(ep_id=46, share_copy="https://private?a=secret")]
        self.site.reply = lambda _: dict(code=0, result=dict(episodes=episodes))
        for path in ("ss33", "ep45"):
            result = await self.r.resolve(WEB + "/bangumi/play/" + path)
            self.assertEqual(result[0], dict(url=WEB + "/bangumi/play/ep45", title="第 1 话", duration=1450.111))
            self.assertEqual(result[1]["title"], "EP46")
            self.assertIsNone(result[1]["duration"])
            self.assertNotIn("private", repr(result))

    async def test_collect_all_pages_with_bound(self):
        def reply(uri):
            page = 1 if "num=1" in uri else 2
            indices = range(1, 31) if page == 1 else (31,)
            return dict(code=0, data=dict(page=dict(page_num=page, total=31),
                                          archives=[dict(aid=i, title=f"第{i}集") for i in indices]))
        self.site.reply = reply
        rows = await self.r.resolve(SPACE + "lists/13?type=season")
        self.assertEqual(len(rows), 31)
        self.assertEqual(rows, await self.r.resolve(SPACE + "channel/collectiondetail?sid=13"))
        self.assertEqual(rows[-1]["url"], WEB + "/video/av31/")
        self.assertEqual(rows, await self.r.resolve(WEB + "/list/123?type=season&sid=13"))
        self.assertEqual(len(self.site.calls), 2)
        self.site.reply = lambda _: dict(code=0, data=dict(page=dict(num=1, total=1),
                                                           archives=[dict(aid=77)]))
        await self.r.resolve(WEB + "/list/123?sid=16")
        await self.r.resolve(SPACE + "channel/seriesdetail?sid=16")
        await self.r.resolve(SPACE + "lists/16?type=series")
        await self.r.resolve(WEB + "/medialist/play/123?business=space_series&business_id=16&desc=1")
        self.assertEqual(len(self.site.calls), 3)
        self.assertEqual(self.site.calls[-1][1], "/x/series/archives?mid=123&series_id=16&pn=1&ps=30")

    async def test_invalid_collection_never_appears_complete(self):
        self.site.reply = lambda _: dict(code=0, data=dict(page=dict(num=1, total=201), archives=[dict(aid=1)]))
        await self.reject("SERIES_LIMIT", WEB + "/list/123?sid=16")
        self.site.reply = lambda _: dict(code=0, data=dict(page=dict(num=1, total=2), archives=[dict(aid=1)]))
        await self.reject("SERIES_UNAVAILABLE", WEB + "/list/123?sid=16")
        self.site.reply = lambda _: dict(code=0, data=dict(page=dict(num=1, total=2),
                                                           archives=[dict(aid=1), dict(aid=1)]))
        await self.reject("SERIES_UNAVAILABLE", WEB + "/list/123?sid=16")
        self.site.reply = lambda _: dict(code=0, data=dict(pages(1), ugc_season=dict(
            sections=[dict(episodes=[dict(aid=1)])], ep_count=201)))
        await self.reject("SERIES_LIMIT")

    async def test_malformed_or_oversized_never_partial(self):
        for reply in (b"not json", dict(code=-352, message="private"), dict(code=0, data=pages(0)),
                      dict(code=0, data=dict(pages=[dict(page=2)])),
                      dict(code=0, data=dict(videos=5, pages=pages(3)["pages"])),
                      dict(code=0, data=dict(pages=[dict(page=1)], ugc_season=dict(
                          sections=[dict(episodes=[dict(bvid="BV1qW4y1a7fU?private")])])))):
            self.site.reply = lambda _: reply
            await self.reject("SERIES_UNAVAILABLE")
        self.site.reply = lambda _: dict(code=0, data=pages(201))
        await self.reject("SERIES_LIMIT")
        self.site.reply = lambda _: dict(code=0, data=pages(200))
        with patch.object(series, "MAX_BYTES", 2048):
            await self.reject("SERIES_LIMIT")
        self.assertEqual(len(await self.r.resolve(BASE)), 200)

    async def test_no_duplicate_work_and_concurrency_cap(self):
        self.site.proceed.clear()
        tasks = [asyncio.create_task(self.r.resolve(url)) for url in
                 (BASE, BASE + "?p=3", WEB + "/video/av44")]
        self.assertTrue(await asyncio.to_thread(self.site.started.wait, 2))
        await self.reject("SERIES_BUSY", WEB + "/video/av55")
        tasks[0].cancel()
        with self.assertRaises(asyncio.CancelledError):
            await tasks[0]
        self.site.proceed.set()
        self.assertEqual((await tasks[1])[0]["url"], BASE)
        await tasks[2]
        self.assertEqual(len(self.site.calls), 2)

    async def test_timeout_and_close_cancel_pending(self):
        self.site.proceed.clear()
        with patch.object(series, "TIMEOUT", .1):
            await self.reject("SERIES_TIMEOUT")
        self.site.proceed.set()
        self.site.started.clear()
        try:
            self.site.proceed.clear()
            pending = asyncio.create_task(self.r.resolve(WEB + "/video/av3"))
            self.assertTrue(await asyncio.to_thread(self.site.started.wait, 2))
            self.r.close()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        finally:
            self.site.proceed.set()


if __name__ == "__main__":
    unittest.main()
