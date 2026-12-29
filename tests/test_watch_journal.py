"""Local-only playback lifecycle, room boundaries and delayed social results."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))

from yqk.watch_journal import WatchJournal


class JournalTests(unittest.TestCase):
    def test_resonance_saves_calibrated_local_timestamp(self):
        self.j.begin()
        self.s.source_offset = 4.5
        self.j.resonance(self.s, {"pos": 12.7, "peers": list(self.s.members)})
        self.s.source_offset = 0
        saved = self.j.request("diary.get", {"id": self.rows()[0]["id"]})
        self.assertEqual(saved["moments"][0]["pos"], 17.2)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = []
        self.b = SimpleNamespace(
            store=SimpleNamespace(dir=self.root), m={"path": str(self.root / "第01集.mkv"), "duration": 90},
            pos=0, entry=1, plugins={}, _local_names=True, _share_source=None, loading=None,
            frame_ready=True, is_substitute=lambda: False, live_window=SimpleNamespace(live=False),
            emit_entry=lambda name, data: self.events.append((name, data)))
        self.s = SimpleNamespace(_on_current=lambda: True, current=1, members={"自己": {}, "朋友甲": {}},
                                 my_name="自己", room_name="夜场", _room_session="one", items=[])
        self.j = WatchJournal(self.b)

    def rows(self):
        return self.j.request("diary.list", {})["items"]

    def pair(self):
        self.j.resonance(self.s, {"pos": 12.7, "peers": list(self.s.members)})

    def test_watch_time_and_short_preview(self):
        with patch("yqk.watch_journal.now", side_effect=range(100)):
            self.j.begin()
            for i in range(45):
                self.b.m["pause"] = i < 4
                self.b.m["paused-for-cache"] = 4 <= i < 8
                if i >= 10:
                    self.b.pos += 20 if i == 10 else 1
                self.j.tick()
                if i == 39:
                    self.j.finish()
                    self.assertFalse(self.rows())
            self.j.finish(end=True)
        self.assertEqual(self.rows()[0]["duration_s"], 34)
        self.assertEqual(self.events, [("diary.updated", {"revision": 1})])
        self.assertNotIn(str(self.root), str(self.rows()))

    def test_short_eof_and_double_end(self):
        self.j.begin()
        self.j.finish(ended=True)
        self.j.finish(end=True)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["title"], "第01集.mkv")
        self.assertNotIn("第01集", self.j.request("diary.export", {"id": self.rows()[0]["id"]})["markdown"])

    def test_signed_media_never_persisted(self):
        self.b.m.update({"path": "https://local.invalid/private.mp4?token=012345", "media-title": "private"})
        self.j.begin()
        self.j.finish(ended=True)
        self.assertEqual(self.rows()[0]["title"], "在线视频")
        self.assertNotIn("private", (self.root / "diary.json").read_text(encoding="utf8"))

    def test_no_identity_leak_between_rooms_with_same_item(self):
        self.b.plugins["sync"] = self.s
        self.j.begin()
        self.pair()
        self.s._room_session = "two"
        self.s.room_name = "午场"
        self.s.members = {"自己": {}, "朋友乙": {}}
        self.pair()
        rooms = {x["room"]: x["peers"] for x in self.rows()}
        self.assertEqual(rooms, {"夜场": ["朋友甲"], "午场": ["朋友乙"]})
        self.j.leave()
        self.assertFalse(self.j.recent)
        self.assertNotIn("peers", self.j.current)

    def test_rejoin_only_restores_revealed_cards_for_current_item(self):
        self.b.plugins["sync"] = self.s
        self.j.begin()
        self.s._afterglow = dict(item=1, eligible=True, phase="open", cards=[])
        self.j.social(self.s, "afterglow", self.s._afterglow)
        self.assertFalse(self.rows())
        self.s._room_session = "reconnected"
        self.s._afterglow.update(phase="revealed", cards=[dict(by="朋友甲", mood="love", text="好看")])
        self.j.reconnect(self.s, "one")
        self.assertEqual(self.rows()[0]["marks"]["said"], 1)
        self.assertNotIn(("one", 1), self.j.recent)
        self.assertNotIn("reconnected", str(self.rows()))

    def test_bad_public_ids_are_not_used(self):
        self.b.plugins["sync"] = self.s
        self.j.begin()
        self.s.items = [{}, {"id": []}, {"id": True}]
        self.j.social(self.s, "chain", dict(round=1, path=[dict(by="朋友甲", id=1)]))
        self.assertEqual(self.rows()[0]["marks"]["relay"], 1)

    def test_delete_and_opt_out_cancel_pending_writes(self):
        self.b.plugins["sync"] = self.s
        self.j.begin()
        self.pair()
        self.j.request("diary.delete", {"id": self.rows()[0]["id"]})
        self.pair()
        self.j.finish(ended=True)
        self.assertFalse(self.rows())
        self.j.begin()
        self.j.request("diary.prefs", {"enabled": False})
        self.pair()
        self.j.finish(ended=True)
        self.assertFalse(self.rows())
        data = json.loads((self.root / "diary.json").read_text(encoding="utf8"))
        self.assertFalse(data["enabled"])
        self.assertFalse(WatchJournal(self.b).store.enabled)

    def test_disabled_filename_and_replaced_file(self):
        self.b._local_names = False
        self.j.begin()
        self.assertEqual(self.j.current["title"], "本机影片")
        self.b.entry += 1
        self.j.social(self.s, "chain", dict(round=1, path=[dict(by="朋友甲", id=1)]))
        self.assertFalse(self.rows())


if __name__ == "__main__":
    unittest.main()
