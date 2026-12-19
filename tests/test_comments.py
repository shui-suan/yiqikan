"""Offline checks for the two public comment adapters and the desktop bridge."""
import asyncio
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import comments
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE, encode
from yqk.config import Config

BILI = "https://www.bilibili.com/video/BV1GJ411x7h7/?p=2&token=private"
AC = "https://www.acfun.cn/v/ac35457073_2?from=private"


class CommentsTests(unittest.TestCase):
    def test_strict_sources(self):
        self.assertEqual(comments.source(BILI), ("B 站", "BV1GJ411x7h7"))
        self.assertEqual(comments.source(AC), ("AcFun", "35457073"))
        self.assertEqual(comments.source("http://m.bilibili.com/video/av123"), ("B 站", "av123"))
        for path in (None, "local.mkv", "file:///media", "javascript:alert(0)",
                     "https://bilibili.com@private.invalid/video/av123/",
                     "https://bilibili.com.invalid/video/av123/", "https://[0",
                     "https://acfun.cn/v/ac3/path", "https://www.bilibili.com/video/av1;foo"):
            self.assertIsNone(comments.source(path))

    def test_bili(self):
        row = {"oid": 123, "member": {"uname": "观众"}, "content": {"message": "很棒\n好看"}}
        with patch.object(comments, "_read", side_effect=[
            {"code": 0, "data": {"aid": 123}},
            {"code": 0, "data": {"replies": [row, dict(row, oid=124)]}},
        ]) as read:
            result = comments.fetch(comments.source(BILI))
        self.assertNotIn("private", str(read.call_args_list))
        self.assertNotIn("private", result["url"])
        self.assertEqual(result["items"], [{"author": "观众", "text": "很棒 好看"}])

    def test_acfun_limits_and_deleted_rows(self):
        rows = {"c%d" % i: {"sourceId": 35457073, "content": "🎥" * 680,
                             "userName": str(i), "isDelete": i == 0} for i in range(17)}
        rows["c1"]["isUpDelete"] = True
        data = {"result": 0, "commentIds": list(range(17)), "commentsMap": rows}
        with patch.object(comments, "_read", return_value=data):
            result = comments.fetch(comments.source(AC))
        self.assertEqual(result["items"][0]["author"], "2")
        self.assertEqual(len(result["items"]), comments.LIMIT)
        self.assertLess(len(encode(result)), MAX_LINE)

    def test_anonymous_preview_and_nested_replies(self):
        row = {"oid": 12, "member": {"uname": "甲"}, "content": {"message": "<b>样例</b>"}}
        reply = dict(row, replies=[dict(row, oid=13), dict(row, state=1), row, row])
        data = {"code": 0, "data": {"replies": [reply] * 3, "page": {"num": 1, "count": 100}}}
        with patch.object(comments, "_read", return_value=data):
            feed = comments.Feed(1, ("B 站", "av12"))
            result = feed.read(0)
        self.assertNotIn("next", result)
        self.assertEqual(result["items"][0]["replies"], [{"author": "甲", "text": "<b>样例</b>"}])

    def test_reply_byte_budget(self):
        row = {"oid": 12, "member": {"uname": "🙂" * 100}, "content": {"message": "📽" * 900}}
        replies = [dict(row, replies=[row] * 6)] * 10
        data = {"code": 0, "data": {"replies": replies, "page": {"num": 1, "count": 50}}}
        with patch.object(comments, "_read", return_value=data):
            result = comments.Feed(1, ("B 站", "av12")).read(0)
            self.assertEqual(result["next"], 10)
            self.assertLess(len(encode(result)), MAX_LINE - 1024)

    def test_invalid_unicode_in_a_reply_cannot_break_the_bridge(self):
        row = {"oid": 12, "member": {"uname": "甲\ud83d"}, "content": {"message": "好\ud800看📽"}}
        data = {"code": 0, "data": {"replies": [dict(row, replies=[row])]}}
        with patch.object(comments, "_read", return_value=data):
            result = comments.Feed(1, ("B 站", "av12")).read(0)
        self.assertIn("好 看📽", encode(result).decode("utf-8"))
        self.assertEqual(result["items"][0]["replies"][0]["author"], "甲")

    def test_acfun_pages_are_requested_only_on_demand(self):
        def page(p):
            rows = {"c%d" % i: {"sourceId": 35457073, "content": "%d-%d" % (p, i),
                                 "userName": "人"} for i in range(17)}
            return {"result": 0, "curPage": p, "totalPage": 2,
                    "commentIds": list(range(17)), "commentsMap": rows}
        with patch.object(comments, "_read", side_effect=[page(1), TimeoutError(), page(2)]) as read:
            feed = comments.Feed(2, comments.source(AC))
            first = feed.read(0)
            self.assertEqual(len(first["items"]), 12)
            second = feed.read(first["next"])
            self.assertEqual(len(second["items"]), 5)
            self.assertEqual(read.call_count, 1)
            self.assertTrue(feed.read(second["next"])["unavailable"])
            third = feed.read(second["next"])
            self.assertEqual(third["items"][0]["text"], "2-0")
            self.assertIn("page=2&", read.call_args.args[0])
            self.assertNotIn("private", str(read.call_args_list))
            self.assertNotIn("next", feed.read(third["next"]))
            self.assertEqual(len(feed.items), 34)
            for invalid in (-1, "3", True, 35):
                with self.assertRaises(BridgeError):
                    feed.read(invalid)

    def test_empty_and_failure(self):
        with patch.object(comments, "_read", return_value={"result": 0, "commentIds": []}):
            result = comments.fetch(comments.source(AC))
        self.assertFalse(result.get("unavailable"))
        self.assertEqual(result["items"], [])
        with patch.object(comments, "_read", side_effect=TimeoutError):
            result = comments.fetch(comments.source(BILI))
        self.assertTrue(result["unavailable"])
        self.assertNotIn("private", result["url"])


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = Bridge("test", Config(), data_dir=tmp.name)
        self.b.entry = 6
        self.b.frame_ready = True
        self.b.m["path"] = BILI

    async def test_user_action_only(self):
        b = self.b
        with patch.object(comments, "fetch", return_value={"items": []}) as fetch:
            self.assertEqual(b.playback_state()["comments"], {"platform": "B 站", "entry": 6})
            for entry, origin in [(5, "entry:desktop"), (6, "entry:browser")]:
                with self.assertRaises(BridgeError):
                    await b.command("comments.list", {"entry": entry}, origin)
            b.frame_ready = False
            with self.assertRaises(BridgeError):
                await b.command("comments.list", {"entry": 6}, "entry:desktop")
            fetch.assert_not_called()
            b.frame_ready = True
            result = await b.command("comments.list", {"entry": 6, "url": AC}, "entry:desktop")
            self.assertTrue(asyncio.isfuture(result))
            self.assertEqual(await result, {"items": []})
            fetch.assert_called_once_with(comments.source(BILI))

    async def test_stale_reply_cannot_reach_next_video(self):
        b = self.b
        ready = threading.Event()

        def wait_for_change(src):
            ready.wait(1)
            return {"items": [{"author": "old"}]}

        with patch.object(comments, "fetch", side_effect=wait_for_change):
            response = await b.command("comments.list", {"entry": 6}, "entry:desktop")
            await asyncio.sleep(0)
            with self.assertRaises(BridgeError):
                await b.command("comments.list", {"entry": 6}, "entry:desktop")
            b.entry = 7
            ready.set()
            self.assertIsInstance(await response, BridgeError)
            self.assertIsNone(b._comment_task)
            self.assertIsNone(b._comment_feed)

    async def test_refresh_failure_preserves_feed_and_expiry(self):
        b = self.b

        async def request(**kw):
            res = await b.command("comments.list", dict(entry=6, **kw), "entry:desktop")
            return await res

        first = {"items": [{"text": "可见"}]}
        second = {"items": [{"text": "已更新"}]}
        with patch.object(comments, "fetch", side_effect=[first, {"unavailable": True}, second]) as read:
            self.assertEqual(await request(), first)
            self.assertEqual(await request(), first)
            self.assertEqual(read.call_count, 1)
            self.assertTrue((await request(refresh=True))["unavailable"])
            self.assertEqual(await request(), first)
            b._comment_feed.expires = 0
            self.assertEqual(await request(), second)
            self.assertEqual(read.call_count, 3)
            for args in [dict(after=True), dict(refresh="yes"), dict(refresh=True, after=1)]:
                with self.assertRaises(BridgeError):
                    await request(**args)


if __name__ == "__main__":
    unittest.main()
