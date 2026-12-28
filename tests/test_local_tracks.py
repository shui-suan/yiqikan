"""Local-only caption conversion and track recall, including negative cases."""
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
