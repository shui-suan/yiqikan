"""Private series offsets, archive validation, chapter precedence and room bounds."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/yiqikan"), str(ROOT / "tools")]
import doctor
from yqk import profile_backup, series_memory as sm
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config


class Memory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.path = self.data / sm.FILENAME
        self.key = sm.key(str(self.root / "A S01E02.mp4"))
        self.pair = dict(intro=90, outro=60)

    def test_only_digest_and_seconds_survive_backup(self):
        self.assertEqual(self.key, sm.key(str(self.root / "A S01E07.mkv")))
        for name in ("A S02E02.mp4", "B S01E02.mp4", "moved/A S01E02.mp4"):
            self.assertNotEqual(self.key, sm.key(str(self.root / name)))
        self.assertIsNone(sm.key("https://example.org/private/ep2.mp4?secret=private"))
        url = "https://www.bilibili.com/video/BV1234567890"
        group = sm.key(url + "?p=1&secret=demo")
        self.assertIsNotNone(group)
        self.assertEqual(sm.key(url + "?p=2"), group)
        sm.put(self.path, self.key, self.pair)
        sm.put(self.path, group, self.pair)
        raw = self.path.read_bytes()
        self.assertEqual(json.loads(raw), dict(v=1, items={self.key: self.pair, group: self.pair}))
        self.assertNotIn(self.root.name.encode(), raw)
        self.assertNotIn(b"BV", raw)
        self.assertEqual(doctor.playback(self.data)["status"], "ok")
        profile_backup.backup(self.data, self.root / "archive.zip")
        target = self.root / "restored"
        profile_backup.restore(target, self.root / "archive.zip", confirm=True)
        self.assertEqual((target / sm.FILENAME).read_bytes(), raw)
        sm.put(self.path, group, None)
        self.assertIsNone(sm.get(self.path, group))
        self.assertEqual(sm.get(self.path, self.key), self.pair)

    def test_invalid_record_rejected_in_app_doctor_and_backup(self):
        for key, pair in [("my title", self.pair), (self.key, dict(**self.pair, url="private")),
                          *[(self.key, dict(intro=60, outro=n)) for n in (-1, 601, True, 1.5, "123")]]:
            raw = json.dumps(dict(v=1, items={key: pair})).encode()
            self.path.write_bytes(raw)
            self.assertIsNone(sm.get(self.path, self.key))
            with self.assertRaises(BridgeError):
                sm.put(self.path, self.key, self.pair)
            with self.assertRaises(profile_backup.ProfileError):
                doctor.playback(self.data)
            with self.assertRaises(profile_backup.ProfileError):
                profile_backup.backup(self.data, self.root / "bad.zip")
            self.assertEqual(self.path.read_bytes(), raw)


class Commands(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.b = b = Bridge("yiqikan-desktop-demo", Config({}), data_dir=temp.name)
        self.paths = [str(Path(temp.name) / f"剧名 第{i}集.mp4") for i in (1, 2)]
        self.state = {"playlist-pos": 0, "playlist/0/id": 45, "time-pos": 3,
                      "seekable": True, "chapter-list": [], "path": self.paths[0]}
        b.entry, b.frame_ready, b.pos = 45, True, 3
        b.m.update(path=self.paths[0], duration=240, vid=1)
        b.mpv.get = AsyncMock(side_effect=self.state.get)
        b.mpv.command = AsyncMock()

    async def ask(self, command="chapters", **params):
        return await self.b.command("control." + command, dict(entry=45, **params), "entry:desktop")

    async def test_subsequent_episode_jump_undo_end_and_clear(self):
        pair = dict(intro=90, outro=15)
        self.assertEqual((await self.ask(memory=pair))["memory"], pair)
        self.state["path"] = self.b.m["path"] = self.paths[1]
        self.assertEqual((await self.ask())["memory"], pair)
        result = await self.ask("skip_intro", remembered="intro")
        self.assertEqual(result["target"], 90)
        self.b.mpv.command.assert_awaited_with("seek", 90, "absolute+exact", timeout=1.5)
        await self.ask("undo_seek", undo_id=result["undo"]["undo_id"])
        self.b.mpv.command.assert_awaited_with("seek", 3, "absolute+exact", timeout=1.5)
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="outro")
        self.state["time-pos"] = 226
        result = await self.ask("skip_intro", remembered="outro")
        self.assertEqual(result["target"], 239)
        await self.ask(memory=None)
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="outro")

    async def test_one_second_credits_still_have_a_forward_target(self):
        await self.ask(memory=dict(intro=0, outro=1))
        self.state["time-pos"] = 239
        result = await self.ask("skip_intro", remembered="outro")
        self.assertEqual(result["target"], 239.5)
        self.assertFalse(result["chapter"])
        self.state["time-pos"] = 239.6
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="outro")

    async def test_room_uses_local_offset_once_and_requires_control(self):
        await self.ask(memory=dict(intro=90, outro=0))
        r = self.b.plugins["sync"] = Mock()
        r._in_room.return_value = r._on_current.return_value = True
        r._room_live.return_value = False
        r._current_item.return_value = {"dur": 350}
        r.current, r.source_offset, r.pending_ctl = 7, 5., None
        r._room_position.return_value = 15.
        r._require_control.side_effect = BridgeError("FORBIDDEN", "无权带房跳转")
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="intro", room_item_id="7", scope="room")
        r._room_seek.assert_not_called()
        r._require_control.side_effect = None
        await self.ask("skip_intro", remembered="intro", room_item_id="7", scope="room")
        r._room_seek.assert_called_once_with({"mode": "absolute", "pos": 90})
        self.b.mpv.command.assert_not_awaited()

    async def test_native_op_protects_cold_open_and_no_fallback_when_stale(self):
        for value in [dict(intro=True, outro=6), dict(intro=1), dict(intro=120, outro=120)]:
            with self.assertRaises(BridgeError):
                await self.ask(memory=value)
        await self.ask(memory=dict(intro=85, outro=0))
        self.state["chapter-list"] = [dict(time=20, title="OP"), dict(time=90, title="正片")]
        self.assertNotIn("memory", await self.ask())
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="intro")
        with self.assertRaises(BridgeError):
            await self.ask("skip_intro", remembered="intro", smart=False)
        self.b.mpv.command.assert_not_awaited()


if __name__ == "__main__":
    unittest.main(verbosity=2)
