"""Privacy and stale-media boundaries for local track controls."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'yiqikan'))
from yqk import subtitles
from yqk.bridge import Bridge
from yqk.common import BridgeError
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
        self.b = SimpleNamespace(mpv=self.mpv, m={"path": "movie"}, entry=17, loading=None,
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
