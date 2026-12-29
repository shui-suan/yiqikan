"""Offline tests of bounded, local-only artwork for completed viewings."""
import asyncio
import base64
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from yqk import diary_posters as art, posters, preview_worker, public_posters as public
from test_public_posters import BV, JPEG, YT, field


KEY = "d_" + "b7" * 12
EXTRA = b"".join(field(tag, b"Exif\0\0private") for tag in (*range(224, 240), 254))
DIRTY = JPEG[:2] + EXTRA + JPEG[2:-2] + EXTRA + JPEG[-2:]


class LocalArt(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / art.DIR
        self.path = self.folder / (KEY + ".jpg")

    def test_strips_every_app_and_comments_and_bounds(self):
        self.assertEqual(art.clean(DIRTY), JPEG)
        self.assertTrue(art.validate(JPEG))
        at_limit = JPEG[:-2] + bytes(32768 - len(JPEG)) + JPEG[-2:]
        self.assertTrue(art.validate(at_limit))
        for image in (b"", DIRTY, None, 1, b"\xff\xd8dummy\xff\xd9", JPEG[:-3], JPEG + JPEG,
                      JPEG[:2] + b"\xff\xe1\xff\xff" + JPEG[2:], JPEG + b"x",
                      at_limit[:-2] + b"\0\xff\xd9", JPEG.replace(b"\x01\x40\x01", b"\x01\x41\x01")):
            with self.assertRaises(ValueError):
                art.validate(image)
            self.assertFalse(art.write(self.root, KEY, image))
        self.assertFalse(self.folder.exists())

    def test_disk_roundtrip_and_atomic_failure(self):
        self.assertEqual(art.list_names(self.root), [])
        self.assertTrue(art.write(self.root, KEY, JPEG))
        self.assertEqual(art.list_names(self.root), [self.path.name])
        self.assertEqual(art.image(self.root, KEY), "data:image/jpeg;base64," + base64.b64encode(JPEG).decode())
        with patch.object(art.os, "replace", side_effect=PermissionError):
            self.assertFalse(art.write(self.root, KEY, JPEG))
        self.assertEqual(art.list_names(self.root), [self.path.name])
        self.assertEqual(art.read(self.root, KEY), JPEG)
        for bad in (DIRTY, JPEG[:-1], bytes(32769)):
            self.path.write_bytes(bad)
            self.assertEqual(art.image(self.root, KEY), "")
        self.assertTrue(art.remove(self.root, KEY))
        self.assertFalse(art.discard(self.root, KEY))
        self.assertFalse(self.path.exists())

    def test_names_and_links(self):
        for key in (None, 1, "", KEY + " ", KEY + ".jpg", KEY.upper(), KEY[:-1], "../" + KEY,
                    KEY + ":alt", "..\\" + KEY, KEY + "\0", KEY + "\n"):
            self.assertFalse(art.write(self.root, key, JPEG))
            self.assertFalse(art.discard(self.root, key))
            self.assertEqual(art.image(self.root, key), "")
        other = self.root / "other"
        other.mkdir()
        unrelated = other / self.path.name
        unrelated.write_bytes(JPEG)
        try:
            self.folder.symlink_to(other, target_is_directory=True)
        except OSError:  # Windows without create-symlink privileges
            self.folder.mkdir()
            with patch.object(art, "_checked", side_effect=lambda name, folder: Path(name) == self.root):
                self.assertFalse(art.write(self.root, KEY, JPEG))
        else:
            self.assertFalse(art.write(self.root, KEY, JPEG))
            self.assertFalse(art.discard(self.root, KEY))
            self.assertFalse(art.image(self.root, KEY))
            self.folder.unlink()
            self.folder.mkdir()
        self.path.hardlink_to(unrelated)
        self.assertFalse(art.write(self.root, KEY, JPEG))
        self.assertFalse(art.discard(self.root, KEY))
        self.assertFalse(art.image(self.root, KEY))
        self.assertTrue(self.path.samefile(unrelated))
        self.assertEqual(unrelated.read_bytes(), JPEG)


class Capture(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.root / "电影.mkv"
        self.file.write_bytes(b"\x1a\x45\xdf\xa3" + bytes(1024))
        self.b = SimpleNamespace(m={}, entry=7, item_id=None, _local_names=True, is_substitute=lambda: False,
                                 live_window=SimpleNamespace(live=False), trusted=lambda _: True)
        self.store = SimpleNamespace(enabled=True, install_poster=Mock(return_value=True))
        self.notify = Mock()
        self.service = posters.Posters("mpv")
        self.addAsyncCleanup(self.service.close)
        self.worker = self.enterContext(patch.object(posters, "PreviewWorker")).return_value
        self.worker.frame = AsyncMock(return_value=DIRTY)
        self.worker.close = AsyncMock()
        self.worker.options = {}
        self.enterContext(patch.object(public, "_CACHE", {}))
        self.fetch = self.enterContext(patch.object(public, "fetch", return_value=("image/jpeg", DIRTY)))

    def source(self, path, original=None):
        self.b.m["path"] = str(path)
        self.b._share_source = (self.b.entry, str(path), original or str(path))
        return posters.diary_source(self.b)

    def enqueue(self, source, key=KEY):
        return self.service.archive(source, self.store, key, self.notify)

    async def test_legacy_mpv_only_omits_curl_for_locked_down_local_poster(self):
        launch = self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=OSError))
        for source, locked in ((str(self.file), True), (str(self.file), False), (YT, False), (YT, True)):
            worker = preview_worker.PreviewWorker("mpv", source)
            if locked:
                worker.options["demuxer-lavf-o"] = "protocol_whitelist=none"
            with self.assertRaises(OSError):
                await worker._start(.5)
            await worker.close()
            args = launch.call_args.args
            self.assertNotIn(source, args)
            self.assertIn("--network-timeout=2", args)
            removed = set(preview_worker._FLAGS) - set(args)
            expected = {"--curl-connect-timeout=2", "--curl-buffer-size=128KiB",
                        "--curl-max-request-size=256KiB", "--curl-max-retries=0"}
            self.assertEqual(removed, expected if locked and source == str(self.file) else set())

    async def test_file_and_cleanup(self):
        src = self.source(self.file)
        await self.enqueue(src)
        self.worker.frame.assert_awaited_once()
        self.worker.close.assert_awaited_once()
        self.assertEqual(self.worker.options["demuxer-lavf-o"], "protocol_whitelist=none")
        self.fetch.assert_not_called()
        self.store.install_poster.assert_called_once_with(KEY, JPEG)
        self.notify.assert_called_once_with()
        self.file.write_bytes(b"\x1a\x45\xdf\xa3" + bytes(1025))
        await self.enqueue(src)
        self.file.write_bytes(b"#EXTM3U\n")
        await self.enqueue(self.source(self.file))
        self.worker.frame.assert_awaited_once()
        self.store.install_poster.assert_called_once()

    async def test_ineligible_and_stale_sources(self):
        self.assertIsNone(self.source(self.file, str(self.root / "other.mkv")))
        self.b._local_names = False
        self.assertIsNone(self.source(self.file))
        self.b._local_names = True
        for url in (YT + "&token=x", BV + "?private=x", "https://example.invalid/file.mp4",
                    "https://b23.tv/ABC", "http://127.0.0.1/m"):
            self.assertIsNone(self.source(url))
        self.b._poster_private = True
        self.assertIsNone(self.source(YT))
        self.b._poster_private = False
        self.b.live_window.live = True
        self.assertIsNone(self.source(YT))
        self.b.live_window.live = False
        self.b.is_substitute = lambda: True
        self.assertIsNone(self.source(self.file))
        self.b.is_substitute = lambda: False
        self.b.item_id = "x"
        self.b.store = SimpleNamespace(get=lambda _: dict(uri=YT, local_no_export=True))
        self.assertIsNone(self.source(YT))
        self.b.item_id = None
        self.b.trusted = lambda _: False
        self.assertIsNone(self.source(YT))
        self.b.entry += 1
        self.assertIsNone(posters.diary_source(self.b))
        self.fetch.assert_not_called()
        self.worker.frame.assert_not_awaited()

    async def test_public_cache_and_fetch(self):
        key = public.public_key(BV)
        public._CACHE[key] = public.now() + 1, ("image/jpeg", JPEG)
        cached = self.source(BV)
        public._CACHE.clear()
        await self.enqueue(cached)
        self.fetch.assert_not_called()
        self.store.install_poster.assert_called_once_with(KEY, JPEG)
        self.store.install_poster.return_value = False  # ticket removed while resolving
        await self.enqueue(self.source("https://example.invalid/stream?private=x", YT))
        self.fetch.assert_called_once_with(YT)
        self.assertEqual(self.store.install_poster.call_count, 2)
        self.notify.assert_called_once_with()
        self.fetch.return_value = ("image/jpeg", JPEG + b"trailing")
        await self.enqueue(self.source(BV))
        self.assertEqual(self.store.install_poster.call_count, 2)

    async def test_bounded_and_late_jobs(self):
        src = self.source(self.file)
        self.store.enabled = False
        self.assertIsNone(self.enqueue(src))
        self.store.enabled = True
        self.assertIsNone(self.enqueue(src, KEY + "x"))
        jobs = [self.enqueue(src, f"d_{i:024x}") for i in range(8)]
        self.assertEqual(sum(bool(x) for x in jobs), 4)
        self.assertIsNone(self.enqueue(src, f"d_{0:024x}"))
        self.store.enabled = False
        await self.service.close()
        self.assertFalse(self.service.archiving)
        self.store.enabled = True
        self.assertIsNone(self.enqueue(src))
        self.worker.frame.assert_not_awaited()
        self.store.install_poster.assert_not_called()

    async def test_shutdown_closes_slow_decoder(self):
        started = asyncio.Event()

        async def slow(*_):
            started.set()
            await asyncio.Event().wait()

        self.worker.frame.side_effect = slow
        task = self.enqueue(self.source(self.file))
        await asyncio.wait_for(started.wait(), 2)
        await self.service.close()
        self.assertTrue(task.cancelled())
        self.worker.close.assert_awaited_once()
        self.store.install_poster.assert_not_called()
        self.assertFalse(self.service.archiving)


if __name__ == "__main__":
    unittest.main()
