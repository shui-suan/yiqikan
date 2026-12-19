"""Lifecycle of a personal open while media events and other writers race it."""
import asyncio
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.config import Config
from yqk.queue_store import file_lock, make_item

URL = "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2"
TITLE = "画面比片名先到"


class Loading(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.b = b = Bridge("", Config({"watch_history": "yes", "filename_privacy": "raw"}), data_dir=root.name)
        self.props = {"time-pos": 25, "path": URL, "media-title": TITLE, "duration": 500}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 28})
        b.toast = Mock()
        b.m.update({"path": URL, "duration": 500, "pause": False})
        self.item = make_item({"input": URL})
        self.uid = b.store.add([self.item])["ids"][0]

    async def select_pending(self):
        result = await self.b.play_id(self.uid, "entry:desktop")
        await self.b._on_mpv({"event": "start-file", "playlist_entry_id": 28})
        return result

    async def title(self, value):
        self.props["media-title"] = value
        await self.b._on_mpv({"event": "property-change", "name": "media-title", "data": value})

    async def test_title_and_selection_commit_once_even_if_peer_takes_lock(self):
        b = self.b
        initial_revision = b.store.load()["rev"]
        pending = await self.select_pending()
        with ExitStack() as stack:
            save = b._remember_item
            def race(ld):
                save(ld)
                stack.enter_context(file_lock(b.store.lock))
            b._remember_item = race
            await b._on_mpv({"event": "file-loaded"})
            self.assertTrue(pending.done())
            self.assertEqual(pending.result()["status"], "loaded")
        self.assertEqual(b.store.get(self.uid)["title"], TITLE)
        self.assertEqual(b.store.load()["rev"], initial_revision + 1)

    async def test_delayed_title_fills_history_and_queue_without_duplicate(self):
        b = self.b
        pending = await self.select_pending()
        self.props["media-title"] = URL
        await b._on_mpv({"event": "file-loaded"})
        self.assertTrue(pending.done())
        await self.title(TITLE)
        b._history(force=True)
        self.assertEqual(b.history.page()["items"][0]["title"], TITLE)
        self.assertEqual(b.store.get(self.uid).get("title"), TITLE)
        revision = b.store.load()["rev"]
        await self.title("滚动的频道标题")
        self.assertEqual(b.store.load()["rev"], revision)
        self.assertEqual(b.store.get(self.uid).get("title"), TITLE)

    async def test_no_previous_title_when_property_change_is_late(self):
        b = self.b
        b.m["media-title"] = "上一部私有视频"
        pending = await self.select_pending()
        await b._on_mpv({"event": "file-loaded"})
        self.assertTrue(pending.done())
        b._history(force=True)
        self.assertEqual(b.history.page()["items"][0]["title"], TITLE)
        self.assertEqual(b.playback_state()["title"], TITLE)

    async def test_delayed_title_cannot_cross_a_second_media_change(self):
        b = self.b
        pending = await self.select_pending()
        self.props["media-title"] = URL
        await b._on_mpv({"event": "file-loaded"})
        self.assertTrue(pending.done())
        self.props["path"] = "https://www.bilibili.com/video/BVdifferent/"
        await self.title("第二部的名字")
        b._history(force=True)
        self.assertNotIn("第二部", b.history.page()["items"][0]["title"])
        self.assertFalse(b.store.get(self.uid).get("title"))

    async def test_no_restore_or_switch_to_duplicate_when_removed_during_load(self):
        b = self.b
        pending = await self.select_pending()
        b.store.remove(self.uid)
        other = b.store.add([make_item({"input": URL, "title": "另存版本"})])["ids"][0]
        await b._on_mpv({"event": "file-loaded"})
        self.assertTrue(pending.done())
        self.assertIsNone(pending.result()["item_id"])
        self.assertIsNone(b.item_id)
        self.assertEqual([i["id"] for i in b.store.load()["items"]], [other])
        self.assertEqual(b.store.get(other)["title"], "另存版本")
        self.assertEqual(b.store.page(trash=True)["total"], 1)

    async def test_file_loaded_before_start_of_newer_request_is_stale(self):
        b = self.b
        b.entry = 27
        pending = await b.play_id(self.uid, "entry:desktop")
        self.props["path"] = "https://www.bilibili.com/video/BVold/"
        await b._on_mpv({"event": "file-loaded"})
        self.assertFalse(pending.done(), "a delayed file-loaded cancelled the new request")
        self.props["path"] = URL
        await b._on_mpv({"event": "start-file", "playlist_entry_id": 28})
        await b._on_mpv({"event": "file-loaded"})
        self.assertEqual(pending.result()["item_id"], self.uid)

    async def test_preserve_concurrent_edit_and_path_protection(self):
        b = self.b
        pending = await self.select_pending()
        self.props["media-title"] = "file:///C:/Users/User/private_clip.mkv"
        b.store.update(self.uid, title="自己命名")
        await b._on_mpv({"event": "file-loaded"})
        self.assertTrue(pending.done())
        await self.title(TITLE)
        b._history(force=True)
        self.assertEqual(b.store.get(self.uid)["title"], "自己命名")
        self.assertEqual(b.history.page()["items"][0]["title"], TITLE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
