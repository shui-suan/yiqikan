"""Lifecycle of a personal open while media events and other writers race it."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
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

    def at_eof(self):
        b = self.b
        b.entry, b.frame_ready, b.pos = 28, True, 499.96
        b.m.update({"pause": True, "eof-reached": True})
        self.props.update({"playlist-pos": 0, "playlist/0/id": b.entry, "time-pos": b.pos,
                           "pause": True, "eof-reached": True, "seeking": False})
        return b

    async def test_keep_open_play_restarts_without_reloading_or_changing_queue(self):
        b = self.at_eof()
        before = b.store.load()
        for command in ("control.toggle_pause", "control.play"):
            b.mpv.command.reset_mock()
            await b.command(command, {}, "entry:desktop")
            self.assertEqual(b.mpv.command.await_args_list, [
                call("seek", 0, "absolute+exact"), call("set_property", "pause", False)])
        self.assertEqual(before, b.store.load())
        self.assertIsNone(b.item_id)  # also works for a direct open outside the playlist

    async def test_play_does_not_clobber_seek_while_eof_event_is_stale(self):
        b = self.at_eof()
        await b.command("control.seek", {"pos": 12}, "entry:desktop")
        for seeking, eof in ((True, True), (False, False)):
            self.props.update({"seeking": seeking, "eof-reached": eof, "time-pos": 12})
            b.mpv.command.reset_mock()
            await b.command("control.play", {}, "entry:desktop")
            b.mpv.command.assert_awaited_once_with("set_property", "pause", False)

    async def test_play_on_previous_eof_cannot_rewind_an_autoplay_replacement(self):
        b = self.at_eof()
        for loading, native in (({"entry": 29}, 28), (None, 29)):
            b.loading = loading
            self.props["playlist/0/id"] = native
            with self.assertRaises(BridgeError) as err:
                await b.command("control.toggle_pause", {}, "entry:desktop")
            self.assertEqual(err.exception.code, "STALE_MEDIA")
        b.mpv.command.assert_not_awaited()

    async def test_eof_pause_live_and_room_controls_do_not_rewind(self):
        b = self.at_eof()
        await b.command("control.pause", {}, "entry:desktop")
        b.mpv.command.assert_awaited_once_with("set_property", "pause", True)
        b.mpv.command.reset_mock()
        b.live_window.live = True
        await b.command("control.toggle_pause", {}, "entry:desktop")
        b.mpv.command.assert_awaited_once_with("cycle", "pause")
        b.live_window.live = False
        b.mpv.command.reset_mock()
        sync = Mock(plugin_id="sync", on_intercept_command=AsyncMock(return_value=True))
        b.plugins["sync"] = sync
        self.assertEqual(await b.command("control.play", {"scope": "room"}, "entry:desktop"),
                         {"handled_by": "sync"})
        sync.on_intercept_command.side_effect = BridgeError("NO_CONTROL", "无控制权")
        with self.assertRaises(BridgeError):
            await b.command("control.toggle_pause", {"scope": "room"}, "entry:desktop")
        b.mpv.command.assert_not_awaited()

    async def test_identical_pending_open_shares_load_but_not_cancellation(self):
        b = self.b
        async def play(**kw):
            return await b.command("open", dict(input=URL, **kw), "entry:desktop")

        first, second, third = await play(), await play(), await play()
        second.cancel()
        self.assertFalse(first.done())
        self.assertEqual(sum(c.args[0] == "loadfile" for c in b.mpv.command.await_args_list), 1)
        await b._on_mpv({"event": "start-file", "playlist_entry_id": 28})
        await b._on_mpv({"event": "file-loaded"})
        self.assertEqual(await first, await third)
        await play(start_pos=5)
        await play(start_pos=10)
        await play(start_pos=10, add_to_queue=False)
        self.assertEqual(sum(c.args[0] == "loadfile" for c in b.mpv.command.await_args_list), 4)

    async def test_no_extractor_keeps_trust_and_direct_playback(self):
        b = self.b
        b.sys = Mock()
        with patch.dict(os.environ, YQK_DESKTOP_YTDLP="missing"):
            for uri, code in ((URL, "MISSING_YTDLP"), ("https://www.youtube.com/watch?v=123", "MISSING_YTDLP"),
                              ("https://live.bilibili.com/1", "MISSING_YTDLP"),
                              ("https://untrusted.invalid/video", "UNTRUSTED_DOMAIN")):
                with self.assertRaises(BridgeError) as caught:
                    await b.command("open", dict(input=uri), "entry:desktop")
                self.assertEqual(caught.exception.code, code)
                if code == "MISSING_YTDLP":
                    self.assertIn("Setup.cmd", caught.exception.message)
            b.mpv.command.assert_not_called()
            for path in ("stream.m3u8?sig=abc", "movie.mkv", "raw"):
                url = "https://www.bilibili.com/" + path
                future = await b.command("open", dict(input=url), "entry:desktop")
                self.assertEqual(b.loading["target"], url)
                await b._on_mpv({"event": "start-file", "playlist_entry_id": 28})
                await b._on_mpv({"event": "end-file", "reason": "error", "playlist_entry_id": 28,
                                 "file_error": "unrecognized file format"})
                self.assertEqual((await future).code, "MISSING_YTDLP" if path == "raw" else "LOAD_FAILED")

    async def test_repeat_next_skips_unresolved_episode_without_watching_it(self):
        b = self.b
        urls = [URL.replace("p=2", "p=3"), URL.replace("p=2", "p=4")]
        ids = b.store.add([make_item({"input": u}) for u in urls])["ids"]
        b.item_id = self.uid
        third = await b._step(1, origin="entry:desktop")
        fourth = await b._step(1, origin="entry:desktop")
        self.assertTrue(third.done() and not fourth.done())
        self.assertEqual(b.loading["item"]["id"], ids[1])
        self.assertEqual([c.args[1] for c in b.mpv.command.await_args_list if c.args[0] == "loadfile"], urls)
        self.assertFalse(b.store.get(ids[0]).get("played"))

    async def test_cached_open_commits_only_on_confirmed_frame(self):
        b = self.b
        b.mpv.path = "yiqikan-desktop-local"
        self.props.update({"user-data/yiqikan-cache-hit": 28, "video-params/w": 640})
        pending = await self.select_pending()
        await b._on_mpv({"event": "file-loaded"})
        self.assertFalse(pending.done())
        self.assertIsNone(b.item_id)
        await b._on_mpv({"event": "playback-restart"})
        self.assertEqual((await pending)["item_id"], self.uid)

    async def test_cache_wait_times_out_once_preserving_original_deadline_and_position(self):
        b = self.b
        b.mpv.path = "yiqikan-desktop-local"
        self.props.update({"user-data/yiqikan-cache-hit": 28, "playlist-pos": 0, "playlist/0/id": 28})
        b.store.update(self.uid, start_pos=11)
        pending = await self.select_pending()
        deadline = b.loading["deadline"]
        await b._on_mpv({"event": "file-loaded"})
        b.mpv.command.return_value = {"playlist_entry_id": 29}
        b.loading["watch"].wait_until -= 6
        await b._on_tick()
        self.assertFalse(pending.done())
        self.assertEqual(b.loading["deadline"], deadline)
        await b._on_mpv({"event": "playback-restart"})   # late from 28
        self.assertFalse(pending.done())
        opened = [c.args for c in b.mpv.command.await_args_list if c.args[0] == "loadfile"]
        self.assertEqual(len(opened), 2)
        self.assertIn("yiqikan-watch-cache", opened[0][-1])
        self.assertEqual(opened[1], ("loadfile", URL, "replace", -1, "start=11.000"))
        await b._on_mpv({"event": "start-file", "playlist_entry_id": 29})
        await b._on_mpv({"event": "file-loaded"})
        self.assertEqual((await pending)["item_id"], self.uid)

    async def test_cached_open_cannot_retry_after_native_replacement(self):
        b = self.b
        b.queue = asyncio.Queue()
        b.mpv.path = "yiqikan-desktop-local"
        self.props.update({"user-data/yiqikan-cache-hit": 28, "playlist-pos": 0, "playlist/0/id": 29})
        pending = await self.select_pending()
        await b._on_mpv({"event": "file-loaded"})
        await b._on_mpv({"event": "property-change", "name": "eof-reached", "data": True})
        self.assertEqual(pending.result().code, "LOAD_FAILED")
        self.assertEqual(sum(c.args[0] == "loadfile" for c in b.mpv.command.await_args_list), 1)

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
