"""No network or downloads. Exercise the exact flat-playlist contract."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import flat_series as flat, series
from yqk.common import BridgeError

LIST = "PL221E2BBF13BECF6C"
URL = "https://www.youtube.com/playlist?list=" + LIST
VIDEO = "YeyrH-Oc2p4"


class Flat(unittest.IsolatedAsyncioTestCase):
    def test_adjacent_binary_rechecked_before_playlist_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            player = Path(tmp).resolve() / "mpv.exe"
            tool = player.with_name("yt-dlp.exe")
            tool.write_bytes(b"approved")
            import hashlib
            approved = hashlib.sha256(tool.read_bytes()).hexdigest()
            with patch.dict(os.environ, YQK_DESKTOP_MPV=str(player), YQK_DESKTOP_YTDLP="adjacent"), \
                    patch.object(flat, "_TOOL_SHA256", approved):
                self.assertEqual(flat._checked_tool(), tool)
                tool.write_bytes(b"replaced")
                with self.assertRaises(BridgeError):
                    flat._checked_tool()
                for path in (r"\\remote\share\mpv.exe", "mpv.exe", str(player.with_name("vlc.exe"))):
                    os.environ["YQK_DESKTOP_MPV"] = path
                    with self.assertRaises(BridgeError):
                        flat._tool()

    def test_desktop_extractor_choice_and_pin(self):
        root = Path(__file__).resolve().parents[1]
        self.assertIn(flat._TOOL_SHA256 + "  yt-dlp.exe",
                      (root / "packaging/runtime.sha256").read_text("ascii"))
        self.assertIn(flat._TOOL_SHA256, (root / "desktop/host/src/PlayerChoice.cs").read_text("utf8"))
        player = root / "本机 播放器" / "mpv.exe"
        with patch.dict(os.environ, YQK_DESKTOP_MPV=str(player), YQK_DESKTOP_YTDLP="adjacent"):
            self.assertEqual(flat._tool(), player.with_name("yt-dlp.exe"))
            os.environ["YQK_DESKTOP_YTDLP"] = "bundled"
            self.assertNotEqual(flat._tool(), player.with_name("yt-dlp.exe"))
            os.environ["YQK_DESKTOP_YTDLP"] = "missing"
            with self.assertRaises(BridgeError) as error:
                flat._checked_tool()
            self.assertIn("Setup.cmd", error.exception.message)

    def process(self, fields):
        self.proc = proc = Mock()
        proc.returncode = 0
        proc.wait = AsyncMock(return_value=0)
        proc.stdout.readline = AsyncMock(side_effect=[json.dumps(item).encode() for item in fields] + [b""])
        return proc

    def test_installer_pin_and_unsupported_inputs(self):
        installer = Path(__file__).resolve().parents[1] / "packaging/online/setup_media.py"
        self.assertIn('YTDLP_SHA = "' + flat._TOOL_SHA256 + '"', installer.read_text("utf-8"))
        for addr in (URL + "&list=" + LIST, URL.replace("www.", "secret@www."),
                     URL.replace("youtube.com", "youtube.com.bad.example"), URL + "%2fsecret",
                     URL.replace("playlist", "redirect"), URL.replace("PL", "WL")):
            with self.assertRaises(BridgeError):
                series._source(addr)

    async def test_ignores_headers_raw_urls_and_private_titles(self):
        self.assertEqual(series._source(URL + "&token=private"), ("youtube", LIST))
        proc = self.process([dict(id=VIDEO, title="https://localhost/private",
                                  url="http://localhost", http_headers={"Authorization":"private"}, duration=5)])
        resolver = series.SeriesResolver(None)
        self.addCleanup(resolver.close)
        with patch.object(flat, "_checked_tool", return_value=Path("trusted/yt-dlp.exe")), \
                patch("asyncio.create_subprocess_exec", return_value=proc) as spawn:
            rows, other = await asyncio.gather(resolver.resolve(URL), resolver.resolve(URL + "&token=private"))
            self.assertEqual(await resolver.resolve(URL), rows)
            self.assertEqual(rows, other)
        self.assertEqual(rows, [dict(url="https://www.youtube.com/watch?v="+VIDEO, title="YouTube 视频", duration=5)])
        spawn.assert_awaited_once()
        args, kw = spawn.call_args
        self.assertNotIn("private", str(args))
        for arg in ("--flat-playlist", "--ignore-config", "--no-plugin-dirs", "--simulate", "--no-js-runtimes"):
            self.assertIn(arg, args)
        self.assertNotIn("HTTP_PROXY", kw["env"])

    async def test_rejects_unverified_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "yt-dlp.exe"
            path.write_bytes(b"not the bundled executable")
            with patch.object(flat, "_tool", return_value=path), patch("asyncio.create_subprocess_exec") as launch:
                with self.assertRaises(BridgeError) as error:
                    await flat.lookup(LIST)
                self.assertEqual(error.exception.code, "SERIES_TOOL")
                launch.assert_not_called()

    async def test_no_partial_results(self):
        item = dict(id=VIDEO, title="episode", duration=5)
        cases = [[], [item, dict(item, id="bad?token")], [dict(item, availability="private")],
                 [dict(item, playlist_count=201)], [item]*201]
        for rows in cases:
            with self.assertRaises(BridgeError):
                await flat._collect(self.process(rows))
        self.assertEqual(len(await flat._collect(self.process([item]*200))), 200)

    async def test_expiry_cancels_the_owned_process(self):
        proc = self.process([])
        proc.returncode = None
        proc.communicate = AsyncMock()
        proc.stdout.readline = asyncio.Event().wait
        r = series.SeriesResolver(None)
        self.addCleanup(r.close)
        with patch.object(series, "TIMEOUT", .1), \
                patch.object(flat, "_checked_tool", return_value=Path("trusted/yt-dlp.exe")), \
                patch("asyncio.create_subprocess_exec", return_value=proc):
            with self.assertRaises(BridgeError) as error:
                await r.resolve(URL)
            self.assertEqual(error.exception.code, "SERIES_TIMEOUT")
            await asyncio.gather(*r._workers, return_exceptions=True)
            proc.kill.assert_called_once()
            self.assertFalse(r._cache)


if __name__ == "__main__":
    unittest.main()
