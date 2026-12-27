"""Refreshing local, pinned components without changing the player's other options."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import components, flat_series
from yqk.bridge import Bridge
from yqk.common import BridgeError


class Components(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.app = Path(work.name).resolve() / "app"
        self.app.mkdir()
        self.exe = self.app / "yt-dlp.exe"
        self.deno = self.app / "deno.exe"
        self.mpv = SimpleNamespace(path="yiqikan-desktop-qa",
                                   get=AsyncMock(return_value={"keep": "ok"}), set=AsyncMock(return_value=True))
        self.b = SimpleNamespace(engine="mpv", mpv=self.mpv)
        for ctx in (patch.dict(os.environ, YQK_DESKTOP_YTDLP="missing"),
                    patch.object(components, "directory", return_value=self.app),
                    patch.object(flat_series, "_TOOL_SHA256", hashlib.sha256(b"parser").hexdigest()),
                    patch.object(components, "DENO_SHA", hashlib.sha256(b"runtime").hexdigest())):
            ctx.start()
            self.addCleanup(ctx.stop)

    async def test_parser(self):
        self.exe.write_bytes(b"parser")
        self.assertEqual(await Bridge.command(self.b, "components.reload", {"id": "yt-dlp"}, "entry:desktop"),
                         {"active": True})
        self.mpv.set.assert_any_await("script-opts", {"keep": "ok", "ytdl_hook-ytdl_path": self.exe.as_posix()})
        self.mpv.set.assert_awaited_with("ytdl", True)
        self.assertEqual(os.environ["YQK_DESKTOP_YTDLP"], "bundled")

    async def test_failed_activation(self):
        self.exe.write_bytes(b"parser")
        self.mpv.set.side_effect = [True, False, True]
        self.assertFalse(await components.refresh(self.b, "yt-dlp"))
        self.mpv.set.assert_awaited_with("script-opts", {"keep": "ok"})
        self.assertEqual(os.environ["YQK_DESKTOP_YTDLP"], "missing")

    async def test_deno(self):
        self.assertFalse(await components.refresh(self.b, "deno", startup=True))
        self.mpv.set.assert_not_called()
        self.deno.write_bytes(b"broken")
        self.assertFalse(await components.refresh(self.b, "deno", startup=True))
        self.mpv.set.assert_awaited_with("ytdl-raw-options", {"keep": "ok", "no-js-runtimes": ""})
        self.deno.write_bytes(b"runtime")
        self.mpv.get.return_value["no-js-runtimes"] = ""
        self.assertTrue(await components.refresh(self.b, "deno"))
        self.mpv.set.assert_awaited_with("ytdl-raw-options", {"keep": "ok",
                                                             "js-runtimes": "deno:" + self.deno.as_posix()})
        self.assertTrue(self.b._managed_deno)

    async def test_no_external_commands(self):
        for origin, body in (("entry:browser", {"id": "deno"}), ("entry:desktop", {"id": "deno", "path": "x"}),
                             ("entry:desktop", {"id": "../other"}), ("entry:desktop", {"id": None})):
            with self.assertRaises(BridgeError):
                await Bridge.command(self.b, "components.reload", body, origin)
        self.b.engine = "vlc"
        with self.assertRaises(BridgeError):
            await components.refresh(self.b, "yt-dlp")
        self.mpv.get.assert_not_called()

    async def test_reject_changed_or_linked(self):
        self.exe.write_bytes(b"broken")
        with self.assertRaises(BridgeError):
            await components.refresh(self.b, "yt-dlp")
        self.exe.write_bytes(b"parser")
        os.link(self.exe, self.app / "other")
        with self.assertRaises(BridgeError):
            await components.refresh(self.b, "yt-dlp")
        self.mpv.set.assert_not_called()


if __name__ == "__main__":
    unittest.main()
