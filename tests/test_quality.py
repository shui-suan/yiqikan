"""Check desktop stream priorities and privacy without network or a user profile."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError


class QualityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bridge = b = Bridge.__new__(Bridge)
        b.entry = 29
        b.loading = None
        b.m = {"path": "https://www.bilibili.com/video/BV1GJ411x7h7/"}
        self.tracks = [
            {"type": "video", "id": 7, "demux-h": 1080, "demux-w": 1920, "demux-fps": 30,
             "hls-bitrate": 5000000, "selected": True, "title": "private title"},
            {"type": "video", "id": 8, "demux-h": 1080, "demux-w": 1920, "demux-fps": 60,
             "hls-bitrate": 4500000, "external-filename": "private source"},
            {"type": "video", "id": 9, "demux-h": 1280, "demux-w": 720, "demux-fps": 60},
            {"type": "video", "id": 10, "demux-h": 1080, "demux-w": 1920, "demux-fps": 60,
             "hls-bitrate": 4900000},
            {"type": "audio", "id": 5, "selected": True},
            {"type": "video", "id": 1, "image": True, "demux-h": 4096},
        ]
        values = {"track-list": self.tracks, "playlist-pos": 0, "playlist/0/id": 29}
        b.mpv = SimpleNamespace(get=AsyncMock(side_effect=values.get), command=AsyncMock())

    async def test_priority_and_redaction(self):
        data = await self.bridge._qualities()
        self.assertTrue(data["bilibili"])
        self.assertEqual([r["id"] for r in data["tracks"]], [10, 8, 7, 9])
        self.assertTrue(data["tracks"][2]["selected"])
        self.assertNotIn("private", str(data))
        self.assertNotIn("BV1GJ411x7h7", str(data))
        self.bridge.m["path"] = "https://bilibili.com.example.invalid/file"
        self.assertFalse((await self.bridge._qualities())["bilibili"])

    async def test_only_selected_video_changes(self):
        for entry, vid in [(29, 5), (29, 1), (20, 7)]:
            with self.assertRaises(BridgeError):
                await self.bridge._control("quality", {"entry": entry, "id": vid})
        await self.bridge._control("quality", {"entry": 29, "id": 8})
        self.bridge.mpv.command.assert_awaited_once_with("set_property", "vid", 8)


if __name__ == "__main__":
    unittest.main()
