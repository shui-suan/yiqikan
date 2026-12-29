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
from yqk.local_inputs import PLAYLIST_BYTES, scan_playlist
from yqk.local_video import scan_folder
from yqk.mpvipc import MpvError
from yqk.player_adapter import capabilities
from yqk.share_text import extract, extract_batch


class ShareTests(unittest.TestCase):
    def test_batch_uses_only_public_ids_and_first_valid_time_per_video(self):
        text = ("【群聊】 BV1qW4y1a7fU\nhttps://m.bilibili.com/video/BV1qW4y1a7fU?t=2m3s&token=PRIVATE，"
                "BV1qW4y1a7fU?t=55；BV1qW4y1a7fU?p=2&start=99.5\n"
                "https://youtu.be/ABCDefgH_34?si=PRIVATE#t=1h2m3s "
                "https://youtube.com/watch?v=ABCDefgH_34&list=PL0123456789012345\n"
                "b23.tv/abc/?token=PRIVATE，https://b23.tv/abc\n"
                "https://twitch.tv/videos/123?t=85s https://twitch.tv/Test_User?t=8")
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
                patch("yqk.bridge.expand_short_url", side_effect=AssertionError("resolved")):
            rows, dup, skipped = extract_batch(text)
        self.assertEqual((dup, skipped), (4, 0))
        self.assertEqual([r.get("start_pos") for r in rows], [123, 99.5, 3723, None, 85, None])
        self.assertEqual([r["url"] for r in rows], [
            "https://www.bilibili.com/video/BV1qW4y1a7fU/",
            "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=2",
            "https://www.youtube.com/watch?v=ABCDefgH_34", "https://b23.tv/abc",
            "https://www.twitch.tv/videos/123", "https://www.twitch.tv/test_user"])
        self.assertNotIn("PRIVATE", repr(rows))

    def test_batch_rejects_nested_targets_and_never_returns_raw_text(self):
        for bad in ("https://evil.test/watch?v=BV1qW4y1a7fU", "http://localhost/BV1qW4y1a7fU",
                    "https://b23.tv.evil.test/abc", "https://b23.tv@evil.test/a",
                    "https://b23.tv/../a", "https://u:PRIVATE@b23.tv/a", "https://b23.tv:443/a",
                    "https://bilibili.com/bangumi/play/ep1/../../private",
                    "https://evil.test/?next=https://b23.tv/abc", "file:///C:/private/BV1qW4y1a7fU",
                    "javascript:BV1qW4y1a7fU", r"C:\private\BV1qW4y1a7fU", "https://localhost/x.mp4",
                    "https://www.bilibili.com/video/BV1qW4y1a7fU?p=1&p=2", "https://twitch.tv/settings"):
            with self.subTest(bad=bad):
                rows, dup, _ = extract_batch("看这个 b23.tv/ok " + bad)
                self.assertEqual(([r["url"] for r in rows], dup), (["https://b23.tv/ok"], 0))
        for bad in ("t=-1", "t=1e10", "t=4&start=5", "t=1#t=2", "start=604801", "t=4.0001", "t=NaN"):
            self.assertNotIn("start_pos", extract_batch("BV1qW4y1a7fU?" + bad)[0][0])
        for bad in (None, "b23.tv/a \u202e", "B" * 16385, "https://example.org/no"):
            with self.assertRaises(BridgeError):
                extract_batch(bad)

    def test_batch_limit_before_deduplication(self):
        raw = "\n".join(f"b23.tv/id{i}" for i in range(50))
        self.assertEqual(len(extract_batch(raw)[0]), 50)
        with self.assertRaises(BridgeError) as more:
            extract_batch(raw + " b23.tv/id1")
        self.assertEqual(more.exception.code, "LINK_LIMIT")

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

    async def test_playlist_preserves_written_order_and_only_commits_once(self):
        folder = self.path / "国语"
        folder.mkdir()
        for n in (10, 2, 3):
            (folder / ("EP%d.mkv" % n)).write_bytes(b"x")
        listing = self.path / "我的片单.M3U8"
        listing.write_text("#EXTM3U\n#EXTINF:4,private\ufeff\n.\\国语\\EP10.mkv\n国语/EP2.mkv\n"
                           + str(folder / "EP3.mkv") + "\n国语/EP10.mkv\n", encoding="utf-8-sig")

        async def submit():
            return await self.request("queue.import_playlist", path=str(listing))

        a, b = await asyncio.gather(submit(), submit())
        self.assertEqual(sorted((t["added"], t["duplicates"]) for t in (a, b)), [(0, 4), (3, 1)])
        self.assertEqual(a["rev"], b["rev"])
        self.assertEqual(set(a), {"added", "duplicates", "rev", "total"})
        rows = self.b.store.load()["items"]
        self.assertEqual([r["name"] for r in rows], ["EP10.mkv", "EP2.mkv", "EP3.mkv"])
        self.assertNotIn("private", str(rows))
        self.assertFalse(self.b.store.load()["current_id"])
        self.b.emit_entry.assert_called_once()
        self.b.mpv.command.assert_not_awaited()
        legacy = listing.with_suffix(".m3u")
        legacy.write_text("国语/EP2.mkv\n", encoding="gb18030")
        self.assertEqual(scan_playlist(str(legacy))[0]["name"], "EP2.mkv")

    async def test_bad_playlist_is_all_or_nothing_and_redacted(self):
        listing = self.path / "private.m3u8"
        outside = self.path.parent / "outside.mkv"
        outside.write_bytes(b"clip")
        (self.path / "ok.mp4").write_bytes(b"clip")
        (self.path / "fake.mkv").write_bytes(b"#EXTM3U\nhttps://example.org/private")
        for row in ("../outside.mkv", str(outside), r".\..\outside.mkv", "file:///outside.mkv",
                    "https://example.org/private.mp4", r"\\server\private.mkv", r"\\?\C:\private.mkv",
                    "C:private.mkv", "missing.mp4", "ok.mp4:stream.mp4", "private.m3u8", "fake.mkv",
                    "NUL.mp4", "private.mp4\x00", "edl://ok.mp4", "private.wav"):
            listing.write_text("ok.mp4\n" + row, encoding="utf8")
            with self.subTest(row=row), self.assertRaises(BridgeError) as e:
                await self.request("queue.import_playlist", path=str(listing))
            self.assertEqual(e.exception.code, "INVALID_PLAYLIST")
            self.assertNotIn("private", str(e.exception.as_dict()))
        self.assertEqual(self.b.store.load()["items"], [])
        self.b.emit_entry.assert_not_called()
        self.b.mpv.command.assert_not_awaited()

    def test_hls_is_detected_before_any_media_lookup_and_limits_are_enforced(self):
        listing = self.path / "show.m3u8"
        for raw, code in ((b"#EXTM3U\nno.ts\n#EXT-X-ENDLIST", "HLS_PLAYLIST"),
                          (b"#EXTM3U\n  #ext-x-stream-inf:BANDWIDTH=100\nsub.m3u8", "HLS_PLAYLIST"),
                          (b"#EXTM3U\n", "INVALID_PLAYLIST"), (b"\xff\xfe\xfe", "INVALID_PLAYLIST"),
                          (b"x"* (PLAYLIST_BYTES + 1), "PLAYLIST_TOO_LARGE"),
                          (b"clip.ts\n" * 201, "PLAYLIST_TOO_LARGE")):
            listing.write_bytes(raw)
            with patch("yqk.local_inputs._resolve") as resolve, self.assertRaises(BridgeError) as e:
                scan_playlist(str(listing))
            resolve.assert_not_called()
            self.assertEqual(e.exception.code, code)

    async def test_desktop_only_capture_and_no_caller_paths(self):
        for kind in ("control.screenshot", "control.audio_file", "control.secondary_subtitle", "queue.import_playlist"):
            with self.assertRaises(BridgeError) as e:
                await self.b.command(kind, {}, "entry:browser-ext")
            self.assertEqual(e.exception.code, "FORBIDDEN")
        for engine in ("vlc", "mpc-hc", "mpc-be"):
            self.b.engine = engine
            for key in ("screenshot", "audio_file", "secondary_subtitle"):
                self.assertFalse(capabilities(engine)[key])
                with self.assertRaises(BridgeError) as e:
                    await self.b.command("control."+key, {}, "entry:desktop")
                self.assertEqual(e.exception.code, "PLAYER_UNSUPPORTED")
            self.assertTrue(capabilities(engine)["playlist_import"])
        self.b.engine = "mpv"
        for args, code in (({"path": str(self.path)}, "BAD_REQUEST"), ({"scope": "room"}, "BAD_REQUEST"),
                           ({}, "NO_VIDEO")):
            with self.assertRaises(BridgeError) as e:
                await self.b.command("control.screenshot", args, "entry:desktop")
            self.assertEqual(e.exception.code, code)
        self.b.mpv.command.assert_not_awaited()

    async def test_capture_clean_png_and_redacted_error(self):
        self.b.m.update(path="private.mkv", vid=1)
        self.b.frame_ready = True
        folder = self.path.parent / "screenshots"
        png = b"\x89PNG\r\n\x1a\n" + bytes(80) + b"\0\0\0\0IEND\xaeB\x60\x82"

        async def write(cmd, path, mode):
            self.assertEqual((cmd, mode), ("screenshot-to-file", "video"))
            self.assertEqual(Path(path).parent.parent, folder)
            Path(path).write_bytes(png)

        async def shot():
            return await self.b.command("control.screenshot", {}, "entry:desktop")

        self.b.mpv.command.side_effect = write
        result = await shot()
        self.assertEqual(set(result), {"filename"})
        name = result["filename"]
        self.assertRegex(name, r"^Yiqikan-\d{8}-\d{6}-[0-9a-f]{12}\.png$")
        self.assertEqual((folder/name).read_bytes(), png)
        with self.assertRaises(BridgeError) as busy:
            await shot()
        self.assertEqual(busy.exception.code, "BUSY")
        self.b.mpv.command.side_effect = MpvError("private filename")
        self.b._next_screenshot = 0
        with self.assertRaises(BridgeError) as e:
            await shot()
        self.assertEqual(e.exception.code, "SCREENSHOT_FAILED")
        self.assertNotIn("private", str(e.exception.as_dict()))
        self.assertEqual(list(folder.iterdir()), [folder/name])

    async def test_symlinks_cannot_redirect_import_or_capture(self):
        listing = self.path / "list.m3u"
        listing.write_text("alias/file.ts", encoding="utf8")
        outside = self.path.parent / "other"
        outside.mkdir()
        (outside/"file.ts").write_bytes(b"clip")
        try:
            (self.path/"alias").symlink_to(outside, target_is_directory=True)
            (self.path.parent/"screenshots").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symbolic link creation unavailable")
        with self.assertRaises(BridgeError):
            scan_playlist(str(listing))
        self.b.m.update(path="private.mkv", vid=1)
        self.b.frame_ready = True
        with self.assertRaises(BridgeError):
            await self.b.command("control.screenshot", {}, "entry:desktop")
        self.b.mpv.command.assert_not_awaited()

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
