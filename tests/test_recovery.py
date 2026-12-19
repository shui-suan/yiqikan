"""Companion reattachment must not share a file or resurrect cleared history."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import runtime
from yqk.bridge import Bridge
from yqk.config import Config
from yqk.history import item_for
from yqk.queue_store import make_item


class Registration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def register(self, ident, pid):
        runtime.register(self.dir, {"instance_id": ident, "mpv_pid": pid, "endpoint": ident, "token": "test"})

    def ids(self):
        return [x["instance_id"] for x in runtime.instances(self.dir)]

    def test_new_token_replaces_only_same_player(self):
        self.register("old", 500)
        self.register("separate", 501)
        self.register("replacement", 500)
        self.assertEqual(self.ids(), ["replacement", "separate"])
        runtime.unregister(self.dir, "old")
        runtime.prefer(self.dir, "separate")
        self.assertEqual(self.ids(), ["separate", "replacement"])

    def test_unknown_pid_is_not_a_match(self):
        self.register("a", None)
        self.register("b", None)
        self.assertEqual(self.ids(), ["b", "a"])

    def test_malformed_registrations_do_not_prevent_startup(self):
        p = Path(self.dir) / "runtime.json"
        for bad in (None, {}, 7, [{"endpoint": "broken", "token": "test"}]):
            p.write_text(json.dumps({"instances": bad}), encoding="utf-8")
            self.register("good", 1)
            self.assertEqual(self.ids(), ["good"])
        p.write_text(json.dumps({"instances": [{"instance_id": "ok", "endpoint": "local", "token": "a",
                                                "started_at": "unknown"}]}), encoding="utf-8")
        self.register("new", 3)
        self.assertEqual(self.ids(), ["new", "ok"])


class Recovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "private clip.mp4")
        Path(self.path).write_bytes(b"test")
        self.b = b = Bridge("", Config({"filename_privacy": "hash"}), data_dir=tmp.name)
        self.values = {"path": self.path, "time-pos": 31.5, "playlist-pos": 0, "playlist/0/id": 29}
        b.mpv = SimpleNamespace(get=AsyncMock(side_effect=self.values.get))
        b.emit = AsyncMock()
        b.emit_entry = Mock()
        b.m.update({"path": self.path, "pause": False, "duration": 900})

    def existing(self):
        h = self.b.history
        h.begin(item_for(self.path))
        h.track(25, 900)
        h.end()
        self.assertEqual(len(h.load()), 1)

    async def test_reattach_without_broadcast_preserves_correct_duplicate(self):
        b = self.b
        first, second = [make_item({"input": self.path, "start_pos": at}) for at in (0, 30)]
        b.store.add([first, second])
        b.store.set_current(second["id"])
        await b._adopt()
        self.assertTrue(b.frame_ready)
        self.assertEqual((b.pos, b.entry, b.item_id), (31.5, 29, second["id"]))
        self.assertEqual(b.store.load()["current_id"], second["id"])
        self.assertEqual(len(b.store.load()["items"]), 2)
        b.emit.assert_not_awaited()
        self.assertNotIn(self.path, str(b.emit_entry.call_args_list))
        self.assertNotIn("private clip", str(b.emit_entry.call_args_list))

    async def test_only_existing_history_resumes(self):
        self.existing()
        b = self.b
        await b._adopt()
        b._history(force=True)
        self.assertAlmostEqual(b.history.load()[0]["pos"], 31.5)

    async def test_removed_history_is_not_recreated(self):
        self.existing()
        b = self.b
        b.history.clear()
        await b._adopt()
        b._history(force=True)
        self.assertEqual(b.history.load(), [])

    async def test_not_ready_while_loading(self):
        self.values["time-pos"] = None
        await self.b._adopt()
        self.assertFalse(self.b.frame_ready)

    async def test_racing_media_change_is_ignored(self):
        paths = iter([self.path, "elsewhere"])
        self.b.mpv.get = AsyncMock(side_effect=lambda k: next(paths) if k == "path" else self.values.get(k))
        await self.b._adopt()
        self.assertFalse(self.b.frame_ready)
        self.assertIsNone(self.b.item_id)


if __name__ == "__main__":
    unittest.main()
