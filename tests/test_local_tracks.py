"""Local-only caption conversion and track recall, including negative cases."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import subtitle_encoding as encoding, subtitles, track_preferences as prefs
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.mpvipc import MpvError


class Encodings(unittest.TestCase):
    def test_decode_text_and_cleanup(self):
        with TemporaryDirectory() as directory:
            for codec, expected, cue in [
                    ("gbk", "GB18030", "中文字幕测试"), ("gb18030", "GB18030", "四字节𠀀"),
                    ("big5", "Big5", "繁體中文"), ("shift_jis", "Shift-JIS", "日本語字幕です"),
                    ("utf-16-le", "UTF-16LE", "你好"), ("utf-16-be", "UTF-16BE", "世界"),
                    ("utf-16", "UTF-16LE" if sys.byteorder == "little" else "UTF-16BE", "你好"),
                    ("utf-8-sig", "UTF-8", "UTF-8"), ("utf-8", "UTF-8", "🎞")]:
                text = "[00:01.50]" + cue + "\r\n"
                for ext in encoding.EXTENSIONS:
                    with self.subTest(codec=codec, ext=ext):
                        path = Path(directory) / ("保留原件" + ext.upper())
                        raw = text.encode(codec)
                        path.write_bytes(raw)
                        caption = encoding.prepare(str(path), "auto")
                        actual = Path(caption.path)
                        try:
                            self.assertEqual(caption.encoding, expected)
                            self.assertEqual(actual == path, expected == "UTF-8")
                            self.assertEqual(actual.read_bytes().decode("utf-8-sig"), text)
                        finally:
                            caption.close()
                        self.assertEqual(path.read_bytes(), raw)
                        if actual != path:
                            self.assertFalse(actual.parent.exists())

    def test_invalid_and_ambiguous(self):
        for raw in (b"", b"\0\0\0\0", b"\xff\xfe\x21", b"\xef\xbb\xbf\xfe", b"\n\n"):
            with self.assertRaises(ValueError):
                encoding.decode(raw)
        data = "繁體中文".encode("big5")
        self.assertEqual(encoding.decode(data)[1], "繁體中文")
        self.assertNotEqual(encoding.decode(data, "GBK")[1], "繁體中文")
        with self.assertRaises(BridgeError):
            encoding.decode(data, "arbitrary-codec")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "private.srt"
            with path.open("wb") as f:
                f.truncate(encoding.MAX_BYTES + 1)
            with self.assertRaises(BridgeError) as raised:
                encoding.prepare(str(path), "auto")
            self.assertNotIn(str(path), str(raised.exception))


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "season"
        self.root.mkdir()
        self.movie = self.root / "剧集 EP1.mkv"
        self.movie.write_bytes(b"video")
        self.subs = self.root / "Subs"
        self.subs.mkdir()

    def test_matching_and_bounds(self):
        nested = self.subs / "extra"
        nested.mkdir()
        for filename in ("剧集 EP10.srt", "剧集 EP1.5.srt", "剧集 EP1 - EP3.zh.srt",
                         "other.ass", "extra/剧集 EP1.vtt", "剧集 EP1.exe"):
            (self.subs / filename).write_bytes(b"skip")
        with (self.subs / "剧集 EP1.large.ass").open("wb") as f:
            f.truncate(encoding.MAX_BYTES + 1)
        expected = [(str(self.root / "剧集 EP1.srt"), ""),
                    (str(self.subs / "剧集 EP1.zh-Hans.SSA"), "zh-hans")]
        for path, _ in expected:
            Path(path).write_bytes(b"test")
        self.assertEqual(encoding.discover(str(self.movie)), expected)
        with patch.object(encoding, "_MAX_FILES", 1):
            self.assertEqual(encoding.discover(str(self.movie)), expected[:1])
        with patch.object(encoding, "MAX_ENTRIES", 1):
            self.assertEqual(encoding.discover(str(self.movie)), [])
        with patch.object(os, "scandir") as scan:
            for source in ("https://example.invalid/s.mkv", r"\\host\share\s.mkv", "relative.mkv"):
                self.assertEqual(encoding.discover(source), [])
            scan.assert_not_called()

    def test_subdirectory_link_and_swapped_file(self):
        foreign = self.root.parent / "elsewhere"
        foreign.mkdir()
        (foreign / "剧集 EP1.srt").write_bytes(b"skip")
        path = self.subs / "剧集 EP1.srt"
        path.write_bytes(b"test")
        self.assertEqual(encoding.discover(str(self.movie)), [(str(path), "")])
        path.unlink()
        self.subs.rmdir()
        try:
            self.subs.symlink_to(foreign, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(foreign), str(self.subs))
        with patch("builtins.open") as read:
            self.assertEqual(encoding.discover(str(self.movie)), [])
            with self.assertRaises(BridgeError):
                encoding.prepare_auto(str(path), "auto")
            read.assert_not_called()

    def test_native_pair_and_utf8_snapshot(self):
        pair = self.movie.with_suffix(".idx")
        pair.write_bytes(b"index")
        self.assertEqual(encoding.discover(str(self.movie)), [])
        pair.with_suffix(".sub").write_bytes(b"binary")
        self.assertEqual(encoding.discover(str(self.movie)), [(str(pair), "")])
        cap = encoding.prepare_auto(str(pair), "auto")
        try:
            self.assertEqual(Path(cap.path).with_suffix(".sub").read_bytes(), b"binary")
            self.assertFalse(cap.converted)
        finally:
            cap.close()
        srt = self.movie.with_suffix(".srt")
        srt.write_text("字幕", encoding="utf-8")
        cap = encoding.prepare_auto(str(srt), "auto")
        try:
            srt.write_bytes(b"#EXTM3U\nhttps://example.invalid/video")
            self.assertFalse(cap.converted)
            self.assertEqual(Path(cap.path).read_text(encoding="utf-8"), "字幕")
            with self.assertRaises(BridgeError):
                encoding.prepare_auto(str(srt), "auto")
        finally:
            cap.close()
        self.assertFalse(Path(cap.path).exists())


class Preferences(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / prefs.FILENAME
        self.b = Bridge("yiqikan-desktop-track-test", Config({}), data_dir=temp.name)
        self.b.entry = 33
        self.movie = str(self.root / "secret.mkv")
        self.b.m["path"] = self.movie
        self.b._share_source = (33, self.movie, self.movie)
        self.b._native_entry_matches = AsyncMock(return_value=True)
        self.audio = dict(type="audio", id=1, codec="aac", lang="jpn", title="SecretTitle")
        self.subtitle = dict(type="sub", id=2, codec="ass", lang="zho")

    async def call(self, origin="entry:desktop", **args):
        return await self.b.command("control.track_preferences", args, origin)

    def player(self):
        self.b.frame_ready = True
        other = dict(self.subtitle, id=3, lang="eng", title="PrivateTitle")
        state = {"track-list": [self.audio, self.subtitle, other], "aid": 1, "audio-delay": 0.,
                 "sid": 2, "secondary-sid": False, "sub-delay": 0., "secondary-sub-visibility": True}

        async def write(prop, value):
            state[prop.removeprefix("file-local-options/")] = value
            return True

        async def command(action, prop, *args):
            if action == "get_property":
                return state.get(prop)
            self.assertEqual(action, "set_property")
            await write(prop, *args)

        self.b.mpv.get = AsyncMock(side_effect=state.get)
        self.b.mpv.set = AsyncMock(side_effect=write)
        self.b.mpv.command = AsyncMock(side_effect=command)
        return state

    async def adjust(self, kind, **args):
        return await self.b.command("control." + kind, dict(entry=self.b.entry, **args), "entry:desktop")

    async def test_legacy_row_and_new_fields_are_strictly_validated(self):
        await prefs.remember(self.b, "audio", self.audio)
        await prefs.remember(self.b, "subtitle", self.subtitle, encoding="auto", visible=True, delay=.2)
        before = json.loads(self.file.read_text(encoding="utf-8"))
        old = before["items"][0]
        self.assertEqual(set(old), {"key", "audio", "subtitle"})
        self.assertTrue(prefs.valid_settings(before))
        self.player()
        await self.adjust("audio_delay", step=.05)
        await self.adjust("secondary_subtitle", id=3)
        text = self.file.read_text(encoding="utf-8")
        for private in ("secret", "privatetitle", "eng", "zho", "mkv"):
            self.assertNotIn(private, text.lower())
        data = json.loads(text)
        self.assertTrue(prefs.valid_settings(data))
        row, = data["items"]
        self.assertEqual({k: row[k] for k in old}, old)
        self.assertEqual(row["audio_delay"], .05)
        second = row["secondary"]
        self.assertEqual(set(second), {"id", "tag", "encoding"})
        for invalid in (10.001, -11, "0", False, None, float("inf"), float("nan"), 10**500, {}):
            self.assertFalse(prefs.valid_settings(dict(data, items=[dict(row, audio_delay=invalid)])))
        for invalid in (None, False, [], {}, dict(second, tag="path"), dict(second, path="secret"),
                        dict(second, id=True), dict(second, encoding=[]), dict(second, encoding="arbitrary")):
            self.assertFalse(prefs.valid_settings(dict(data, items=[dict(row, secondary=invalid)])))
        await self.adjust("audio_delay", reset=True)
        await self.adjust("secondary_subtitle", id=None)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), before)

    async def test_independent_choices_without_pinning_other_tracks(self):
        state = self.player()
        await self.adjust("audio_delay")
        self.assertFalse(self.file.exists())
        await self.adjust("audio_delay", step=-.1)
        self.b.mpv.set.assert_awaited_once_with("file-local-options/audio-delay", -.1)
        self.assertEqual(set((await prefs.read(self.b))[1]), {"key", "audio_delay"})
        await self.adjust("secondary_subtitle", id=3)
        self.assertEqual(set((await prefs.read(self.b))[1]), {"key", "audio_delay", "secondary"})
        state.update({"audio-delay": 0, "secondary-sid": False})
        self.b._share_source = (33, self.movie, str(self.root / "next.mkv"))
        await subtitles.restore(self.b)
        self.assertEqual(state["audio-delay"], 0)
        self.assertIs(state["secondary-sid"], False)
        self.b._share_source = (33, self.movie, self.movie)
        await subtitles.restore(self.b)
        self.assertEqual(state["audio-delay"], -.1)
        self.assertEqual(state["secondary-sid"], 3)
        await self.adjust("audio_delay", step=.1)
        self.assertEqual(set((await prefs.read(self.b))[1]), {"key", "secondary"})
        await self.adjust("secondary_subtitle", id=None)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["items"], [])

    async def test_secondary_requires_matching_identity_and_free_slot(self):
        state = self.player()
        await self.adjust("secondary_subtitle", id=3)
        original = state["track-list"][-1]
        state["track-list"][-1] = dict(original, lang="jpn")
        state["secondary-sid"] = False
        await subtitles.restore(self.b)
        self.assertIs(state["secondary-sid"], False)  # same ID, wrong stream
        state["track-list"].append(dict(original, id=4))
        state["secondary-sid"] = 3
        await subtitles.restore(self.b)
        self.assertEqual(state["secondary-sid"], 3)  # native second caption already in use
        self.b._overlays["danmaku"] = subtitles.Overlay("hidden.ass", 5, True, "strip", False)
        state["secondary-sid"] = False
        await subtitles.restore(self.b)
        self.assertIs(state["secondary-sid"], False)
        self.b._overlays.clear()
        state["sid"] = 4
        await subtitles.restore(self.b)
        self.assertIs(state["secondary-sid"], False)
        state["sid"] = False
        await subtitles.restore(self.b)
        self.assertEqual(state["secondary-sid"], 4)  # new ID, same stream, no primary
        self.assertIs(state["sid"], False)

    async def test_reject_unconfirmed_or_stale_changes_before_save(self):
        state = self.player()
        self.b.mpv.set = AsyncMock(return_value=True)
        with self.assertRaises(BridgeError) as err:
            await self.adjust("audio_delay", step=.1)
        self.assertEqual(err.exception.code, "PLAYER_UNAVAILABLE")
        self.assertFalse(self.file.exists())
        state = self.player()
        for kind, args in (("audio_delay", dict(step=.1)), ("secondary_subtitle", dict(id=3))):
            self.b._native_entry_matches = AsyncMock(
                side_effect=lambda *_: state["audio-delay"] == 0 and not state["secondary-sid"])
            with self.assertRaises(BridgeError) as err:
                await self.adjust(kind, **args)
            self.assertEqual(err.exception.code, "STALE_MEDIA")
            self.assertFalse(self.file.exists())
            state["audio-delay"] = 0

    async def test_opt_out_live_substitute_and_external_engine(self):
        state = self.player()
        await self.adjust("audio_delay", step=.1)
        await self.adjust("secondary_subtitle", id=3)
        saved = self.file.read_bytes()
        for mode in ("no_history", "live", "substitute", "vlc"):
            with self.subTest(mode=mode):
                self.b.history.enabled = mode != "no_history"
                self.b.live_window.live = mode == "live"
                self.b._substitute_entries.clear()
                if mode == "substitute":
                    self.b._substitute_entries.append(self.b.entry)
                state.update({"audio-delay": 0, "secondary-sid": False})
                if mode == "vlc":
                    self.b.engine = "vlc"
                await subtitles.restore(self.b)
                self.assertEqual(state["audio-delay"], 0)
                self.assertIs(state["secondary-sid"], False)
                await self.adjust("audio_delay", step=-.1)
                if mode == "vlc":
                    self.b.mpv.set.assert_awaited_with("audio-delay", -.1)
                else:
                    self.b.mpv.set.assert_awaited_with("file-local-options/audio-delay", -.1)
                    await self.adjust("secondary_subtitle", id=None)
                self.assertEqual(self.file.read_bytes(), saved)

    async def test_validation_and_access(self):
        self.assertEqual(await self.call(), {"audio": "", "subtitle": ""})
        for origin in ("entry:panel", "plugin:sync", "entry:browser-ext"):
            with self.assertRaises(BridgeError):
                await self.call(origin, audio="ja")
        for params in (dict(audio="ja", scope="room"), dict(clear=1), dict(audio=True), dict(subtitle=[]),
                       dict(subtitle="https://secret"), dict(subtitle="en", clear=True)):
            with self.assertRaises(BridgeError):
                await self.call(**params)
        self.b.mpv.path = "other"
        with self.assertRaises(BridgeError):
            await self.call(audio="zh")
        with self.assertRaises(BridgeError) as err:
            await self.b.command("control.subtitle", {"entry": 33, "id": 2, "encoding": "Big5"}, "entry:desktop")
        self.assertEqual(err.exception.code, "FORBIDDEN")
        self.assertFalse(self.file.exists())

    async def test_bounded_storage_and_private_identity(self):
        await self.call(audio="JPN")
        await self.call(subtitle="zh_Hant")
        self.assertEqual(await self.call(), {"audio": "jpn", "subtitle": "zh-hant"})
        with patch.object(prefs, "LIMIT", 2):
            for i in range(3):
                self.b._share_source = (33, self.movie, "https://example.org/private/%d?token=Secret" % i)
                await prefs.remember(self.b, "audio", self.audio)
            await prefs.remember(self.b, "subtitle", self.subtitle, original=str(self.root / "字幕.ass"),
                                 encoding="Big5", visible=False, delay=.2)
            data = self.file.read_text(encoding="utf-8")
            for text in ("secret", "字幕", "example.org", "token", ".mkv", "private"):
                self.assertNotIn(text, data.lower())
            obj = json.loads(data)
            self.assertTrue(prefs.valid_settings(obj))
            self.assertEqual(len(obj["items"]), 2)
            self.assertEqual(set(obj["items"][0]), {"key", "audio", "subtitle"})
            obj["items"][0]["subtitle"]["path"] = "secret"
            self.assertFalse(prefs.valid_settings(obj))
        await self.call(clear=True)
        self.assertEqual(await prefs.read(self.b), ({"audio": "jpn", "subtitle": "zh-hant"}, {}))

    async def test_future_storage_and_history_opt_out(self):
        self.b.history.enabled = False
        await prefs.remember(self.b, "audio", self.audio)
        self.assertFalse(self.file.exists())
        self.b.history.enabled = True
        self.b._substitute_entries.append(self.b.entry)
        await prefs.remember(self.b, "audio", self.audio)
        self.assertFalse(self.file.exists())
        self.b._substitute_entries.clear()
        data = b'{"v":42}'
        self.file.write_bytes(data)
        with self.assertRaises(BridgeError):
            await self.call(audio="ja")
        with self.assertLogs("yiqikan.tracks", level="WARNING"):
            await prefs.remember(self.b, "audio", self.audio)
        self.assertEqual(self.file.read_bytes(), data)

    async def test_fallback_reused_ids_and_primary_overlay(self):
        saved = {"id": 1, "tag": prefs.tag(self.audio)}
        tracks = {1: dict(self.audio, lang="eng"), 2: dict(self.audio, id=2)}
        self.assertEqual(prefs.choose(tracks, saved, "en"), 2)
        self.assertEqual(prefs.choose(tracks, {}, "ja"), 2)
        del tracks[2]
        self.assertIsNone(prefs.choose(tracks, saved, "ja"))
        await self.call(subtitle="zh")
        self.b.mpv.get = AsyncMock(return_value=[self.subtitle])
        self.b.mpv.command = AsyncMock()
        self.b._overlays["danmaku"] = subtitles.Overlay("test.ass", 3, False, None, True)
        await subtitles.restore(self.b)
        self.b.mpv.command.assert_not_called()

    async def test_never_probe_urls_or_network_paths_on_restore(self):
        await self.call(subtitle="en")
        self.b.mpv.command = AsyncMock()
        with patch.object(encoding, "prepare") as probe:
            for movie, caption in [
                    ("https://example.org/movie.mkv", str(self.root / "movie.srt")),
                    (self.movie, "https://example.org/secret.srt?private=1"),
                    (r"\\host\share\movie.mkv", r"\\host\share\movie.srt"),
                    (self.movie, str(self.root / "unrelated.srt"))]:
                self.b.m["path"] = movie
                track = dict(self.subtitle, external=True, **{"external-filename": caption})
                state = {"track-list": [track], "secondary-sid": False, "sid": 2}
                self.b.mpv.get = AsyncMock(side_effect=state.get)
                await subtitles.restore(self.b)
            probe.assert_not_called()
        self.b.mpv.command.assert_not_called()

    def sidecar_player(self):
        Path(self.movie).write_bytes(b"video")
        Path(self.movie).with_suffix(".srt").write_bytes(b"1\n00:00:00,000 --> 00:00:04,000\nHello\n")
        self.addCleanup(subtitles.clear, self.b)
        state = {"track-list": [], "sid": False, "secondary-sid": False}

        async def command(action, prop, *args):
            if action == "sub-add":
                state["track-list"].append(dict(self.subtitle, external=True, **{"external-filename": prop}))
            else:
                self.assertEqual((action, prop), ("set_property", "file-local-options/sid"))
                state["sid"], = args

        self.b.mpv.get = AsyncMock(side_effect=state.get)
        self.b.mpv.command = AsyncMock(side_effect=command)
        return state

    async def test_slow_initial_seek_still_checks_identity_before_auto_add(self):
        state = self.sidecar_player()

        async def busy(entry, path):
            self.assertEqual((entry, path), (33, self.movie))
            if not state["track-list"]:
                await asyncio.sleep(.6)  # first frame can block IPC past the interactive deadline
            return True

        self.b._native_entry_matches.side_effect = busy
        await subtitles.restore(self.b)
        self.assertEqual(state["sid"], 2)
        self.assertIn(2, self.b._caption_files)
        self.assertGreaterEqual(self.b._native_entry_matches.await_count, 2)

    async def test_slow_identity_check_after_sub_add_still_selects(self):
        state = self.sidecar_player()

        async def busy(entry, path):
            if state["track-list"]:
                await asyncio.sleep(.6)  # mpv has attached the track but has not selected it yet
            return True

        self.b._native_entry_matches.side_effect = busy
        await subtitles.restore(self.b)
        self.assertEqual(state["sid"], 2)
        self.assertIn(2, self.b._caption_files)

    async def test_stale_and_stalled_auto_add_never_attach(self):
        state = self.sidecar_player()
        self.b._native_entry_matches.return_value = False
        await subtitles.restore(self.b)
        self.b._native_entry_matches.assert_awaited_once_with(33, self.movie)
        self.b.mpv.command.assert_not_called()

        async def stalled(*_):
            await asyncio.Event().wait()

        self.b._native_entry_matches.side_effect = stalled
        with self.assertLogs("yiqikan.subtitles", level="WARNING") as logged:
            await asyncio.wait_for(subtitles.restore(self.b), 3.)
        self.assertIn("restore timed out", logged.output[0])
        self.assertNotIn(self.movie, logged.output[0])
        self.b.mpv.command.assert_not_called()
        self.assertIs(state["sid"], False)
        self.assertFalse(self.b._caption_files)

    async def test_bad_sidecar_is_nonfatal_and_keeps_native_track(self):
        path = self.root / "secret.srt"
        path.write_bytes(b"\xff\xfe\x00")
        track = dict(self.subtitle, external=True, **{"external-filename": str(path)})
        state = {"track-list": [track], "secondary-sid": False, "sid": 2}
        self.b.mpv.get = AsyncMock(side_effect=state.get)
        self.b.mpv.command = AsyncMock()
        await subtitles.restore(self.b)
        self.b.mpv.command.assert_not_called()
        self.assertFalse(self.b._caption_files)
        self.assertFalse(self.file.exists())

    async def test_failed_add_and_stale_media_remove_only_temp_file(self):
        path = self.root / "secret.srt"
        raw = "1\n00:00:01,000 --> 00:00:04,000\n中文字幕\n".encode("gbk")
        path.write_bytes(raw)
        self.b.mpv.get = AsyncMock(return_value=None)
        self.b.mpv.command = AsyncMock(side_effect=MpvError("private"))
        copies = []
        real = encoding.prepare

        def record(*args):
            result = real(*args)
            copies.append(Path(result.path))
            return result

        with patch.object(encoding, "prepare", record):
            for ok, expected in ((True, "SUBTITLE_FAILED"), (False, "STALE_MEDIA")):
                self.b._native_entry_matches.side_effect = [True, ok]
                with self.assertRaises(BridgeError) as caught:
                    await self.b.command("control.subtitle_file", dict(entry=33, path=str(path)), "entry:desktop")
                self.assertEqual(caught.exception.code, expected)
        self.assertEqual(len(copies), 2)
        self.assertFalse(any(p.exists() for p in copies))
        self.assertEqual(path.read_bytes(), raw)
        self.assertFalse(self.file.exists())
        self.b.mpv.command.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
