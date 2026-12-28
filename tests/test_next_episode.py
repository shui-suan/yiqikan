"""A webpage may confirm a suggestion but may not choose a directory or target."""
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import next_episode as ep
from yqk.common import BridgeError


class Next(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("剧 S01E02.mkv", "剧 S01E10.mkv", "剧 S01E03.mp4", "剧 S02E01.mkv",
                     "剧外 S01E03.mp4", "剧 S01E03.srt"):
            (self.root / name).write_bytes(b"movie")
        self.file = str(self.root / "剧 S01E02.mkv")
        self.b = SimpleNamespace(m={"path": self.file}, entry=3, loading=None, frame_ready=True,
                                 _local_names=True, _owned=lambda: False, is_substitute=lambda: False,
                                 post=lambda fn, *args: asyncio.create_task(fn(*args)))

    def test_numbers(self):
        for name, number in [("动画 第０２集.mkv", 2), ("S01E09-end.mp4", 9), ("EP10.mkv", 10),
                             ("片名 03 [1080p] [x265].mkv", 3), ("12.mkv", 12), ("Show [06].avi", 6)]:
            self.assertEqual(ep.episode(name)[1], number, name)
        for name in ("片名 2020.mp4", "花絮.mkv", "电影 1080p.mp4", "ABC 720P.mkv"):
            self.assertIsNone(ep.episode(name), name)

    def test_safe(self):
        self.assertEqual(Path(ep.suggest(self.file)[0]).name, "剧 S01E03.mp4")
        self.assertIsNone(ep.suggest(str(self.root / "剧 S01E10.mkv")))
        self.assertIsNone(ep.suggest("https://example.invalid/EP1.mkv"))
        with patch.object(ep, "MAX_ENTRIES", 1):
            self.assertIsNone(ep.suggest(self.file))

    def test_web_input(self):
        for fields in ({"path": self.file}, {"entry": 3, "url": self.file}, {"entry": True},
                       {"entry": 3, "token": None}, {"entry": 4}):
            with self.assertRaises(BridgeError):
                ep.request(self.b, fields)
        self.b._owned = lambda: True
        with self.assertRaises(BridgeError):
            ep.request(self.b, dict(entry=3))

    async def test_changed_on_disk(self):
        found = await ep.request(self.b, dict(entry=3))
        self.assertNotIn(str(self.root), str(found))
        (self.root / "剧 S01E03.mp4").write_bytes(b"new-content")
        self.assertEqual((await ep.request(self.b, dict(entry=3, token=found["token"]))).code, "STALE_MEDIA")

    async def test_privacy_stale_and_used(self):
        self.b._local_names = False
        found = await ep.request(self.b, dict(entry=3))
        self.assertNotIn("剧", str(found))
        self.assertEqual(found, await ep.request(self.b, dict(entry=3)))
        self.b._episode_deadline = -1
        for i in range(2):
            self.assertEqual((await ep.request(self.b, dict(entry=3, token=found["token"]))).code, "STALE_MEDIA")
        future = ep.request(self.b, dict(entry=3))
        self.b.entry += 1
        self.assertEqual((await future).code, "STALE_MEDIA")


if __name__ == "__main__":
    unittest.main()
