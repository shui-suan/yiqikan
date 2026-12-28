"""Desktop gate, late DAV responses and per-session relay lifetime."""
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import private_library as lib
from yqk.bridge import Bridge
from yqk.common import BridgeError

TOKEN = "3" * 32
URL = "http://127.0.0.1:3210/yqk-dav/" + TOKEN * 2 + ".mkv"


class Library(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pending = asyncio.Queue()
        self.b = b = SimpleNamespace(entry=12, loading=None, plugins={}, m={"path": None},
                                     mpv=SimpleNamespace(path="yiqikan-desktop-test"), engine="mpv",
                                     post=lambda fn, *a: self.pending.put_nowait((fn, a)))
        self.lib = b._library = lib.Session(b)
        self.lib.library = Mock()
        self.lib.library.stream.return_value = dict(url=URL, format="matroska", name="private", size=12345)

    async def finish(self):
        fn, args = await asyncio.wait_for(self.pending.get(), 5)
        await fn(*args)

    async def test_auth_boundaries(self):
        for action in ("library.status", "library.connect", "library.play", "control.next_episode"):
            with self.assertRaises(BridgeError) as err:
                await Bridge.command(self.b, action, {}, "entry:browser-ext")
            self.assertEqual(err.exception.code, "FORBIDDEN")
        self.b.engine = "vlc"
        with self.assertRaises(BridgeError) as err:
            await Bridge.command(self.b, "library.status", {}, "entry:desktop")
        self.assertEqual(err.exception.code, "PLAYER_UNSUPPORTED")

    async def test_no_web_input(self):
        for kind, args in (("play", {"id": "../bad"}), ("share", {"id": TOKEN, "url": URL}),
                           ("browse", {"folder": "/path"}), ("browse", {"offset": True}),
                           ("disconnect", {"path": URL}), ("play", {"id": TOKEN, "args": {}})):
            with self.assertRaises(BridgeError):
                await self.lib.command("library." + kind, args)
        self.lib.library.stream.assert_not_called()
        self.lib.library.browse.assert_not_called()

    async def test_stale_selection_discards_token(self):
        pending = await self.lib.command("library.play", {"id": TOKEN})
        with self.assertRaises(BridgeError) as err:
            await self.lib.command("library.play", {"id": TOKEN})
        self.assertEqual(err.exception.code, "BUSY")
        self.b.entry = 14
        await self.finish()
        self.assertEqual((await pending).code, "STALE_MEDIA")
        self.lib.library.discard.assert_called_once_with(TOKEN)
        self.assertFalse(self.lib.streams)

    async def test_returned_to_same_room_item(self):
        p = self.b.plugins["sync"] = Mock(current=42, loading=None, _substitute=None)
        p._missing_key.return_value = "match"
        pending = await self.lib.command("library.match", {"id": TOKEN, "room_session": "a", "room_item_id": "42"})
        p._source_epoch = object()
        await self.finish()
        self.assertEqual((await pending).code, "STALE_MEDIA")
        p._load_room_target.assert_not_called()

    async def test_disconnect_during_login(self):
        self.lib.library = None
        server = Mock()
        with patch.object(lib, "_connect", return_value=(server, {"items": []})):
            pending = await self.lib.command("library.connect",
                                             dict(url="https://example.invalid", username="", password="",
                                                  allow_http=False, allow_private=False))
            fn, args = await asyncio.wait_for(self.pending.get(), 5)
            # Make sure a completed but as-yet unconsumed connection is revoked.
            await self.lib.close()
            server.close.assert_called_once()
            await fn(*args)
            self.assertEqual((await pending).code, "DAV_CLOSED")
            server.close.assert_called_once()

    async def test_disconnect_during_load(self):
        pending = await self.lib.command("library.play", {"id": TOKEN})
        await self.lib.command("library.disconnect", {})
        await self.finish()
        self.assertEqual((await pending).code, "DAV_CLOSED")
        self.assertFalse(self.lib.streams)

    async def test_pages(self):
        self.lib.library.browse.return_value = dict(folder="", parent=None, items=list(range(83)))
        page = await self.lib.command("library.browse", {})
        await self.finish()
        self.assertEqual(len((await page)["items"]), 40)
        self.assertEqual((await self.lib.command("library.browse", {"offset": 80}))["items"], [80, 81, 82])
        self.lib.library.browse.assert_called_once_with("")

    def test_mpv_options(self):
        with self.assertRaises(BridgeError):
            lib.options(self.b, URL)
        self.lib.formats[URL] = "matroska"
        options = lib.options(self.b, URL)
        self.assertIn("access-references=no", options)
        self.assertIn("demuxer-lavf-format=matroska", options)
        self.assertIn("ytdl=no", options)
        self.assertNotIn(URL, str(options))


if __name__ == "__main__":
    unittest.main()
