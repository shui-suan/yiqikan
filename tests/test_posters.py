"""Queue artwork must not become a general file reader, relay or player command."""
import asyncio
import base64
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import posters
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.queue_store import make_item


_FRAME = b"\xff\xd8dummy\xff\xd9"
_PREFIX = "data:image/jpeg;base64,"
_URI = "https://www.youtube.com/watch?v=abcdefGHI12"


class Artwork(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.movie = self.root / "样片 离线.mkv"
        self.movie.write_bytes(b"\x1a\x45\xdf\xa3" + b"0" * 1024)
        self.b = Bridge(r"\\.\pipe\yiqikan-desktop-test", Config({"trusted_domains": "youtube.com"}),
                        data_dir=tmp.name)
        self.key = self.add(str(self.movie))
        self.b._posters = posters.Posters("mpv.exe")
        self.addAsyncCleanup(self.b._posters.close)
        decoder = patch.object(posters, "PreviewWorker")
        self.decoder = decoder.start()
        self.addCleanup(decoder.stop)
        self.worker = self.decoder.return_value
        self.worker.options = {}
        self.worker.frame = AsyncMock(return_value=_FRAME)
        self.worker.close = AsyncMock()
        remote = patch.object(posters.public_posters, "fetch", return_value=("image/jpeg", _FRAME))
        self.fetch = remote.start()
        self.addCleanup(remote.stop)

    def add(self, source):
        return self.b.store.add([make_item({"input": source})])["ids"][0]

    async def request(self, **fields):
        result = await self.b.command("queue.poster", fields, "entry:desktop")
        if asyncio.isfuture(result):
            result = await result
        self.assertEqual(result.keys(), fields.keys() | {"image"})
        self.assertEqual(dict(fields, image=result["image"]), result)
        return result["image"]

    def room(self):
        item = {"id": 17, "kind": "file", "name": "masked", "by": "owner",
                "size": self.movie.stat().st_size, "local_path": str(self.movie)}
        session = "a" * 24
        self.room_plugin = SimpleNamespace(
            my_name="owner", _room_session=session, _in_room=lambda: True,
            items=[item], finder=SimpleNamespace(_recent=[("masked", str(self.movie))]))
        self.b.plugins["sync"] = self.room_plugin
        return dict(room_session=session, room_item_id="17")

    async def test_desktop_and_ids_only(self):
        self.assertTrue(self.b.capabilities["posters"])
        for origin in ("entry:browser-ext", "plugin:sync", "lua"):
            with self.assertRaises(BridgeError):
                await self.b.command("queue.poster", {"id": self.key}, origin)
        room = self.room()
        for payload in ({}, {"id": " "}, {"id": str(self.movie)}, {"id": self.key, "url": _URI},
                        dict(room, path=str(self.movie)), dict(room, id=self.key), dict(room, room_session=""),
                        *(dict(room, room_item_id=x) for x in ("01", "0", 1, True, "+2", "２", str(2**53)))):
            with self.assertRaises(BridgeError):
                await self.request(**payload)
        self.assertIsNone(await self.request(id="missing"))
        self.decoder.assert_not_called()
        self.fetch.assert_not_called()

    async def test_single_decode_cache_and_revalidation(self):
        image, duplicate = await asyncio.gather(*(self.request(id=self.key) for _ in range(2)))
        self.assertEqual(image, _PREFIX + base64.b64encode(_FRAME).decode("ascii"))
        self.assertEqual(duplicate, image)
        self.assertEqual(await self.request(id=self.key), image)
        self.worker.frame.assert_awaited_once()
        self.worker.close.assert_awaited_once()
        self.assertEqual(self.worker.options["demuxer-lavf-format"], "matroska")
        self.assertEqual(self.worker.options["demuxer-lavf-o"], "protocol_whitelist=none")
        self.movie.write_bytes(b"#EXT" + b"0" * 1024)
        self.assertIsNone(await self.request(id=self.key))
        self.movie.unlink()
        self.assertIsNone(await self.request(id=self.key))
        self.worker.frame.assert_awaited_once()

    async def test_stale_session_and_no_room_filename_lookup(self):
        args = self.room()
        self.assertIsNone(await self.request(**dict(args, room_session="f" * 24)))
        self.assertIsNone(await self.request(**dict(args, room_item_id="1")))
        entry = self.room_plugin.items[0]
        entry["by"] = "peer"
        self.assertIsNone(await self.request(**args))
        entry["by"] = "owner"
        entry["size"] += 1
        self.assertIsNone(await self.request(**args))
        entry["size"] -= 1
        recent = self.room_plugin.finder._recent
        recent.append(("masked", "other"))
        self.assertIsNone(await self.request(**args))
        recent.clear()
        self.assertIsNone(await self.request(**args))
        self.decoder.assert_not_called()
        recent.append(("masked", str(self.movie)))
        self.assertTrue(await self.request(**args))

    async def test_late_result_discarded(self):
        args = self.room()

        async def disconnect(*_):
            self.room_plugin._room_session = "b" * 24
            return _FRAME

        self.worker.frame.side_effect = disconnect
        self.assertIsNone(await self.request(**args))
        self.worker.close.assert_awaited_once()

    @unittest.skipUnless(os.name == "nt", "Windows desktop read sharing")
    async def test_decoder_holds_source_read_only(self):
        replacement = self.root / "swap.mkv"
        replacement.write_bytes(b"#EXTM3U\n")

        async def race(*_):
            with self.assertRaises(PermissionError):
                os.replace(replacement, self.movie)
            with self.assertRaises(PermissionError):
                self.movie.write_bytes(b"#EXTM3U\n")
            return _FRAME

        self.worker.frame.side_effect = race
        self.assertTrue(await self.request(id=self.key))
        os.replace(replacement, self.movie)
        self.assertIsNone(await self.request(id=self.key))

    async def test_renamed_playlist_link_and_truncated_source(self):
        for i, head in enumerate((b"#EXTM3U", b"ffconcat version 1.0", b"#EXT-X", b"edl://",
                                  b"[playlist]", b"<!DOCTYPE", b"\x89PNG")):
            bad = self.root / ("bad%d.mp4" % i)
            bad.write_bytes(head + b"\nfile:///no.mp4")
            self.assertIsNone(await self.request(id=self.add(str(bad))))
        os.link(self.movie, self.root / "hard.mkv")
        self.assertIsNone(await self.request(id=self.key))
        self.decoder.assert_not_called()

    async def test_cache_ttl_lru_and_shutdown(self):
        with patch.object(posters, "now") as clock:
            for n in range(25):
                clock.return_value = n + 1.
                video = self.root / ("%02d.mkv" % n)
                video.write_bytes(self.movie.read_bytes())
                key = self.add(str(video))
                self.assertTrue(await self.request(id=key))
            self.assertEqual(len(self.b._posters.local), 24)
            self.assertEqual(self.worker.frame.await_count, 25)
            clock.return_value = 625.1
            self.assertTrue(await self.request(id=key))
            self.assertEqual(self.worker.frame.await_count, 26)
            await self.b._posters.close()
            self.assertFalse(self.b._posters.local)
            self.assertIsNone(await self.request(id=key))

    async def test_no_log_or_retry_for_decode_failure(self):
        self.worker.frame.side_effect = RuntimeError(str(self.movie))
        self.assertIsNone(await self.request(id=self.key))
        self.assertIsNone(await self.request(id=self.key))
        self.worker.frame.assert_awaited_once()
        self.worker.close.assert_awaited_once()

    async def test_public_https_only_for_trusted_ids(self):
        personal = self.add(_URI)
        self.assertTrue(await self.request(id=personal))
        self.fetch.assert_called_once_with(_URI)
        self.fetch.reset_mock()
        args = self.room()
        item = self.room_plugin.items[0]
        item.update(kind="url")
        for url in (_URI + "&token=secret", "https://127.0.0.1/secret", "https://www.youtube.com/",
                    "https://www.youtube.com.evil.invalid/watch?v=abcdefGHI12", "file:///secret"):
            item["uri"] = url
            self.assertIsNone(await self.request(**args))
        item.update(uri=_URI, local_no_export=True)
        self.assertIsNone(await self.request(**args))
        with patch.object(self.b, "trusted", return_value=False):
            self.assertIsNone(await self.request(id=personal))
        self.fetch.assert_not_called()
        self.decoder.assert_not_called()

    async def test_oversize_and_failed_remote(self):
        key = self.add(_URI)
        for reply in (("image/jpeg", b"\xff\xd8" + b"n" * 42000 + b"\xff\xd9"),
                      ("image/svg+xml", _FRAME), ("image/jpeg", b"<html>"), None):
            self.fetch.return_value = reply
            self.assertIsNone(await self.request(id=key))
        self.fetch.side_effect = OSError("host")
        self.assertIsNone(await self.request(id=key))

    async def test_background_limits_and_close(self):
        release = threading.Event()
        callers = []
        try:
            def fetch(uri):
                callers.append(uri)
                release.wait(3)
                return "image/jpeg", _FRAME

            self.fetch.side_effect = fetch
            requests = []
            for index in range(14):
                key = self.add(_URI[:-2] + "%02d" % index)
                requests.append(self.b._posters.request(self.b, {"id": key}))
            self.assertEqual(len(self.b._posters.active), 12)
            self.assertIsNone(requests[-1]["image"])
            for _ in range(100):
                if len(callers) == 2:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(len(callers), 2)
            self.assertTrue(await self.b.command("hello", {}, "entry:desktop"))
            await self.b._posters.close()
            self.assertFalse(self.b._posters.active)
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()
