"""Desktop-only, path-private folder ingest and explicit paste normalization."""
import asyncio
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.local_video import scan_folder
from yqk.share_text import extract


class ShareTests(unittest.TestCase):
    def test_public_routes_preserve_video_part_playlist_and_live(self):
        refs = {
            "【雨天】-哔哩哔哩 https://b23.tv/FAke7?share=private，快来看！": "b23.tv/FAke7",
            "群分享：b23.tv/abc_2": "b23.tv/abc_2",
            "安利 BV1qW4y1a7fU?p=4。": "www.bilibili.com/video/BV1qW4y1a7fU/?p=4",
            "【推荐】https://m.bilibili.com/video/BV1qW4y1a7fU?x=private&amp;p=9": "www.bilibili.com/video/BV1qW4y1a7fU/?p=9",
            "番剧 https://www.bilibili.com/bangumi/play/ss12345/": "www.bilibili.com/bangumi/play/ss12345",
            "直播 https://live.bilibili.com/123?spm=private。": "live.bilibili.com/123",
            "朋友推荐的视频\nhttps://youtu.be/ABCDefgH_34?si=private\n看看": "www.youtube.com/watch?v=ABCDefgH_34",
            "试试 <https://www.youtube.com/watch?v=ABCDefgH_34&list=PL0123456789012345&share=private>":
                "www.youtube.com/watch?v=ABCDefgH_34&list=PL0123456789012345",
            "点击 https://youtube.com/playlist?list=PL0123456789012345!": "www.youtube.com/playlist?list=PL0123456789012345",
            "直播 https://youtube.com/@sample/live": "www.youtube.com/@sample/live",
            "快来 https://twitch.tv/Channel?token=private": "www.twitch.tv/channel",
            "回放 twitch.tv/videos/123456。": "www.twitch.tv/videos/123456",
        }
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
                patch("yqk.bridge.expand_short_url", side_effect=AssertionError("resolved")):
            for text, url in refs.items():
                with self.subTest(text=text):
                    self.assertEqual(extract(text), {"url": "https://" + url, "host": url.split("/")[0],
                                                     "short": url.startswith("b23.tv/")})

    def test_rejects_ambiguous_private_malformed_and_nested(self):
        cases = (None, 0, "x" * 8193, "javascript:alert(1)", "file:///x/BV1qW4y1a7fU",
                 "https://evil.test/video/BV1qW4y1a7fU", r"C:\private\BV1qW4y1a7fU.mkv",
                 "https://b23.tv.evil.test/abc", "https://b23.tv@evil.test/abc",
                 "https://evil.test@b23.tv/abc", "https://b23.tv:8888/abc", "https://b23.tv/../../abc",
                 "https://example.test?next=https://b23.tv/abc", "https://127.0.0.1/x",
                 "https://youtube.com/watch?v=a&v=ABCDefgH_34", "https://twitch.tv/settings",
                 "https://b23.tv/a https://twitch.tv/other", "看看 BV1qW4y1a7fU BV1qW4y1a7f0",
                 "https://b23.tv/abc\u202e", "\x00 b23.tv/abc", "https://b23.tv/abc\\" + "x",
                 "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=2&p=3",
                 "https://b23.tv/a?private=" + "a" * 2000)
        for text in cases:
            with self.subTest(text=str(text)[:64]), self.assertRaises(BridgeError) as e:
                extract(text)
            self.assertIn(e.exception.code, ("INVALID_MEDIA", "MULTIPLE_LINKS"))
            self.assertNotIn("private", str(e.exception))


class FolderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "第 1 季・テスト"
        self.path.mkdir()
        self.b = Bridge("yiqikan-desktop-private", Config({}), data_dir=tmp.name)
        self.b.mpv.command = AsyncMock()
        self.b.emit_entry = Mock()

    async def request(self, kind="queue.import_folder", **args):
        r = await self.b.command(kind, args or {"path": str(self.path)}, "entry:desktop")
        if asyncio.isfuture(r):
            r = await r
        if isinstance(r, BridgeError):
            raise r
        return r

    async def test_order_privacy_atomic_idempotence_and_no_play(self):
        for f in ["EP10.MP4", "EP2.mkv", "EP1.mkv", "EP11.m4v", "not.mkv.txt", "list.m3u8", "audio.mp3"]:
            (self.path / f).write_bytes(b"1")
        (self.path / "empty.mp4").touch()
        (self.path / "other").mkdir()
        (self.path / "other" / "hidden.mkv").write_bytes(b"x")
        a, b = await asyncio.gather(self.request(), self.request())
        self.assertEqual(sorted([a["added"], b["added"]]), [0, 4])
        self.assertEqual(sorted([a["duplicates"], b["duplicates"]]), [0, 4])
        self.assertEqual(a["rev"], b["rev"])
        self.assertEqual(set(a), {"added", "duplicates", "total", "rev"})
        self.assertEqual([i["name"] for i in self.b.store.load()["items"]],
                         ["EP1.mkv", "EP2.mkv", "EP10.MP4", "EP11.m4v"])
        self.assertFalse(self.b.store.load()["current_id"])
        self.b.emit_entry.assert_called_once()
        self.assertNotIn(self.path.name, json.dumps(self.b.emit_entry.call_args.args, ensure_ascii=False))
        self.b.mpv.command.assert_not_awaited()

    async def test_desktop_only_and_no_foreign_parameters(self):
        for command, data in (("link.extract", {"text": "b23.tv/abc"}),
                              ("queue.import_folder", {"path": str(self.path)})):
            with self.assertRaises(BridgeError) as e:
                await self.b.command(command, data, "entry:browser-ext")
            self.assertEqual(e.exception.code, "FORBIDDEN")
            with self.assertRaises(BridgeError):
                await self.request(command, **data, room_session="bad")
        r = await self.request("link.extract", text="看这里！ https://b23.tv/example")
        self.assertTrue(r["short"])
        self.b.mpv.command.assert_not_awaited()

    async def test_short_link_resolves_only_when_opened_and_requires_final_host_confirmation(self):
        pasted = await self.request("link.extract", text="【分享】 https://b23.tv/abc9?from=app")
        with patch.object(self.b, "defer_link", side_effect=lambda _, use, **kw:
                          asyncio.create_task(use("https://unexpected.invalid/watch"))) as resolver:
            with self.assertRaises(BridgeError) as e:
                await self.request("open", input=pasted["url"])
            self.assertEqual(e.exception.code, "UNTRUSTED_DOMAIN")
            self.assertEqual(resolver.call_args.args[0], "https://b23.tv/abc9")
            self.assertEqual(self.b.pending_trust[0]["uri"], "https://unexpected.invalid/watch")
        self.b.mpv.command.assert_not_awaited()

    async def test_maximum_season(self):
        for i in range(200, 0, -1):
            (self.path / f"EP{i}.mkv").write_bytes(b"x")
        self.assertEqual((await self.request())["added"], 200)
        self.assertEqual([r["name"] for r in self.b.store.load()["items"]],
                         [f"EP{i}.mkv" for i in range(1, 201)])
        (self.path / "EP201.mkv").write_bytes(b"x")
        with self.assertRaises(BridgeError) as e:
            await self.request()
        self.assertEqual(e.exception.code, "FOLDER_LIMIT")
        self.assertEqual(len(self.b.store.load()["items"]), 200)

    def test_network_device_reparse_and_missing_paths(self):
        with patch("os.lstat") as check:
            for path in (r"\\server\share", r"\\?\C:\win", r"\\.\PhysicalDrive0",
                         "//host/dir", "https://bad", "relative", str(self.path / ".." / "sibling")):
                with self.assertRaises(BridgeError):
                    scan_folder(path)
            check.assert_not_called()
        with patch("os.lstat", return_value=Mock(st_mode=stat.S_IFDIR, st_file_attributes=1024)), \
                patch("os.scandir") as scan:
            with self.assertRaises(BridgeError):
                scan_folder(str(self.path))
            scan.assert_not_called()

    def test_link_files_and_parent_not_followed(self):
        file = self.path / "real.mp4"
        file.write_bytes(b"x")
        alias = self.path.parent / "linked"
        try:
            alias.symlink_to(self.path, target_is_directory=True)
            (self.path / "copy.mp4").symlink_to(file)
        except OSError:
            self.skipTest("symbolic link creation unavailable")
        with self.assertRaises(BridgeError):
            scan_folder(str(alias))
        self.assertEqual(len(scan_folder(str(self.path))), 1)

    async def test_bounds_roll_back_all(self):
        with self.assertRaises(BridgeError) as e:
            await self.request()
        self.assertEqual(e.exception.code, "NO_VIDEOS")
        for f in ("a.mp4", "b.mp4", "c.mp4"):
            (self.path / f).write_bytes(b"x")
        for attr, code in (("local_video.MAX_ENTRIES", "FOLDER_LIMIT"), ("local_video.MAX_VIDEOS", "FOLDER_LIMIT"),
                           ("queue_store.MAX_ITEMS", "BAD_REQUEST")):
            with patch("yqk." + attr, 2), self.assertRaises(BridgeError) as e:
                await self.request()
            self.assertEqual(e.exception.code, code)
            self.assertEqual(self.b.store.load()["items"], [])

    async def test_late_scan_does_not_modify_queue_on_shutdown(self):
        (self.path / "ep1.mp4").write_bytes(b"x")
        ready, release = threading.Event(), threading.Event()

        def blocked(path):
            ready.set()
            release.wait(2)
            return scan_folder(path)

        with patch("yqk.local_video.scan_folder", blocked):
            result = await self.b.command("queue.import_folder", {"path": str(self.path)}, "entry:desktop")
            try:
                self.assertTrue(await asyncio.to_thread(ready.wait, 1))
                self.b._lists.close()
                self.assertEqual((await result).code, "CANCELLED")
            finally:
                release.set()
        self.assertEqual(self.b.store.load()["items"], [])


if __name__ == "__main__":
    unittest.main()
