"""Player lifecycle and privacy checks independent of optional installed players."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.mpvipc import MpvError, MpvIpc
from yqk.player_adapter import ExternalAdapter, capabilities


class PlayerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.movie = self.root / "private.mkv"
        self.movie.touch()
        self.native = AsyncMock()
        self.p = ExternalAdapter("yiqikan-desktop-test", "vlc", lambda: self.native)
        self.events = []
        self.p.on_event = self.events.append
        self.ready = dict(loaded=True, position=.1, duration=40, paused=False,
                          volume=75, muted=False, rate=1., ended=False)
        self.native.status.return_value = self.ready

    async def open(self):
        await self.p._start_player()
        result = await self.p.command("loadfile", str(self.movie), "replace")
        self.assertEqual(result["playlist_entry_id"], 1)
        self.assertIsNone(await self.p.get("path"))

    async def test_mpc_delayed_playlist_is_neither_playable_nor_a_different_file(self):
        from yqk.remote_players import _Mpc
        p = _Mpc("mpc")
        p._send = AsyncMock()
        p._target = "film"
        p._update(0x50000001, "2")
        p._update(0x50000003, "private|120")
        pending = await p.status()
        self.assertFalse(pending["changed"] or pending["loaded"] or pending["duration"])
        p._update(0x50000006, "film|0")
        self.assertTrue((await p.status())["loaded"])
        p._update(0x50000006, "other|0")
        self.assertTrue((await p.status())["changed"])

    async def test_native_scrub_is_local_and_only_fires_on_change(self):
        await self.open()
        await self.p._sample()
        self.native.status.return_value = dict(self.ready, paused=True)
        await self.p._sample()
        self.events.clear()
        self.native.status.return_value = dict(self.ready, paused=True, position=12)
        await self.p._sample()
        await self.p._sample()
        self.assertEqual(self.p.confirmed_position, 12)
        self.assertEqual(self.events, [dict(event="paused-scrub", playlist_entry_id=1)])
        self.native.status.return_value = dict(self.ready, position=13)
        await self.p._sample()
        self.assertEqual(len(self.events), 1)

    async def test_capability_boundary(self):
        cfg = Config({"plugins": "sync,hall,danmaku"})
        b = Bridge("yiqikan-desktop-test", cfg, data_dir=str(self.root))
        self.assertIsInstance(b.mpv, MpvIpc)
        self.assertTrue(all(b.snapshot()["player"]["capabilities"].values()))
        self.assertTrue(b.capabilities["audio_devices"])
        for name in ("vlc", "mpc-hc", "mpc-be"):
            self.assertTrue(capabilities(name)["next_episode"])
            self.assertFalse(capabilities(name)["audio_devices"])
            self.assertEqual(capabilities(name)["audio_tracks"], name != "vlc")
            self.assertEqual(capabilities(name)["audio_delay"], name == "vlc")
            self.assertTrue(capabilities(name)["subtitles"])
            self.assertEqual(capabilities(name)["sub_delay"], name == "vlc")
            self.assertFalse(capabilities(name)["secondary_subtitle"])
            self.assertFalse(capabilities(name)["online_video"])
            self.assertFalse(capabilities(name)["track_preferences"])
            self.assertFalse(capabilities(name)["subtitle_encoding"])
            self.assertFalse(capabilities(name)["video_color"])
            self.assertTrue(capabilities(name)["source_offset"])
        b = Bridge(self.p.path, cfg, data_dir=str(self.root), adapter=self.p)
        self.assertEqual(list(b._available_plugins()), ["sync"])
        # The diary belongs to the desktop bridge, independently of the media engine.
        expected = dict(capabilities("vlc"), diary=True, diary_recap=True, diary_reunion=True,
                        diary_revisit=True)
        self.assertEqual(b.snapshot()["player"], {"engine": "vlc", "capabilities": expected})
        self.assertTrue((await b.command("diary.list", {}, "entry:desktop"))["enabled"])
        with self.assertRaises(BridgeError) as rejected:
            await b.command("diary.list", {}, "entry:browser")
        self.assertEqual(rejected.exception.code, "FORBIDDEN")
        plain = Bridge("external-mpv", cfg, data_dir=str(self.root))
        self.assertNotIn("diary", plain.snapshot()["player"]["capabilities"])
        for op in ("diary.recap", "diary.reunion", "diary.poster", "diary.revisit"):
            for owner, origin in ((b, "entry:browser"), (plain, "entry:desktop")):
                with self.assertRaises(BridgeError) as err:
                    await owner.command(op, {}, origin)
                self.assertEqual(err.exception.code, "FORBIDDEN")
        with self.assertRaises(BridgeError) as rejected:
            await plain.command("diary.list", {}, "entry:desktop")
        self.assertEqual(rejected.exception.code, "FORBIDDEN")
        self.assertNotIn(str(self.root), json.dumps(b.snapshot()))
        for kind in ("control.quality", "control.live_edge", "control.audio_tracks", "control.audio_devices",
                     "control.track_preferences", "control.subtitle_file", "control.brightness", "playback.preview"):
            with self.assertRaises(BridgeError) as err:
                await b.command(kind, {}, "entry:desktop")
            self.assertEqual(err.exception.code, "PLAYER_UNSUPPORTED")
        with self.assertRaises(BridgeError):
            await b.play({"kind": "url", "uri": "https://b23.tv/secret"}, "entry:desktop")
        self.assertIsNone(b._short_open)
        result = await b.command("sleep.set", {"mode": "countdown", "seconds": 60}, "entry:desktop")
        self.assertEqual(result["fade_seconds"], 0)
        b.sleep_timer.close()

    async def test_confirm_load_once_and_attach_only_selected_media(self):
        await self.p.set("start", "5.350")
        await self.open()
        await self.p.set("volume", 33)
        await self.p.set("mute", True)
        self.native.status.return_value = dict(self.ready, loaded=False)
        await self.p._sample()
        self.assertEqual([e["event"] for e in self.events], ["start-file"])
        self.native.status.return_value = self.ready
        await self.p._sample()
        self.native.set_paused.assert_awaited_once_with(True)
        self.native.seek.assert_awaited_once_with(5.35)
        self.native.set_volume.assert_awaited_once_with(33)
        self.native.set_muted.assert_awaited_once_with(True)
        self.assertEqual(await self.p.get("time-pos"), 5.35)
        self.assertEqual(await self.p.get("playlist/0/id"), 1)
        await self.p._sample()
        self.assertEqual(sum(e["event"] == "file-loaded" for e in self.events), 1)
        self.native.status.return_value = {"changed": True, "path": "secret"}
        await self.p._sample()
        self.assertEqual(self.events[-1]["reason"], "stop")
        self.assertIsNone(await self.p.get("path"))
        self.assertNotIn("secret", repr(self.events))

    async def test_external_audio_only_on_verified_media(self):
        await self.open()
        self.assertIsNone(await self.p.get("audio-delay"))
        self.native.audio_delay.assert_not_called()
        await self.p._sample()
        self.native.audio_delay.return_value = .05
        self.assertTrue(await self.p.set("audio-delay", .05))
        self.assertEqual(await self.p.get("audio-delay"), .05)
        self.assertFalse(await self.p.set("file-local-options/aid", 2))
        self.native.audio_tracks.assert_not_called()
        self.p.engine = "mpc-hc"
        self.native.audio_tracks.return_value = [dict(id=1, selected=True), dict(id=2, selected=False)]
        self.assertEqual(len(await self.p.command("get_property", "track-list")), 2)
        self.assertEqual(await self.p.get("aid"), 1)
        self.assertTrue(await self.p.set("file-local-options/aid", 2))
        self.assertEqual(await self.p.get("aid"), 2)
        await self.p.command("stop")
        self.assertIsNone(await self.p.get("aid"))
        self.assertFalse(await self.p.set("file-local-options/aid", 1))
        self.assertFalse(await self.p.set("audio-delay", .05))

    async def test_external_subtitle_selection_is_private_and_bound_to_item(self):
        await self.open()
        with self.assertRaises(MpvError):
            await self.p.command("companion_subtitles", 1, None, None, None)
        self.native.subtitle_tracks.assert_not_called()
        await self.p._sample()
        b = Bridge(self.p.path, Config({}), data_dir=str(self.root), adapter=self.p)
        b.entry = 1
        b.m.update(path=str(self.movie), duration=40.)
        selected, delay = 0, 0.

        async def subtitles(target=None, value=None):
            nonlocal selected, delay
            if target is not None:
                selected = target
            if value is not None:
                delay = value
            return [dict(id=i, type="sub", selected=i == selected, title="private", lang="eng")
                    for i in (1, 2)], delay

        self.native.subtitle_tracks.side_effect = subtitles
        async def request(kind="subtitle", **payload):
            return await b.command("control." + kind, payload, "entry:desktop")

        with self.assertRaises(BridgeError):
            await b.command("control.subtitles", {}, "entry:browser-ext")
        for payload in (dict(entry=2, id=1), dict(entry=1, id=True), dict(entry=1, path="x.srt"),
                        dict(entry=1, encoding="gbk", id=1), dict(entry=1, visible=1)):
            with self.assertRaises(BridgeError):
                await request(**payload)
        self.native.subtitle_tracks.assert_not_called()
        data = await request("subtitles")
        self.assertFalse(data["visible"] or data["can_delay"])
        self.assertNotIn("private", json.dumps(data))
        with self.assertRaises(BridgeError):
            await request(entry=1, id=3)
        data = await request(entry=1, id=2)
        self.assertTrue(data["visible"] and data["can_delay"] and data["tracks"][1]["selected"])
        self.assertEqual((await request(entry=1, step=-.125))["delay"], -.125)
        self.assertEqual((await request(entry=1, reset=True))["delay"], 0)
        with self.assertRaises(BridgeError):
            await request(entry=1, delay=True)
        data = await request(entry=1, visible=False)
        self.assertFalse(data["visible"] or data["can_delay"])
        self.assertTrue(data["tracks"][1]["selected"])
        self.assertEqual(selected, 0)
        self.assertTrue((await request(entry=1, visible=True))["visible"])
        self.assertEqual(selected, 2)
        await request(entry=1, visible=False)
        await self.p.command("loadfile", str(self.movie), "replace")
        await self.p._sample()
        b.entry = 2
        data = await request("subtitles")
        self.assertFalse(any(row["selected"] for row in data["tracks"]))
        with self.assertRaises(MpvError):
            await self.p.command("companion_subtitles", 1, 2, None, None)
        self.assertEqual(selected, 0)
        self.p.engine = "mpc-hc"
        b.capabilities = capabilities("mpc-hc")
        self.assertFalse((await request(entry=2, id=2))["can_delay"])
        with self.assertRaises(BridgeError) as err:
            await request(entry=2, delay=.25)
        self.assertEqual(err.exception.code, "PLAYER_UNSUPPORTED")

    async def test_replacement_and_late_state(self):
        await self.open()
        await self.p.command("loadfile", str(self.movie), "replace", -1, "start=8.500")
        self.assertEqual(self.events[1], dict(event="end-file", reason="stop", playlist_entry_id=1))
        await self.p._sample()
        self.native.seek.assert_awaited_once_with(8.5)
        self.assertEqual(await self.p.get("playlist/0/id"), 2)
        await self.p.command("stop")
        await self.p._sample()
        self.assertIsNone(await self.p.get("time-pos"))
        self.assertFalse(await self.p.get("seekable"))

    async def test_no_arbitrary_command_or_network_media(self):
        await self.open()
        await self.p._sample()
        for op in (("loadfile", "https://example.com/private.mkv"), ("loadfile", "--config-dir=bad"),
                   ("loadfile", str(self.root / "missing.mp4")), ("run", "bad"), ("seek", float("inf"))):
            with self.assertRaises(MpvError) as err:
                await self.p.command(*op)
            self.assertNotIn("private", str(err.exception))
        self.native.load.assert_awaited_once()
        self.assertFalse(await self.p.set("script-opts", "anything"))
        self.assertEqual(await self.p.get("path"), str(self.movie))

    async def test_no_start_leak_and_replay(self):
        await self.p.set("start", "24")
        with self.assertRaises(MpvError):
            await self.p.command("loadfile", "https://example.org/video", "replace")
        await self.open()
        await self.p._sample()
        self.native.seek.assert_not_awaited()
        self.native.status.return_value = dict(self.ready, ended=True)
        await self.p._sample()
        self.assertTrue(await self.p.get("eof-reached"))
        await self.p.command("cycle", "pause")
        self.native.status.return_value = self.ready
        await self.p._sample()
        self.assertEqual(self.native.load.await_count, 2)
        self.assertFalse(await self.p.get("eof-reached"))
        self.assertFalse(await self.p.get("pause"))

    async def test_native_error_and_reopen(self):
        await self.p.connect()
        try:
            await self.p.command("loadfile", str(self.movie), "replace")
            self.native.status.side_effect = OSError("private file")
            for _ in range(45):
                if self.p._remote is None:
                    break
                await asyncio.sleep(.04)
            self.assertIsNone(self.p._remote)
            self.assertNotIn("private file", str(self.events))
            self.native.status.side_effect = None
            await self.p.command("loadfile", str(self.movie), "replace")
            self.assertEqual(self.native.start.await_count, 2)
        finally:
            await self.p.shutdown()
        self.assertEqual(self.native.close.await_count, 2)


if __name__ == "__main__":
    unittest.main()
