"""Only the desktop player may touch the fixed night-balance graph."""
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.playback_tools import PlaybackTools, NIGHT_LABEL, NIGHT_GRAPH


class Loudness(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.market = {"label": "yiqikan-market-audio", "name": "lavfi", "params": {"graph": "unchanged"}}
        self.night = {"label": NIGHT_LABEL, "name": "lavfi", "params": {"graph": NIGHT_GRAPH}}
        self.chain = [self.market]

        async def apply(op, action, arg, timeout):
            self.assertEqual(op, "af")
            if action == "add":
                self.assertEqual(arg, "@" + NIGHT_LABEL + ":lavfi=[" + NIGHT_GRAPH + "]")
                self.chain.append(self.night)
            else:
                self.assertEqual((action, arg), ("remove", "@" + NIGHT_LABEL))
                self.chain.remove(self.night)

        self.b = SimpleNamespace(
            store=SimpleNamespace(dir="."), m={"path": "demo"}, engine="mpv", entry=7,
            frame_ready=True, loading=False, _short_open=False,
            _native_entry_matches=AsyncMock(return_value=True),
            mpv=SimpleNamespace(get=AsyncMock(return_value=self.chain), command=AsyncMock(side_effect=apply)))
        self.tools = PlaybackTools(self.b)

    async def ask(self, **args):
        args.setdefault("entry", 7)
        return await self.tools.command("control.loudness", args)

    async def rejects(self, code, **args):
        with self.assertRaises(BridgeError) as cm:
            await self.ask(**args)
        self.assertEqual(cm.exception.code, code)

    async def test_normal_and_idempotent(self):
        self.assertEqual(await self.ask(), {"entry": 7, "enabled": False})
        for flag in (True, True, False, False):
            self.assertEqual((await self.ask(enabled=flag))["enabled"], flag)
            self.assertEqual((await self.ask())["enabled"], flag)
            self.assertEqual(self.chain, [self.market, self.night] if flag else [self.market])
        self.assertEqual(self.b.mpv.command.await_count, 2)

    async def test_no_raw_args(self):
        for value in (1, 0, None, "true", {}, []):
            await self.rejects("BAD_REQUEST", enabled=value)
        await self.rejects("BAD_REQUEST", enabled=True, graph="other")
        await self.rejects("STALE_MEDIA", entry=6)
        self.b.engine = "vlc"
        await self.rejects("PLAYER_UNSUPPORTED", enabled=True)
        self.b.mpv.command.assert_not_awaited()

    async def test_never_remove_foreign_filter(self):
        for replacement in (dict(self.night, name="other"), dict(self.night, enabled=False),
                            dict(self.night, params={"graph": "other"})):
            self.chain[:] = [replacement]
            await self.rejects("AUDIO_FILTER_BUSY", enabled=False)
        self.chain[:] = [self.night, self.night]
        await self.rejects("AUDIO_FILTER_BUSY", enabled=False)
        self.b.mpv.command.assert_not_awaited()

    async def test_readback_and_timeout(self):
        self.b.mpv.command = AsyncMock()
        await self.rejects("PLAYER_UNAVAILABLE", enabled=True)
        self.b.mpv.get.side_effect = asyncio.TimeoutError
        await self.rejects("PLAYER_UNAVAILABLE", enabled=True)


if __name__ == "__main__":
    unittest.main()
