"""Live bridge operations must not inherit the standalone writer's 3 s wait."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.queue_store import file_lock, make_item, QueueStore


class BusyStorage(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Bridge("", Config({"watch_history": "yes"}), data_dir=tmp.name)
        self.item = make_item({"input": "https://example.org/a?signed=local"})
        b.item_id = b.store.add([self.item])["ids"][0]
        b.m.update(path=self.item["uri"], pause=False, duration=600)
        b.pos = 53
        b.frame_ready = True
        b.history.begin(self.item, "title")
        b._history(force=True)
        b.toast = Mock()

    async def test_explicit_edits_return_a_retryable_error_without_writing(self):
        for name, storage in (("queue", self.b.store), ("history", self.b.history)):
            with self.subTest(name=name):
                path = Path(storage.path)
                before = path.read_bytes()
                with file_lock(storage.lock):
                    t = time.monotonic()
                    with self.assertRaises(BridgeError) as error:
                        await self.b.command(name + ".clear", {}, "entry:desktop")
                    self.assertLess(time.monotonic() - t, .3)
                self.assertEqual(error.exception.code, "STORAGE_BUSY")
                self.assertEqual(path.read_bytes(), before)
                await self.b.command(name + ".clear", {}, "entry:desktop")
                self.assertFalse(json.loads(path.read_bytes())["items"])

    async def test_expired_trash_hidden_when_cleanup_cannot_write(self):
        store = self.b.store
        store.remove(self.b.item_id)
        item_id = store.add([make_item({"input": "https://example.org/b"})])["ids"][0]
        raw = Path(store.path).read_bytes()
        with patch("yqk.queue_store.time.time", return_value=time.time() + 32 * 86400):
            with file_lock(store.lock):
                snap = self.b.snapshot()
                self.assertEqual([r["id"] for r in snap["queue"]["items"]], [item_id])
                self.assertFalse(store.trash("queue.trash.list", {})["items"])
                self.assertEqual(raw, Path(store.path).read_bytes())
            self.assertFalse(store.trash("queue.trash.list", {})["items"])
            self.assertFalse(json.loads(Path(store.path).read_bytes())["trash"])

    async def test_history_retries_only_while_same_session_exists(self):
        h = self.b.history
        self.b.pos = 90
        with file_lock(h.lock):
            self.b._history(force=True)
            self.assertFalse(h.due())
        self.assertEqual(h.load()[0]["pos"], 53)
        with patch("yqk.history.time.monotonic", return_value=time.monotonic() + 3):
            self.assertTrue(h.due())
            self.b._history()
        self.assertEqual(h.load()[0]["pos"], 90)
        self.b.pos = 123
        with file_lock(h.lock):
            self.b._history(force=True)
        h.clear()
        self.b._history(end=True)
        self.assertFalse(h.load())

    async def test_played_mark_is_retried_only_for_live_personal_item(self):
        b = self.b
        with file_lock(b.store.lock):
            b._mark_personal_played()
        self.assertFalse(b.store.get(b.item_id).get("played"))
        with patch("yqk.bridge.now", return_value=time.monotonic() + 4):
            b.mpv.get = self._pos
            await b._on_tick()
        self.assertTrue(b.store.get(b.item_id).get("played"))

    async def test_warn_once_for_sustained_contention_or_failed_final_save(self):
        self.b.pos = 91
        with file_lock(self.b.history.lock):
            self.b._history(force=True)
            self.b.toast.assert_not_called()
            await asyncio.sleep(0)
            self.b._history(force=True)
            await asyncio.sleep(0)
            self.b._history(force=True)
        self.b.toast.assert_called_once()
        await asyncio.sleep(0)
        self.b._history(force=True)
        self.b.pos = 93
        with file_lock(self.b.history.lock):
            self.b._history(end=True)
        self.assertEqual(self.b.toast.call_count, 2)
        self.assertNotIn("signed", str(self.b.toast.call_args))
        self.assertEqual(self.b.history.load()[0]["pos"], 91)
        self.assertFalse(self.b.history.retry_due())

    async def test_no_warning_or_restore_if_the_user_cleared_history(self):
        self.b.pos = 70
        with file_lock(self.b.history.lock):
            self.b._history(force=True)
        self.b.history.clear()
        self.b._history(end=True)
        self.b.toast.assert_not_called()
        self.assertEqual(self.b.history.load(), [])

    async def _pos(self, _):
        return self.b.pos

    async def test_standalone_writer_has_normal_wait(self):
        self.assertEqual(QueueStore(self.b.store.dir).lock_timeout, 3.0)


if __name__ == "__main__":
    unittest.main()
