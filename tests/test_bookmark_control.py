"""The desktop may address only the verified current playback, never room seek."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.mpvipc import MpvError

LOCAL = "entry:desktop"


class BookmarksControl(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.play("https://www.bilibili.com/video/BV1xx411c7mD/?p=2")

    def play(self, path, entry=11, privacy="raw"):
        self.b = b = Bridge("yiqikan-desktop-test", Config(dict(filename_privacy=privacy,
                                                              watch_history="no")), data_dir=str(self.root))
        b.entry, b.frame_ready = entry, True
        b.m.update({"path": path, "duration": 120, "media-title": "旅途 第2集"})
        b._share_source = (entry, path, path)
        self.native = {"playlist-pos": 0, "playlist/0/id": entry, "path": path,
                       "time-pos": 9.125, "seekable": True}
        b.mpv.get = AsyncMock(side_effect=self.native.get)
        b.mpv.command, b.emit_entry = AsyncMock(), Mock()
        b.pos = 3.1

    async def request(self, action, **params):
        return await self.b.command("bookmark." + action, {"entry": self.b.entry, **params}, LOCAL)

    async def rejected(self, action, code=None, **params):
        with self.assertRaises(BridgeError) as exc:
            await self.request(action, **params)
        if code:
            self.assertEqual(exc.exception.code, code)
        self.b.mpv.command.assert_not_called()

    async def test_desktop_only_no_unbound_targets(self):
        for origin in ("entry:mpv", "entry:browser", "plugin:sync", ""):
            with self.assertRaises(BridgeError) as exc:
                await self.b.command("bookmark.list", {"entry": 11}, origin)
            self.assertEqual(exc.exception.code, "FORBIDDEN")
        for field in ("scope", "room_session", "target", "path", "uri", "title", "key"):
            await self.rejected("add", "BAD_REQUEST", **{field: "room"})
        for entry in (10, True, None, 11.0, "11"):
            await self.rejected("add", "STALE_MEDIA", entry=entry)
        self.b.mpv.path = "personal"
        await self.rejected("list", "FORBIDDEN")
        self.assertFalse((self.root / "bookmarks.json").exists())

    async def test_alignment_and_substitution_require_the_desktop(self):
        sync = self.b.plugins["sync"] = Mock()
        sync.on_call = AsyncMock(return_value={"local": True})
        for action in ("source_offset", "substitute", "room.source_offset", "room.substitute"):
            payload = {"plugin_id": "sync", "action": action, "args": {}}
            for origin in ("entry:mpv", "entry:browser", "plugin:sync", ""):
                with self.assertRaises(BridgeError) as exc:
                    await self.b.command("plugin.call", payload, origin)
                self.assertEqual(exc.exception.code, "FORBIDDEN")
            await self.b.command("plugin.call", payload, LOCAL)
        self.assertEqual(sync.on_call.await_count, 4)

    async def test_notes_require_explicit_boolean_and_substitute_hides_name(self):
        self.play(str(self.root / "private-directory" / "SecretEpisode.mkv"))
        self.b.mark_substitute(self.b.entry, self.b.m["path"])
        self.assertTrue(self.b.is_substitute())
        self.assertNotIn("SecretEpisode", self.b.playback_state()["title"])
        await self.request("add", note="回头看这里")
        await self.request("add", note="https://example.invalid/watch?ticket=PrivateToken")
        for invalid in ("false", "true", 1, 0, None, {}, []):
            await self.rejected("export", "BAD_REQUEST", include_notes=invalid)
        await self.rejected("list", "BAD_REQUEST", include_notes=True)
        plain = await self.request("export")
        self.assertEqual(plain, await self.request("export", include_notes=False))
        self.assertNotIn("回头看这里", plain["markdown"])
        rich = await self.request("export", include_notes=True)
        self.assertIn("回头看这里", rich["markdown"])
        for value in ("PrivateToken", "SecretEpisode", "private-directory"):
            self.assertNotIn(value, rich["markdown"])
        self.b.entry += 1
        self.assertFalse(self.b.is_substitute())

    async def test_native_switch_or_loading_rejects_delayed_click(self):
        b = self.b
        self.native["playlist/0/id"] += 1
        await self.rejected("add", "STALE_MEDIA")
        self.native["playlist/0/id"] = 11
        self.native["path"] += "2"
        await self.rejected("add", "STALE_MEDIA")
        self.native["path"] = b.m["path"]
        b.loading = {"entry": 12}
        await self.rejected("add", "STALE_MEDIA")
        b.loading = None
        b._short_open = object()
        await self.rejected("add", "STALE_MEDIA")
        b._short_open = None
        b.live_window.live = True
        for action in ("list", "export", "add"):
            await self.rejected(action, "LIVE_STREAM")
        b.live_window.live = False
        b.m["duration"] = None
        await self.rejected("add", "PLAYER_UNAVAILABLE")
        self.assertFalse((self.root / "bookmarks.json").exists())

    async def test_verified_time_and_visibility_of_changes(self):
        b = self.b
        first = await self.request("add", note="惊喜", highlight=True)
        self.assertEqual(first["entry"], 11)
        item = first["item"]
        self.assertEqual(item["pos"], 9.125)
        b.emit_entry.assert_called_once_with("bookmark.updated", {"entry": 11})
        self.assertNotIn("惊喜", json.dumps(b.snapshot(), ensure_ascii=False))
        self.assertFalse(b.history.enabled)
        saved = (self.root / "bookmarks.json").read_text("utf8")
        for private in ["bilibili", "BV1xx411c7mD", "旅途"]:
            self.assertNotIn(private, saved)
        md = (await self.request("export"))["markdown"]
        self.assertIn("旅途", md)
        self.assertIn("高能", md)
        self.assertNotIn("惊喜", md)
        # Reopen from another instance via a normalized URL. Different P is a different clip.
        self.play("https://www.bilibili.com/video/BV1xx411c7mD/?p=3", 12)
        self.assertEqual((await self.request("list"))["items"], [])
        for action in ("jump", "remove"):
            await self.rejected(action, id=item["id"])
        self.play("https://www.bilibili.com/video/BV1xx411c7mD/?p=2&token=DontShare", 13)
        self.b.m["media-title"] = "旅途 DontShare"
        self.assertNotIn("DontShare", (await self.request("export"))["markdown"])
        self.assertEqual((await self.request("list"))["items"], [item])
        self.assertEqual((await self.request("remove", id=item["id"]))["items"], [])
        await self.rejected("jump", id=item["id"])

    async def test_hidden_names_signed_addresses_and_paths_never_reach_ticket(self):
        for mode in ["raw", "hash"]:
            self.play(str(self.root / "SecretParent" / "SecretClip.mkv"), privacy=mode)
            await self.request("add", pos=(10 if mode == "raw" else 12))
            receipt = json.dumps(await self.request("export"), ensure_ascii=False)
            self.assertNotIn("SecretParent", receipt)
            self.assertEqual("SecretClip" in receipt, mode == "raw")
        self.play("https://host.example/a.mkv?auth=PrivateToken")
        await self.request("add")
        self.assertNotIn("PrivateToken", (self.root / "bookmarks.json").read_text("utf-8"))
        for label in ["片名 PrivateToken", "PrivateToken", r"D:\PrivateToken\video.mp4",
                      "https://a.invalid/x?auth=PrivateToken", "//host.invalid/PrivateToken"]:
            self.b.m["media-title"] = label
            self.assertNotIn("PrivateToken", (await self.request("export"))["markdown"])

    async def test_unconfirmed_other_site_cannot_replace_or_disable_current_bookmarks(self):
        b = self.b
        b.trusted = Mock(return_value=False)
        with self.assertRaises(BridgeError) as failed:
            await b.command("open", {"input": "https://unknown.example/other"}, LOCAL)
        self.assertEqual(failed.exception.code, "UNTRUSTED_DOMAIN")
        pending = b.pending_trust
        self.assertIsNotNone(pending)
        item = (await self.request("add"))["item"]
        self.assertEqual((await self.request("list"))["items"], [item])
        self.assertIs(b.pending_trust, pending)
        b.mpv.command.assert_not_called()
        self.play("https://unknown.example/other", 12)
        self.assertEqual((await self.request("list"))["items"], [])

    async def test_fractional_end_checks_raw_and_saved_positions(self):
        self.b.m["duration"] = 10.0002
        await self.rejected("add", "BAD_REQUEST", pos=10.0003)
        await self.rejected("add", "BAD_REQUEST", pos=10.0002)
        self.b.m["duration"] = 10.001
        await self.rejected("add", "BAD_REQUEST", pos=10.0008)
        self.assertFalse(self.b.emit_entry.called)

    async def test_point_validation(self):
        for point in (True, {}, "5", None, float("nan"), -1, 120, 10**450):
            await self.rejected("add", pos=point)
        for bad in (None, True, float("nan"), -1, 120):
            self.native["time-pos"] = bad
            await self.rejected("add")
        self.assertEqual([], (await self.request("list"))["items"])
        for note in [None, True, "X" * 300]:
            await self.rejected("add", note=note, pos=42)
        self.assertFalse(self.b.emit_entry.called)

    async def test_clip_rejects_stale_bounds_and_nonboolean_loop(self):
        for bad in (None, False, "26", [], float("nan"), 11, 12, 12.099, 120.1):
            await self.rejected("add", "BAD_REQUEST", pos=12, end_pos=bad)
        await self.rejected("add", "BAD_REQUEST", end_pos=26)
        plain = (await self.request("add", pos=10))["item"]
        await self.rejected("jump", "BAD_REQUEST", id=plain["id"], loop=True)
        clip = (await self.request("add", pos=12, end_pos=120))["item"]
        self.assertEqual(clip["end_pos"], 120)
        for bad in (1, "true", None, {}):
            await self.rejected("jump", "BAD_REQUEST", id=clip["id"], loop=bad)
        self.b.m["duration"] = 40
        await self.rejected("jump", "BAD_REQUEST", id=clip["id"], loop=True)
        self.b.m["duration"] = 120
        self.b._native_entry_matches = AsyncMock(side_effect=[True, False])
        await self.rejected("jump", "STALE_MEDIA", id=clip["id"], loop=True)

    async def test_clip_replay_and_private_only_while_following(self):
        clip = (await self.request("add", pos=.2, end_pos=.3))["item"]
        b = self.b
        result = await self.request("jump", id=clip["id"], loop=True)
        self.assertEqual(result, dict(entry=11, pos=.2, end_pos=.3, loop=True))
        self.assertEqual([a.args for a in b.mpv.command.await_args_list], [
            ("set_property", "file-local-options/ab-loop-a", .2),
            ("set_property", "file-local-options/ab-loop-b", .3),
            ("seek", .2, "absolute+exact")])
        await b.playback_tools.clear_loop()
        b.mpv.command.reset_mock()
        sync = b.plugins["sync"] = Mock()
        sync.owns_playback.return_value = sync.can_jump_privately.return_value = True
        sync.stay_private = AsyncMock()
        result = await self.request("jump", id=clip["id"], loop=True)
        self.assertEqual(result, dict(entry=11, pos=.2, loop=False))
        sync.stay_private.assert_awaited_once()
        b.mpv.command.assert_awaited_once_with("seek", .2, "absolute+exact", timeout=1.5)
        self.assertIsNone(b.playback_tools.loop_entry)

    async def test_local_only_seek_and_no_overshoot(self):
        item = (await self.request("add", pos=33.333))["item"]
        args = {"id": item["id"]}
        self.native["seekable"] = False
        await self.rejected("jump", "NOT_SEEKABLE", **args)
        self.native["seekable"] = True
        self.b.m["duration"] = 11
        await self.rejected("jump", "BAD_REQUEST", **args)
        self.b.m["duration"] = 120
        await self.rejected("jump", "BAD_REQUEST", scope="room", **args)
        # Even a current owner may not broadcast a timestamp to the room.
        self.b._owned = Mock(return_value=True)
        await self.rejected("jump", "STALE_ROOM", **args)
        self.b._owned.return_value = False
        self.b._native_entry_matches = AsyncMock(side_effect=[True, False])
        await self.rejected("jump", "STALE_MEDIA", **args)
        self.b._native_entry_matches = AsyncMock(return_value=True)
        await self.request("jump", **args)
        self.b.mpv.command.assert_awaited_once_with("seek", 33.333, "absolute+exact", timeout=1.5)
        self.b.mpv.command.side_effect = MpvError("unavailable", "seek")
        with self.assertRaises(BridgeError) as error:
            await self.request("jump", **args)
        self.assertEqual(error.exception.code, "PLAYER_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
