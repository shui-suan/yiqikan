"""Deterministic hover preview policy and lifetime checks (no media, no network)."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import preview
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE
from yqk.config import Config


def track(h, url):
    return ("!new_stream;!no_clip;!no_chapters;!delay_open,media_type=video,codec=%4%h264,w=640,h="
            + str(h) + ",fps=0;!track_meta,title=%0%,byterate=90000,program_id=0;%"
            + str(len(url.encode())) + "%" + url + ",length=60;")


class Preview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Bridge(r"\\.\pipe\yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        self.props = {"seekable": True, "playlist-pos": 0, "playlist/0/id": 7}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        b.entry, b.frame_ready = 7, True
        b.m.update(vid=1, duration=90)
        self.select(str(Path(tmp.name) / "private.mkv"))
        decoder = patch("yqk.preview_worker.PreviewWorker")
        self.new = decoder.start()
        self.addCleanup(decoder.stop)
        self.worker = self.new.return_value
        self.worker.frame = AsyncMock(return_value=b"\xff\xd8frame\xff\xd9")
        self.worker.close = AsyncMock()

    def select(self, path):
        self.b.m["path"] = path
        self.b._share_source = (7, path, path)

    async def asyncTearDown(self):
        if self.b._previews:
            await self.b._previews.close()

    async def request(self, pos=3, entry=7):
        value = await self.b.command("playback.preview", dict(entry=entry, pos=pos), "entry:desktop")
        return await value if asyncio.isfuture(value) else value

    async def test_no_external_input_or_arbitrary_sources(self):
        cmd = self.b.command
        args = dict(entry=7, pos=3)
        for payload in (dict(args, path="x"), dict(args, pos=True), dict(args, pos=1.3),
                        dict(args, entry=False), dict(args, pos=-1), {}, None):
            with self.assertRaises(BridgeError):
                await cmd("playback.preview", payload, "entry:desktop")
        with self.assertRaises(BridgeError):
            await cmd("playback.preview", args, "entry:browser")
        self.b.mpv.path = "other"
        with self.assertRaises(BridgeError):
            await self.request()
        self.new.assert_not_called()

    async def test_only_confirmed_playable_entry(self):
        b = self.b
        for pos, entry in [(90, 7), (3, 0), (3, 8)]:
            self.assertIsNone((await self.request(pos, entry))["image"])
        b._quality.active = 2
        self.assertIsNone((await self.request())["image"])
        b._quality.active = None
        b.m["vid"] = False
        self.assertIsNone((await self.request())["image"])
        b.m["vid"] = 1
        b._share_source = None
        self.assertIsNone((await self.request())["image"])
        b.mpv.get.assert_not_called()
        self.select(str(Path.cwd() / "other.mkv"))
        self.props["playlist/0/id"] = 8
        self.assertIsNone((await self.request())["image"])
        self.new.assert_not_called()

    async def test_private_response_lru_and_cache_lifetime(self):
        with patch.object(preview, "LOCAL_INTERVAL", 0), patch.object(preview, "CACHE_SIZE", 2):
            for pos in (0, 20, 0, 10, 89):
                reply = await self.request(pos)
                self.assertEqual(set(reply), {"entry", "pos", "image"})
                self.assertTrue(reply["image"].startswith("data:image/jpeg;base64,"))
                self.assertNotIn("private", json.dumps(reply))
            self.new.assert_called_once()
            self.assertEqual(self.worker.frame.await_count, 4)
            self.assertEqual(list(self.b._previews.frames), [10, 89])
            await self.b._on_mpv(dict(event="property-change", name="vid", data=2))
            self.assertFalse(self.b._previews.frames)
            self.assertIsNotNone((await self.request(89))["image"])
            self.assertEqual(self.new.call_args.kwargs, {"vid": 2})
            self.assertEqual(self.worker.frame.await_count, 5)

    async def test_work_does_not_hold_serial_bridge_and_end_cancels(self):
        entered = asyncio.Event()

        async def stalled(pos):
            entered.set()
            await asyncio.sleep(60)

        self.worker.frame.side_effect = stalled
        pending = await self.b.command("playback.preview", {"entry": 7, "pos": 6}, "entry:desktop")
        self.assertTrue(asyncio.isfuture(pending))
        await asyncio.wait_for(entered.wait(), 1)
        self.assertIsNone((await self.request(8))["image"])
        self.worker.frame.assert_awaited_once_with(6)
        await self.b._on_mpv(dict(event="start-file", playlist_entry_id=9))
        self.assertIsNone((await asyncio.wait_for(pending, 1))["image"])
        self.assertFalse(self.b._previews.frames)
        self.worker.close.assert_awaited_once()

    async def test_cancel_even_before_task_starts(self):
        pending = await self.b.command("playback.preview", {"entry": 7, "pos": 6}, "entry:desktop")
        await self.b._previews.close()
        self.assertIsNone((await asyncio.wait_for(pending, 1))["image"])
        self.new.assert_not_called()

    async def test_bad_frames_errors_and_cooldown(self):
        self.worker.frame.side_effect = [RuntimeError("private"), b"invalid",
                                         b"\xff\xd8" + bytes(preview.MAX_JPEG) + b"\xff\xd9"]
        for _ in range(3):
            self.assertEqual(await self.request(), dict(entry=7, pos=3, image=None))
            self.assertIsNone((await self.request(5))["image"])
            self.b._previews.clear()
        self.assertEqual(self.worker.frame.await_count, 3)
        self.assertLess(preview.MAX_JPEG * 4 // 3 + 1024, MAX_LINE)

    async def test_network_backoff_and_no_ambient_credentials(self):
        path = "https://media.example/private.mkv?session=abc"
        self.select(path)
        self.props["stream-path"] = path
        self.b.m["paused-for-cache"] = True
        self.assertIsNone((await self.request())["image"])
        self.new.assert_not_called()
        self.b.m["paused-for-cache"] = False
        self.assertIsNotNone((await self.request())["image"])
        self.assertEqual(self.new.call_args.kwargs, {"vid": 1})
        self.assertEqual(self.new.call_args.args[1], path)

    async def test_main_buffering_cancels_remote_download_and_keeps_cached_frames(self):
        self.props["stream-path"] = "https://media.example/movie"
        self.select(self.props["stream-path"])
        ready = asyncio.Event()

        async def stalled(pos):
            ready.set()
            await asyncio.sleep(60)

        with patch.object(preview, "ONLINE_INTERVAL", 0):
            cached = await self.request(3)
            self.assertIsNotNone(cached["image"])
            self.worker.frame.side_effect = stalled
            task = asyncio.create_task(self.request(10))
            await asyncio.wait_for(ready.wait(), 1)
            await self.b._on_mpv(dict(event="property-change", name="paused-for-cache", data=True))
            self.assertIsNone((await asyncio.wait_for(task, 1))["image"])
            self.worker.close.assert_awaited_once()
            self.assertEqual(await self.request(3), cached)
            self.assertIsNone((await self.request(5))["image"])
            self.assertEqual(self.worker.frame.await_count, 2)

    async def test_extractor_selects_smallest_whole_permitted_video(self):
        self.select("https://www.bilibili.com/video/BVtest")
        low = "https://cdn.bilivideo.cn/片.m4s?expires=1;sign=%23"
        edl = ("edl://" + track(720, "https://v.bilivideo.com/h") + track(360, low)
               + track(240, "https://v.bilivideo.com.invalid/m")
               + track(240, "https://token@v.bilivideo.cn/other")
               + track(240, "file:///local") + track(96, "https://v.bilivideo.com/tiny"))
        self.props.update({"stream-path": edl, "user-agent": "agent\r\nInjected: x"})
        self.assertIsNotNone((await self.request())["image"])
        self.assertEqual(self.new.call_args.args[1], low)
        self.assertEqual(self.new.call_args.kwargs, {"referrer": "https://www.bilibili.com/"})
        self.assertNotIn("sign", json.dumps(await self.request()))
        self.assertIsNone(preview._video_url(edl[:-40], ("googlevideo.com",)))

    async def test_unseekable_and_unsupported_media(self):
        for path in ("edl://abc", "memory://abc", "//server/private", "https://a.b/1"):
            self.select(path)
            self.props["stream-path"] = "https://other.invalid/2"
            self.assertIsNone((await self.request())["image"])
        self.props["seekable"] = False
        self.select("https://a.b/2")
        self.props["stream-path"] = "https://a.b/2"
        self.assertIsNone((await self.request())["image"])
        self.new.assert_not_called()


if __name__ == "__main__":
    unittest.main()
