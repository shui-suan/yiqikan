"""Race, scope and privacy checks for personal desktop EOF transitions."""
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge, IN_MPV
from yqk.common import BridgeError
from yqk.config import Config
from yqk.control import ControlServer
from yqk.queue_store import make_item

DESKTOP = "entry:desktop"


class AutoNextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        b = self.b = Bridge("yiqikan-desktop-eof", Config({"filename_privacy": "hash"}), data_dir=root.name)
        b.control = ControlServer(b)
        b.control.sessions = [SimpleNamespace(desktop=local, topics={"playback"}, event=Mock())
                              for local in (True, True, False)]
        self.timer = b.auto_next
        self.addCleanup(self.timer.cancel, False)
        self.addCleanup(b.sleep_timer.close)
        b.queue = asyncio.Queue()
        self.paths = [Path(root.name) / ("private-%d.mkv" % i) for i in range(3)]
        for video in self.paths:
            video.write_bytes(b"clip")
        self.ids = b.store.add([make_item({"input": str(p)}) for p in self.paths])["ids"]
        b.entry, b.item_id, b.frame_ready = 17, self.ids[0], True
        b.m.update(path=str(self.paths[0]), pause=True, duration=40, **{"eof-reached": True})
        self.native = {"playlist-pos": 0, "playlist/0/id": 17, "path": b.m["path"],
                       "seeking": False, "eof-reached": True}
        b.mpv.get = AsyncMock(side_effect=self.native.get)
        b.mpv.command = AsyncMock()
        b._history, b.play = Mock(), AsyncMock(return_value={"status": "loaded"})
        self.t = 100.
        clock = patch("yqk.sleep_timer.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)

    def state(self):
        return self.b.playback_state(local_names=True).get("ending_next")

    async def fail(self, code, args, origin=DESKTOP):
        with self.assertRaises(BridgeError) as exc:
            await self.b.command("control.auto_next", args, origin)
        self.assertEqual(exc.exception.code, code)

    async def test_both_views_and_extension_redaction(self):
        await self.b._on_eof()
        self.t += 1.25
        self.b._push_playback()
        panel, player, extension = [s.event.call_args.args[1] for s in self.b.control.sessions]
        self.assertEqual(panel, player)
        self.assertEqual(panel["ending_next"], dict(id=self.ids[1], title="private-1.mkv",
                                                   remaining_ms=2750, total_ms=4000))
        self.assertNotIn("private-", str(extension))
        self.assertNotIn(str(self.paths[1].parent), str(panel))
        self.assertNotIn("private-", str(self.b.playback_state()))
        self.t += 3
        self.assertEqual(self.state()["remaining_ms"], 0)

    async def test_cancel_invalidates_even_already_posted_callback_on_same_entry(self):
        b = self.b
        await b._on_eof()
        token = self.timer.token
        b.post(self.timer._expire, token)
        await b.command("control.auto_next", {"op": "cancel", "entry": 17}, DESKTOP)
        self.assertIsNone(self.state())
        await b._on_eof()
        _, callback, args = await b.queue.get()
        await callback(*args)
        b.play.assert_not_awaited()
        self.assertIsNotNone(self.state())
        await self.timer._expire(self.timer.token)
        b.play.assert_awaited_once()
        self.assertEqual(b.play.await_args.args[0]["id"], self.ids[1])
        self.assertEqual(b.play.await_args.kwargs["selected"], str(self.paths[1]))
        self.assertIsNone(self.state())

    async def test_invalid_and_duplicate_operations_do_not_advance(self):
        b = self.b
        await b._on_eof()
        args = {"op": "now", "entry": 17}
        await self.fail("FORBIDDEN", args, "entry:browser")
        await self.fail("STALE_MEDIA", dict(args, entry=16))
        for bad in ({}, dict(args, entry=True), dict(args, op="replace"), dict(args, id=self.ids[2])):
            await self.fail("BAD_REQUEST", bad)
        token = self.timer.token
        await b.command("control.auto_next", args, DESKTOP)
        await self.timer._expire(token)
        await self.fail("STALE_MEDIA", args)
        b.play.assert_awaited_once()

    async def test_queue_reorder_and_late_removal_do_not_switch_target(self):
        b = self.b
        await b._on_eof()
        b.store.move(self.ids[2], 1)
        b._queue_changed()
        self.assertIsNone(self.state())
        await b._on_eof()
        self.assertEqual(self.state()["id"], self.ids[2])
        b.store.remove(self.ids[2])  # changed by a second process before the next tick
        await self.fail("STALE_MEDIA", {"op": "now", "entry": 17})
        self.assertIsNone(self.state())
        b.play.assert_not_awaited()

    async def test_native_seek_or_replacement_beats_late_timer(self):
        for key, value in (("path", "changed"), ("playlist/0/id", 18), ("seeking", True),
                           ("eof-reached", False)):
            with patch.dict(self.native, {key: value}):
                await self.b._on_eof()
                await self.timer._expire(self.timer.token)
                self.assertIsNone(self.state())
                self.b.play.assert_not_awaited()

    async def test_user_transport_and_preference_changes(self):
        b = self.b
        for kind, payload in (("control.pause", {}), ("control.seek", {"pos": 5}),
                              ("control.play", {}), ("control.toggle_pause", {}),
                              ("desktop.preferences", {"end": "stay"})):
            await b._on_eof()
            self.assertIsNotNone(self.state())
            token = self.timer.token
            await b.command(kind, payload, DESKTOP)
            await self.timer._expire(token)
            self.assertIsNone(self.state())
            b.play.assert_not_awaited()
        await b._on_eof()
        self.assertIsNone(self.state())

    async def test_active_sleep_route_room_and_last_item(self):
        b = self.b
        await b._on_eof(stopping=True)
        self.assertIsNone(self.state())
        await b._on_eof()
        await b.command("sleep.set", {"mode": "countdown", "seconds": 50, "fade_seconds": 0}, DESKTOP)
        self.assertIsNone(self.state())
        await b._on_eof()
        self.assertIsNone(self.state())
        await b.command("sleep.cancel", {}, DESKTOP)
        b._spire = SimpleNamespace(phase="watching")
        await b._on_eof()
        self.assertIsNone(self.state())
        b._spire = None
        await b._on_eof()
        b.plugins["sync"] = SimpleNamespace(owns_playback=lambda: False, on_call=AsyncMock())
        await b.command("plugin.call", {"plugin_id": "sync", "action": "room.join"}, DESKTOP)
        self.assertIsNone(self.state())
        b.plugins["sync"].owns_playback = lambda: True
        await b._on_eof()
        self.assertIsNone(self.state())
        b.plugins.clear()
        b.item_id = self.ids[-1]
        await b._on_eof()
        self.assertIsNone(self.state())
        b.play.assert_not_awaited()

    async def test_disconnect_during_countdown_vs_legacy_eof(self):
        b = self.b
        await b._on_eof()
        b.control.sessions.pop(0)
        self.timer.refresh()
        self.assertIsNotNone(self.state())
        b.control.sessions.pop(0)
        await self.timer._expire(self.timer.token)
        b.play.assert_not_awaited()
        self.assertIsNone(self.state())
        await b._on_eof()
        b.play.assert_awaited_once()
        self.assertEqual(b.play.await_args.args[1], IN_MPV)

    async def test_native_stop_and_seek_cancel(self):
        b = self.b
        for event in ("seek", "start-file", "end-file"):
            await b._on_eof()
            self.assertIsNotNone(self.state())
            with patch.object(b, "_on_end_file", AsyncMock()):
                await b._on_mpv({"event": event, "reason": "stop", "playlist_entry_id": 17})
            self.assertIsNone(self.state())
            b.item_id, b.frame_ready = self.ids[0], True
        b.play.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
