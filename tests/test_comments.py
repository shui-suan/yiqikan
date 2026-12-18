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


if __name__ == "__main__":
    unittest.main()
