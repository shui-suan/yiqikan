"""Privacy and stale-media boundaries for local track controls."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'yiqikan'))
from yqk import subtitles
from yqk.bridge import Bridge
from yqk.common import MAX_LINE, BridgeError
from yqk.control import answer, frame
from yqk.mpvipc import MpvError


class Tracks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tracks = [
            dict(type="video", id=3),
            dict(type="audio", id=1, lang="jpn", codec="aac", title="Secret", path="C:/Secrets/clip"),
            dict(type="audio", id=2, lang="https://secret", codec="a" * 17,
                 **{"external-filename": "private-file", "metadata": {"Secret": "Bearer xyz"}}),
            dict(type="sub", id=1, lang="zho", codec="srt"),
            dict(type="sub", id=2, lang="en", codec="ass"),
        ]
        self.state = {"aid": 1, "sid": 1, "secondary-sid": 2, "track-list": self.tracks, "sub-delay": 0.}
        self.writes = []

        async def command(action, key, *args):
            if action == "get_property":
                return self.state.get(key)
            self.assertEqual(action, "set_property")
            self.writes.append((key, args[0]))
            self.state[key.removeprefix("file-local-options/")] = args[0]

        self.mpv = SimpleNamespace(path="yiqikan-desktop-test", get=AsyncMock(side_effect=self.state.get),
                                   command=AsyncMock(side_effect=command))
        self.b = SimpleNamespace(mpv=self.mpv, engine="mpv", m={"path": "movie"}, entry=17, loading=None,
                                 _short_open=None, _native_entry_matches=AsyncMock(return_value=True),
                                 _overlays={"danmaku": subtitles.Overlay("private.ass", 2, True, None, True)})

    async def call(self, kind, **payload):
        return await Bridge.command(self.b, "control." + kind, payload, "entry:desktop")

    async def rejected(self, code, kind, **payload):
        with self.assertRaises(BridgeError) as raised:
            await self.call(kind, **payload)
        self.assertEqual(raised.exception.code, code)

    async def test_audio_redacts_and_filters(self):
        self.tracks.extend([{}, None, "bad", dict(type="audio", id=True), dict(type="audio", id=0)])
        state = await self.call("audio_tracks")
        self.assertEqual(state, {"entry": 17, "tracks": [
            dict(id=1, selected=True, language="jpn", codec="aac"),
            dict(id=2, selected=False, language="", codec="")]})
        self.state["aid"] = True
        self.assertFalse(any(t["selected"] for t in (await self.call("audio_tracks"))["tracks"]))
        state = await self.call("audio_track", entry=17, id=2)
        self.assertTrue(state["tracks"][1]["selected"])
        self.assertEqual(self.writes, [("file-local-options/aid", 2)])

    async def test_audio_output_is_bounded(self):
        self.tracks += [dict(type="audio", id=i, lang="q" * 16, codec="q" * 16) for i in range(3, 500)]
        state = await self.call("audio_tracks")
        self.assertEqual(len(state["tracks"]), 128)
        self.assertLess(len(json.dumps(state)), 16384)
        state = await self.call("audio_track", entry=17, id=499)
        self.assertEqual(len(state["tracks"]), 128)
        self.assertEqual([t["id"] for t in state["tracks"] if t["selected"]], [499])

    async def test_desktop_only_original_names_and_opt_out(self):
        self.b._local_names = True
        self.b._overlays.clear()
        root = Path.cwd() / "private-dir"
        original, copy = root / "片名.繁中.srt", root / "yqk-sub-copy" / "caption.srt"
        other = root / "Subtitles" / "片名.日本語.ASS"
        self.b._caption_files = {
            1: subtitles.subtitle_encoding.Caption(str(original), str(copy), "Big5", "auto")
        }
        for item, path in zip(self.tracks[3:], (copy, other)):
            item.update(external=True, title="not a name", **{"external-filename": str(path)})
        self.tracks[2].update(external=True, **{"external-filename": str(root / "配音 2.FLAC")})
        audio = await self.call("audio_tracks")
        subs = await self.call("subtitles")
        self.assertEqual([t.get("local_title") for t in audio["tracks"]], [None, "配音 2.FLAC"])
        self.assertEqual([t["local_title"] for t in subs["tracks"]], [original.name, other.name])
        self.assertTrue(subs["tracks"][1]["secondary"])
        self.assertNotIn("local_title", str(self.tracks))
        for marker in ("private-dir", "caption.srt", "not a name", "Subtitles", "Bearer"):
            self.assertNotIn(marker, str((audio, subs)))
        for origin in ("plugin:sync", "entry:browser-ext", "entry:panel"):
            for kind in ("audio_tracks", "subtitles"):
                with self.assertRaises(BridgeError):
                    await Bridge.command(self.b, "control." + kind, {}, origin)
        self.b._local_names = False
        for kind in ("audio_tracks", "subtitles"):
            self.assertNotIn("local_title", str(await self.call(kind)))
        self.b._local_names, self.b.engine = True, "mpc-hc"
        self.b.capabilities = {"audio_tracks": True}
        self.assertNotIn("local_title", str(await self.call("audio_tracks")))

    async def test_no_untrusted_or_stale_filename_in_labels(self):
        self.b._local_names = True
        root = Path.cwd() / "private-dir"
        for item, kind, ext in ((self.tracks[1], "audio_tracks", ".mp3"), (self.tracks[3], "subtitles", ".srt")):
            item["title"] = "fake" + ext
            item["external-filename"] = str(root / ("private" + ext))
            self.assertNotIn("local_title", str(await self.call(kind)))  # embedded
            item["external"] = True
            for name in ("https://example.org/file?token=x", "file:///private", "//host/share/private",
                         r"\\server\share\private", r"\\?\C:\private", "private", str(root / ".." / "private"),
                         str(root / "bad:ads"), str(root / "bad\nname"), str(root / "bad\u202ename")):
                with self.subTest(kind=kind, name=name):
                    item["external-filename"] = name + ext
                    self.assertNotIn("local_title", str(await self.call(kind)))
        sub = self.tracks[3]
        sub["external-filename"] = str(root / "yqk-sub-other" / "caption.srt")
        self.b._caption_files = {1: subtitles.subtitle_encoding.Caption(
            str(root / "old.srt"), str(root / "yqk-sub-before" / "caption.srt"), "Big5", "auto")}
        self.assertNotIn("local_title", str(await self.call("subtitles")))

    async def test_long_utf8_labels_fit_one_frame_and_keep_active_tracks(self):
        self.b._local_names = True
        self.b._overlays.clear()
        self.state.update({"sid": 129, "secondary-sid": 130, "aid": 130})
        for kind, action, ext in (("sub", "subtitles", ".srt"), ("audio", "audio_tracks", ".wav")):
            self.tracks[:] = [
                dict(id=i, type=kind, lang="z" * 16, codec="x" * 16, external=True,
                     **{"external-filename": str(Path.cwd() / ("集" * 245 + str(i) + ext))})
                for i in range(1, 131)]
            result = await self.call(action)
            rows = result["tracks"]
            self.assertEqual(len(rows), 128)
            self.assertLess(len(frame(answer("request", result))), MAX_LINE)
            self.assertTrue(any("local_title" not in row for row in rows))
            for row in rows:
                if row["selected"] or row.get("secondary"):
                    self.assertEqual(row["local_title"], "集" * 245 + str(row["id"]) + ext)
            self.assertEqual({row["id"] for row in rows if row["selected"] or row.get("secondary")},
                             {129, 130} if kind == "sub" else {130})

    async def test_audio_selection_and_origin(self):
        for origin in ("entry:panel", "plugin:sync", "entry:other"):
            with self.assertRaises(BridgeError) as e:
                await Bridge.command(self.b, "control.audio_track", {"entry": 17, "id": 2}, origin)
            self.assertEqual(e.exception.code, "FORBIDDEN")
        for invalid in (True, False, None, 0, -1, 3, 2., "1", [], {}):
            await self.rejected("BAD_REQUEST", "audio_track", entry=17, id=invalid)
        await self.rejected("BAD_REQUEST", "audio_track", entry=17, id=2, scope="room")
        await self.rejected("BAD_REQUEST", "audio_tracks", input="url")
        await self.rejected("STALE_MEDIA", "audio_track", id=2)
        self.mpv.path = "other"
        await self.rejected("FORBIDDEN", "audio_tracks")
        self.assertFalse(self.writes)

    async def test_old_track_ids_during_native_switch(self):
        for action, extra in (("audio_track", {"id": 1}), ("subtitle", {"step": .1})):
            await self.rejected("STALE_MEDIA", action, entry=16, **extra)
            self.b._native_entry_matches.return_value = False
            await self.rejected("STALE_MEDIA", action, entry=17, **extra)
        self.assertFalse(self.writes)
        self.b._native_entry_matches.side_effect = [True, False]
        await self.rejected("STALE_MEDIA", "audio_track", entry=17, id=2)
        self.b._short_open = {"entry": 17}
        await self.rejected("PLAYER_UNAVAILABLE", "audio_tracks")

    async def test_unavailable_audio_and_ipc_failure(self):
        self.mpv.command.side_effect = None
        self.mpv.command.return_value = None
        await self.rejected("AUDIO_FAILED", "audio_tracks")
        self.mpv.command.return_value = self.tracks
        await self.rejected("AUDIO_FAILED", "audio_track", entry=17, id=2)
        self.mpv.command.side_effect = MpvError("private token")
        await self.rejected("AUDIO_FAILED", "audio_tracks")
        self.b._native_entry_matches.side_effect = asyncio.TimeoutError()
        await self.rejected("SUBTITLE_FAILED", "subtitles")
        self.assertFalse(self.writes)

    async def test_desktop_only_track_mutations(self):
        for action, payload in [("control.secondary_subtitle", {"entry": 17, "id": None}),
                                ("control.audio_file", {"path": "private.mka"})]:
            for origin in ("entry:panel", "entry:browser-ext", "plugin:sync"):
                with self.assertRaises(BridgeError):
                    await Bridge.command(self.b, action, payload, origin)
            self.mpv.path = "other"
            with self.assertRaises(BridgeError):
                await Bridge.command(self.b, action, payload, "entry:desktop")
            self.mpv.path = "yiqikan-desktop-test"
            self.b.engine = "vlc"
            with self.assertRaises(BridgeError) as exc:
                await Bridge.command(self.b, action, payload, "entry:desktop")
            self.assertEqual(exc.exception.code, "PLAYER_UNSUPPORTED")
            self.b.engine = "mpv"
        self.mpv.command.assert_not_called()
        self.mpv.get.assert_not_called()

    async def test_audio_file_validation_and_stale_media(self):
        with TemporaryDirectory() as folder:
            f = Path(folder) / "private.WAV"
            f.write_bytes(b"fixture")
            unsupported = f.with_suffix(".m3u8")
            unsupported.write_bytes(b"playlist")
            for path in (None, 1, False, [], {}, "", str(f) + "\0", f.name, folder, str(unsupported),
                         str(f.with_suffix(".mp3")), "https://example.org/private.ac3", "file:///" + str(f),
                         r"\\server\share\private.opus", r"\\.\pipe\private.flac", str(f) + ":stream.mp3"):
                with self.subTest(path=path), self.assertRaises(BridgeError) as err:
                    await self.call("audio_file", path=path)
                self.assertNotIn("private", str(err.exception))
            await self.rejected("BAD_REQUEST", "audio_file", path=str(f), scope="room")
            await self.rejected("STALE_MEDIA", "audio_file", path=str(f), entry=16)
            self.mpv.command.assert_not_called()
            self.b._native_entry_matches.return_value = False
            await self.rejected("STALE_MEDIA", "audio_file", path=str(f))
            self.mpv.command.assert_called_once_with("get_property", "track-list")

    async def test_audio_file_confirmed_selection_and_privacy(self):
        old = self.mpv.command.side_effect
        loaded = []

        async def command(action, key, *args):
            if action == "audio-add":
                loaded.append(key)
                self.tracks.append(dict(type="audio", id=3, codec="flac", external=True, title="private",
                                        **{"external-filename": key, "metadata": {"private": key}}))
                return
            return await old(action, key, *args)

        self.mpv.command.side_effect = command
        with TemporaryDirectory() as folder, patch.object(subtitles.track_preferences, "remember") as remember:
            path = Path(folder) / "private 音轨.FLAC"
            path.write_bytes(b"fixture")
            self.b._native_entry_matches.side_effect = [True, False]
            await self.rejected("STALE_MEDIA", "audio_file", path=str(path))
            self.assertFalse(self.writes)
            self.b._native_entry_matches.side_effect = None
            state = await self.call("audio_file", entry=17, path=str(path))
            self.assertEqual(state["tracks"][-1], dict(id=3, selected=True, language="", codec="flac"))
            self.assertEqual(state, await self.call("audio_file", path=str(path)))
            self.assertEqual(state, await self.call("audio_tracks"))
            self.assertEqual(state, await self.call("audio_track", entry=17, id=3))
            self.assertEqual(len(loaded), 1)
            self.assertNotIn("private", str(state))
            self.assertNotIn(folder, str(state))
            remember.assert_not_called()

    async def test_audio_file_no_match_or_failed_ipc(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "private.mka"
            path.write_bytes(b"fixture")
            self.mpv.command.side_effect = [self.tracks, None, self.tracks]
            await self.rejected("AUDIO_FAILED", "audio_file", path=str(path))
            self.mpv.command.side_effect = [self.tracks, MpvError("private", str(path))]
            with self.assertRaises(BridgeError) as err:
                await self.call("audio_file", path=str(path))
            self.assertEqual(err.exception.code, "AUDIO_FAILED")
            self.assertNotIn("private", str(err.exception))
        self.assertFalse(self.writes)

    async def test_secondary_tracks_do_not_replace_danmaku_or_primary(self):
        self.state["secondary-sub-visibility"] = False
        state = await self.call("subtitles")
        self.assertTrue(state["secondary_blocked"])
        self.assertIsNone(state["secondary_id"])
        for value in (None, 1, 2):
            await self.rejected("SUBTITLE_BUSY", "secondary_subtitle", entry=17, id=value)
        self.assertFalse(self.writes)
        self.b._overlays.clear()
        self.state["secondary-sid"] = False
        await self.rejected("SUBTITLE_BUSY", "secondary_subtitle", entry=17, id=1)
        await self.rejected("STALE_MEDIA", "secondary_subtitle", entry=18, id=2)
        await self.rejected("BAD_REQUEST", "secondary_subtitle", entry=17, id=None, scope="room")
        await self.rejected("BAD_REQUEST", "secondary_subtitle", entry=17)
        for invalid in (True, False, "2", 2., 0, -1, 7, {}, []):
            await self.rejected("BAD_REQUEST", "secondary_subtitle", entry=17, id=invalid)
        self.b._native_entry_matches.return_value = False
        await self.rejected("STALE_MEDIA", "secondary_subtitle", entry=17, id=2)
        self.assertFalse(self.writes)
        self.b._native_entry_matches.return_value = True
        with patch.object(subtitles.track_preferences, "remember") as remember:
            state = await self.call("secondary_subtitle", entry=17, id=2)
            remember.assert_awaited_once_with(self.b, "secondary", self.tracks[4], original=None, encoding="auto")
            self.assertEqual(state["secondary_id"], 2)
            self.assertFalse(state["secondary_blocked"])
            self.assertTrue(state["tracks"][0]["selected"])
            self.assertTrue(state["tracks"][1]["secondary"])
            self.assertTrue(self.state["secondary-sub-visibility"])
            await self.rejected("SUBTITLE_BUSY", "subtitle", entry=17, id=2)
            for override in (None, "strip"):
                self.state["secondary-sub-ass-override"] = override
                with self.assertRaises(BridgeError) as err:
                    await subtitles.attach(self.mpv, "overlay.ass", "danmaku")
                self.assertEqual(err.exception.code, "SUBTITLE_BUSY")
            state = await self.call("secondary_subtitle", entry=17, id=None)
            self.assertIsNone(state["secondary_id"])
            self.assertFalse(any(t["secondary"] for t in state["tracks"]))
            self.assertEqual(self.state["sid"], 1)
            self.assertEqual(remember.await_count, 2)
            remember.assert_awaited_with(self.b, "secondary", None, original=None, encoding="auto")

    async def test_secondary_track_bounds_and_player_confirmation(self):
        self.b._overlays.clear()
        self.tracks.extend(dict(type="sub", id=i) for i in range(3, 150))
        self.state.update({"sid": 148, "secondary-sid": 149})
        result = await self.call("subtitles")
        self.assertEqual(len(result["tracks"]), 128)
        self.assertEqual([t["id"] for t in result["tracks"] if t["secondary"]], [149])
        self.assertEqual([t["id"] for t in result["tracks"] if t["selected"]], [148])
        self.mpv.command.side_effect = [148, None, 149]
        await self.rejected("SUBTITLE_FAILED", "secondary_subtitle", entry=17, id=2)

    async def test_subtitle_steps_are_based_on_mpv_and_reset(self):
        self.state["sub-delay"] = -.25
        for step, target in [(.1, -.15), (.001, -.149), (-1, -1.149)]:
            result = await self.call("subtitle", entry=17, step=step)
            self.assertTrue(result["can_delay"])
            self.assertEqual(result["delay"], target)
            self.assertEqual(len(result["tracks"]), 1)
        self.assertEqual((await self.call("subtitle", entry=17, reset=True))["delay"], 0)
        self.assertEqual((await self.call("subtitle", entry=17, delay=.1))["delay"], .1)
        self.assertEqual({w[0] for w in self.writes}, {"file-local-options/sub-delay"})

    async def test_delay_fails_closed(self):
        for invalid in (True, False, 0, .0001, 1.1, float("inf"), float("nan"), 10**500, "1", None):
            await self.rejected("BAD_REQUEST", "subtitle", entry=17, step=invalid)
        await self.rejected("BAD_REQUEST", "subtitle", entry=17, reset=1)
        await self.rejected("BAD_REQUEST", "subtitle", entry=17, reset=True, step=.1)
        self.state["sub-delay"] = 30
        await self.rejected("BAD_REQUEST", "subtitle", entry=17, step=.1)
        self.state["sid"] = False
        await self.rejected("NO_SUBTITLE", "subtitle", entry=17, reset=True)
        self.assertFalse((await self.call("subtitles"))["can_delay"])
        self.assertFalse(self.writes)

    async def test_primary_overlay_fallback(self):
        self.state.update(sid=False, **{"secondary-sid": False, "sub-delay": .1})
        with self.assertRaises(BridgeError) as e:
            await subtitles.attach(self.mpv, "overlay.ass", "danmaku")
        self.assertEqual(e.exception.code, "SUBTITLE_BUSY")
        self.mpv.command.assert_not_called()
        self.state.update(sid=2, **{"sub-delay": 0.})
        self.b._overlays["danmaku"].secondary = False
        self.assertFalse((await self.call("subtitles"))["can_delay"])
        for extra in (dict(visible=False), dict(step=.1), dict(reset=True), dict(delay=.5), dict(id=1)):
            await self.rejected("SUBTITLE_BUSY", "subtitle", entry=17, **extra)
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
