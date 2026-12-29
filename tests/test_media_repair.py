"""Session-bound mpv recovery must not cross a replacement, room or trust boundary."""
import asyncio
from pathlib import Path
import sys
import tempfile
from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import now
from yqk.config import Config
from yqk.media_repair import DECODER, FAIL_NOTE, NETWORK, RETRY_NOTE, SOFT_FAIL, SOFT_NOTE, classify
from yqk.mpvipc import MpvError
from yqk.queue_store import make_item

PAGE = "https://www.youtube.com/watch?v=12345678901"
RAW = "https://cdn.invalid/other"


class Repair(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = Config({"plugins": "", "trusted_domains": "www.youtube.com"})
        b = self.b = Bridge("yiqikan-desktop-test", cfg, data_dir=temp.name)
        b.entry, b.pos, b.frame_ready = 7, 12., True
        b._share_source = (7, RAW, PAGE)
        b.m.update({"path": RAW, "vid": 1, "pause": False, "duration": 99.})
        self.props = {"playlist-pos": 0, "playlist/0/id": 7, "path": RAW, "pause": False,
                      "hwdec-current": "d3d11va-copy", "eof-reached": True}
        b.mpv.get = AsyncMock(side_effect=self.props.get)
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 8})
        b.mpv.set = AsyncMock(return_value=True)
        b.hold_open = AsyncMock()
        b.toast = Mock()
        self.r = b.repair
        self.r.loaded_file({"target": PAGE})
        self.r.hint(NETWORK)

    def test_redacted_signals(self):
        self.assertEqual(classify({"prefix": "vd", "text": "Failed to create D3D11 decoder"}), DECODER)
        for message in ("HTTP error 403", "connection reset", "input/output error", "http error 503"):
            self.assertEqual(classify({"prefix": "curl", "text": message + RAW}), NETWORK)
        for message in ("requires authentication", "offline", "region restricted", None):
            self.assertIsNone(classify({"prefix": "ffmpeg", "text": message}))
        self.assertIsNone(classify({"prefix": "chat", "text": "HTTP error 403"}))

    async def test_original_page_once_no_signed_url_and_keep_sleep(self):
        b, r = self.b, self.r
        b.sleep_timer.entry = b.entry
        self.assertTrue(await r.terminal())
        b.toast.assert_called_with("info", RETRY_NOTE)
        self.assertEqual(b.mpv.command.await_args.args, ("loadfile", PAGE, "replace"))
        self.assertEqual(b.loading["resume_after_probe"], 12.)
        self.assertEqual(b.sleep_timer.entry, 8)
        self.assertFalse(b.loading["keep"])
        self.assertNotIn(RAW, str(b.mpv.command.await_args))
        b.entry, b.loading = 8, None
        r.start()
        self.props["playlist/0/id"] = 8
        r.loaded_file({"target": PAGE})
        r.hint(NETWORK)
        self.assertTrue(await r.terminal())
        self.assertTrue(await r.terminal())
        self.assertEqual(b.mpv.command.await_count, 1)
        b.toast.assert_called_with("warn", FAIL_NOTE)
        self.assertEqual(b.toast.call_count, 2)
        b.entry = 9
        r.start()
        self.assertFalse(r.retried)

    async def test_natural_eof_and_unconfirmed_source_do_not_reopen(self):
        self.b.pos = 98
        self.assertFalse(await self.r.terminal())
        self.b.pos = 21
        self.r.start()
        self.r.loaded_file(None)
        self.r.hint(NETWORK)
        self.assertFalse(await self.r.terminal())
        self.b.mpv.command.assert_not_awaited()

    async def test_replaced_or_concurrent_native_action(self):
        for key, value in (("playlist/0/id", 10), ("path", "another"), ("eof-reached", False)):
            with self.subTest(key=key):
                before = self.props[key]
                self.props[key] = value
                self.assertFalse(await self.r.terminal())
                self.props[key] = before
        self.b.mpv.command.assert_not_awaited()

    async def test_late_native_lookup_does_not_replace_a_new_decision(self):
        b, r = self.b, self.r
        for update in ("seek", "cancel", "new-open", "room", "trust", "same-page"):
            with self.subTest(update=update):
                b._seek_started, b.loading = None, None
                b.plugins.clear()
                b.trusted = lambda source: True
                r.start()
                r.loaded_file({"target": PAGE})
                r.hint(NETWORK)
                waiting, release = asyncio.Event(), asyncio.Event()

                async def native_reply(name):
                    if name == "path":
                        waiting.set()
                        await release.wait()
                    return self.props.get(name)

                b.mpv.get.side_effect = native_reply
                job = asyncio.create_task(r.terminal())
                await asyncio.wait_for(waiting.wait(), 2)
                if update == "seek":
                    b._seek_started = now()
                elif update == "cancel":
                    r.cancelled = True
                elif update == "new-open":
                    b.loading = {"entry": 99}
                elif update == "room":
                    b.plugins["sync"] = Mock(_room_session="another")
                elif update == "trust":
                    b.trusted = lambda source: False
                else:
                    r.end(False)
                    r.start()
                    r.loaded_file({"target": PAGE})
                release.set()
                self.assertFalse(await job)
                b.mpv.command.assert_not_awaited()

    async def test_broken_native_pipe_is_not_authority_to_retry(self):
        self.b.mpv.get.side_effect = BrokenPipeError(RAW)
        self.assertFalse(await self.r.terminal())
        self.b.toast.assert_not_called()
        self.b.mpv.command.assert_not_awaited()

    async def test_loading_shortlink_seek_quality_stop_and_live_win(self):
        b = self.b
        for obj, key, value in ((b, "loading", {"entry": 9}), (b, "_short_open", True),
                                (b, "pending_trust", True), (b, "_seek_started", now()),
                                (b, "_removed_entries", {7}), (b._quality, "active", 1),
                                (b.live_window, "live", True), (self.r, "cancelled", True)):
            with self.subTest(key=key):
                previous = getattr(obj, key)
                setattr(obj, key, value)
                self.assertFalse(await self.r.terminal())
                setattr(obj, key, previous)
        b.mpv.command.assert_not_awaited()

    async def test_revoked_trust_and_missing_row(self):
        b = self.b
        b.trusted = lambda source: False
        self.assertFalse(await self.r.terminal())
        b.trusted = lambda source: True
        self.r.item_id = b.item_id = make_item({"input": PAGE})["id"]
        self.assertFalse(await self.r.terminal())
        b.mpv.command.assert_not_awaited()

    async def test_retry_command_failure_is_sanitized(self):
        b = self.b
        b.sys = Mock()
        b.mpv.command.side_effect = MpvError("error", RAW)
        with self.assertNoLogs("yqk.bridge", level="ERROR"):
            self.assertTrue(await self.r.terminal())
        b.sys.assert_called_once_with(FAIL_NOTE, "error", toast=FAIL_NOTE)
        b.toast.assert_called_once_with("info", RETRY_NOTE)
        self.assertIsNone(b.loading)

    async def test_paused_native_failure_cannot_start_playback(self):
        self.props.update({"idle-active": True, "playlist-pos": -1, "playlist-count": 1})
        self.b.m["pause"] = True
        self.assertFalse(await self.r.terminal(ended=True))
        self.b.mpv.command.assert_not_awaited()

    async def test_redirect_keeps_one_attempt_and_discards_stale_media(self):
        b, r = self.b, self.r
        self.assertTrue(await r.terminal())
        b.entry = 8
        r.start()
        r.end(True)
        b._redirects[8] = b.entry = 9
        r.start()
        self.assertTrue(r.resuming and r.retried)
        r.loaded_file({"target": PAGE})
        r.end(False)
        self.assertIsNone(r.target)
        self.assertIsNone(r.loaded)

    async def test_retry_failed_before_first_frame_warns_only_once(self):
        b, r = self.b, self.r
        b.frame_ready = False
        r.retried = True
        self.assertTrue(await r.terminal())
        self.assertTrue(await r.terminal())
        b.toast.assert_called_once_with("warn", FAIL_NOTE)
        b.mpv.command.assert_not_awaited()

    async def test_buffering_uses_one_attempt_only_with_error_evidence(self):
        b, r = self.b, self.r
        b.m["paused-for-cache"] = True
        self.props["eof-reached"] = False
        r.network_error = False
        r.dry = now() - 20
        await r.tick()
        b.mpv.command.assert_not_awaited()
        b.m["pause"] = True
        r.hint(NETWORK)
        await r.tick()
        b.mpv.command.assert_not_awaited()
        b.m["pause"] = False
        r.dry = now() - 20
        await r.tick()
        self.assertEqual(b.mpv.command.await_count, 1)

    async def test_active_hardware_no_frame_one_in_place_fallback(self):
        b, r = self.b, self.r
        b.frame_ready = False
        self.props["eof-reached"] = False
        r.loaded = now() - 8
        await r.tick()
        b.mpv.command.assert_awaited_once_with("set_property", "file-local-options/hwdec", "no", timeout=.8)
        b.toast.assert_called_once_with("info", SOFT_NOTE)
        r.loaded = now() - 8
        await r.tick()
        self.assertEqual(b.mpv.command.await_count, 1)
        self.assertEqual(b.playback_tools.decoder, "auto-safe")
        self.assertFalse(Path(b.playback_tools.config).exists())

    async def test_simultaneous_frame_checks_change_the_decoder_once(self):
        b, r = self.b, self.r
        b.frame_ready = False
        r.loaded = now() - 8
        self.props["eof-reached"] = False
        await asyncio.gather(r.tick(), r.tick(), r.tick())
        b.mpv.command.assert_awaited_once()
        b.toast.assert_called_once_with("info", SOFT_NOTE)

    async def test_decoder_probe_may_outlive_the_stall(self):
        b, r = self.b, self.r
        b.frame_ready = False
        r.loaded = now() - 8
        self.props["eof-reached"] = False

        def recovered(name):
            if name == "hwdec-current":
                b.frame_ready = True
            return self.props.get(name)

        b.mpv.get.side_effect = recovered
        await r.tick()
        b.mpv.command.assert_not_awaited()
        b.toast.assert_not_called()

    async def test_not_hardware_or_paused_or_prebuffered(self):
        b, r = self.b, self.r
        b.frame_ready = False
        self.props.update({"eof-reached": False, "hwdec-current": "no"})
        r.loaded = now() - 12
        await r.tick()
        self.props["hwdec-current"] = "d3d11va"
        for prop, value in (("pause", True), ("vid", False), ("paused-for-cache", True)):
            previous = b.m.get(prop)
            b.m[prop] = value
            await r.tick()
            b.m[prop] = previous
        b.mpv.command.assert_not_awaited()

    async def test_failed_open_preserves_waiter_and_rejects_stale_native_playlist(self):
        b, r = self.b, self.r
        pending = asyncio.get_running_loop().create_future()
        b.loading = {"future": pending, "deadline": now() + 12, "entry": 7, "target": PAGE,
                     "replaced": (), "repair_options": ("start=3.000",)}
        self.props.update({"idle-active": True, "playlist-pos": -1, "playlist-count": 1})
        self.assertFalse(await r.terminal(ended=True))
        r.hint(DECODER)
        self.props["playlist/0/id"] = 8
        self.assertFalse(await r.terminal(ended=True))
        self.props["playlist/0/id"] = 7
        self.assertTrue(await r.terminal(ended=True))
        b.mpv.command.assert_awaited_once_with("loadfile", PAGE, "replace", -1, "start=3.000,hwdec=no")
        self.assertIs(b.loading["future"], pending)
        self.assertFalse(pending.done())
        self.assertEqual(b.loading["entry"], 8)
        self.assertFalse(await r.terminal(ended=True))

    async def test_damaged_native_ack_cannot_become_a_replacement_entry(self):
        b, r = self.b, self.r
        self.props.update({"idle-active": True, "playlist-pos": -1, "playlist-count": 1})
        b._load_failed = AsyncMock()
        for invalid in (None, {}, {"playlist_entry_id": []}, {"playlist_entry_id": True}):
            with self.subTest(ack=invalid):
                r.start()
                r.hint(DECODER)
                b.loading = {"future": asyncio.get_running_loop().create_future(),
                             "deadline": now() + 10, "entry": 7, "target": PAGE, "replaced": ()}
                b.mpv.command.return_value = invalid
                b._load_failed.reset_mock()
                self.assertTrue(await r.terminal(ended=True))
                b._load_failed.assert_awaited_once_with("LOAD_FAILED", SOFT_FAIL)
                self.assertIsNone(r.replacement)
                b.mpv.set.assert_not_awaited()

    async def test_native_playlist_query_cancelled_before_software_retry(self):
        b, r = self.b, self.r
        pending = asyncio.get_running_loop().create_future()
        b.loading = {"future": pending, "deadline": now() + 12, "entry": 7, "target": PAGE, "replaced": ()}
        self.props.update({"idle-active": True, "playlist-pos": -1, "playlist-count": 1})

        def cancel(name):
            if name == "playlist/0/id":
                pending.cancel()
            return self.props.get(name)

        r.hint(DECODER)
        b.mpv.get.side_effect = cancel
        self.assertFalse(await r.terminal(ended=True))
        b.mpv.command.assert_not_awaited()

    async def test_recheck_page_permission_after_startup_probe(self):
        b, r = self.b, self.r
        r.start()
        r.hint(DECODER)
        b.loading = {"future": asyncio.get_running_loop().create_future(), "deadline": now() + 12,
                     "entry": 7, "target": PAGE, "replaced": ()}
        self.props.update({"idle-active": True, "playlist-pos": -1, "playlist-count": 1})

        def revoke(name):
            if name == "playlist/0/id":
                b.trusted = lambda source: False
            return self.props.get(name)

        b.mpv.get.side_effect = revoke
        self.assertFalse(await r.terminal(ended=True))
        b.mpv.command.assert_not_awaited()

    async def test_room_recovery_has_no_shared_seek_or_local_open(self):
        b, r = self.b, self.r
        sync = Mock(_room_session="same", current=8, rs={"paused": False}, _load_room_target=AsyncMock())
        sync.owns_playback.return_value = sync._on_current.return_value = sync._can_recover.return_value = True
        sync._room_live.return_value = False
        sync._current_item.return_value = item = {"kind": "url", "uri": PAGE}
        sync.loading = {"entry": 10}
        b.plugins["sync"] = sync
        self.assertFalse(await r.terminal())
        r.start()
        r.loaded_file(None)
        r.hint(NETWORK)
        sync._room_session = "new"
        self.assertFalse(await r.terminal())
        sync._room_session = "same"
        b.sleep_timer.entry = 7
        self.assertTrue(await r.terminal())
        self.assertEqual(b.sleep_timer.entry, 10)
        sync._load_room_target.assert_awaited_once_with(item, PAGE, force_software=False)
        b.mpv.command.assert_not_awaited()
        sync._send_ctl.assert_not_called()


if __name__ == "__main__":
    main()
