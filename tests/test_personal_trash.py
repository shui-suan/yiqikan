# -*- coding: utf-8 -*-
"""Personal queue editing and recovery. Run: python tests/test_personal_trash.py"""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))

from yqk import queue_store as Q  # noqa: E402
from yqk.bridge import Bridge  # noqa: E402
from yqk.config import Config  # noqa: E402
from yqk.common import BridgeError, MAX_LINE  # noqa: E402
from yqk.history import History  # noqa: E402
from yqk.mpvipc import MpvError  # noqa: E402


def entry(name):
    return {"input": "https://example.org/" + name, "client_item_id": name}


class PersonalQueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-trash-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Q.QueueStore(tmp.name)

    def ask(self, action, **payload):
        return Q.handle(self.store, "queue." + action, payload)

    def add(self, *names, **options):
        return self.ask("add", items=[entry(name) for name in names], **options)["ids"]

    def ids(self, action="list"):
        return [item["id"] for item in self.ask(action)["items"]]

    def test_failed_write_preserves_previous_file_and_removes_staging(self):
        self.add("first")
        original = (self.root / "queue.json").read_bytes()
        for where in ("os.replace", "os.fsync"):
            with self.subTest(where=where), patch.object(
                    Q.os, where.split(".")[1], side_effect=OSError("write error")):
                with self.assertRaises(OSError):
                    self.add("second")
                self.assertEqual((self.root / "queue.json").read_bytes(), original)
                self.assertFalse(list(self.root.glob("*.tmp")))

    def test_noop_and_mutations_have_exact_revisions(self):
        a, b = self.add("a", "b")
        rev = self.ask("list")["rev"]
        self.store.add([Q.make_item(entry("a"))])
        self.store.move(a, 0)
        self.assertEqual(self.ask("list")["rev"], rev)
        self.store.update(b, title="new")
        self.store.update(b, title="new")
        self.store.set_current(b)
        self.store.set_current(b)
        self.assertEqual(self.ask("list")["rev"], rev + 2)
        self.assertEqual(self.ask("list")["items"][1]["title"], "new")

    def test_read_is_not_a_rename_and_backup_is_required_before_replacement(self):
        self.add("a")
        path = Path(self.store.path)
        path.write_bytes(b'{"items": [')
        self.assertEqual(self.ids(), [])
        self.assertEqual(path.read_bytes(), b'{"items": [')
        self.assertFalse(list(self.root.glob("queue.broken-*.json")))
        with patch.object(Q, "preserve_damaged", side_effect=OSError), self.assertRaises(OSError):
            self.add("b")
        self.assertEqual(path.read_bytes(), b'{"items": [')
        self.add("b")
        self.assertEqual(len(self.ids()), 1)
        self.assertEqual([p.read_bytes() for p in self.root.glob("queue.broken-*.json")], [b'{"items": ['])

    def test_partially_damaged_records_do_not_break_search_or_leave_paths(self):
        a, b = self.add("a", "b")
        self.ask("remove", id=b)
        path = Path(self.store.path)
        data = json.loads(path.read_bytes())
        good = data["items"][0]
        good["unrecognized"] = r"C:\Private\Video"
        data["items"].extend([dict(good, id="bad", title=[]), dict(good, id="bad2", uri=True),
                              dict(good, id={}, uri=1), dict(good, id="bad3", title="\ud800"),
                              dict(good, id="bad4", added_at=float("nan")), dict(good)])
        data["trash"].append(dict(data["trash"][0], item=dict(good, id="bad5", uri=None)))
        data["current_id"] = r"C:\Private\Video"
        path.write_bytes(json.dumps(data).encode())
        original = path.read_bytes()
        page = self.ask("list")
        self.assertIn("warning", page)
        self.assertEqual([x["id"] for x in page["items"]], [a])
        self.assertNotIn("Private", json.dumps(page))
        self.assertEqual(self.ids("trash.list"), [b])
        self.assertEqual(self.store.search({})["total"], 1)
        self.assertIsNone(self.store.load()["current_id"])
        self.assertEqual(path.read_bytes(), original)
        self.add("c")
        self.assertEqual([p.read_bytes() for p in self.root.glob("queue.broken-*.json")], [original])
        self.assertEqual(len(self.ids()), 2)
        self.assertEqual(self.ids("trash.list"), [b])

    def test_newer_format_is_read_only(self):
        self.add("b")
        path = Path(self.store.path)
        raw = b'{"v":2,"items":[],"other":true}'
        path.write_bytes(raw)
        self.assertIn("warning", self.ask("list"))
        with self.assertRaises(BridgeError):
            self.add("a")
        self.assertEqual(path.read_bytes(), raw)

    def test_other_writer_and_mutation_of_returned_items_cannot_poison_reads(self):
        a, b = self.add("alpha", "beta")
        self.ask("remove", id=b)
        data = self.store.load()
        data["items"][0]["uri"] = "https://invalid.example"
        self.assertEqual(self.store.get(a)["uri"], "https://example.org/alpha")
        other = Q.QueueStore(self.root)
        other.update(a, title="one")
        path = Path(self.store.path)
        stamp = path.stat()
        self.assertEqual(self.store.get(a)["title"], "one")
        other.update(a, title="two")
        Q.os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.store.get(a)["title"], "two")
        self.ask("trash.restore", id=b)
        self.assertEqual(self.ids(), [a, b])

    def test_validated_snapshot_expires_and_filters_are_still_live(self):
        with patch.object(Q.time, "monotonic", return_value=10):
            a, = self.add("a")
        self.assertIsNotNone(self.store._cache)
        with patch.object(Q.time, "monotonic", return_value=56):
            self.store.stamp()
        self.assertIsNone(self.store._cache)
        with patch.object(Q, "CACHE_BYTES", 10):
            self.assertEqual(self.ids(), [a])
            self.assertIsNone(self.store._cache)

    def test_existing_backup_survives_an_interrupted_write(self):
        source = Path(self.store.path)
        source.write_bytes(b"{bad")
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(OSError):
            self.add("a")
        self.assertEqual(source.read_bytes(), b"{bad")
        backups = list(self.root.glob("queue.broken-*.json"))
        self.assertEqual(len(backups), 1)
        self.add("a")
        self.assertEqual(backups, list(self.root.glob("queue.broken-*.json")))
        self.assertEqual(backups[0].read_bytes(), b"{bad")


    def test_played_is_per_entry_and_survives_restore(self):
        a, b = self.add("a", "b")
        self.store.set_current(a)
        self.assertEqual([it["played"] for it in self.ask("list")["items"]], [False, False])
        self.assertTrue(self.store.mark_played(a))
        revision = self.ask("list")["rev"]
        self.assertFalse(self.store.mark_played(a))
        self.assertEqual(self.ask("list")["rev"], revision)
        self.ask("remove", id=a)
        self.assertFalse(self.store.mark_played(a))
        self.assertEqual(self.ids(), [b])
        self.store = Q.QueueStore(self.root)
        self.assertTrue(self.ask("trash.list")["items"][0]["played"])
        self.ask("trash.restore", id=a)
        self.assertEqual([it["played"] for it in self.ask("list")["items"]], [True, False])

    def test_played_requires_personal_playback(self):
        bridge = Bridge("", Config(), data_dir=self.root)
        bridge.item_id, = self.add("test")
        bridge.m.update(path="https://example.org/test", pause=False)
        def marked():
            bridge._mark_personal_played()
            return self.ask("list")["items"][0]["played"]

        self.assertFalse(marked())  # no first frame
        bridge.frame_ready = True
        for key in ("pause", "paused-for-cache", "eof-reached"):
            bridge.m[key] = True
            self.assertFalse(marked())
            bridge.m[key] = False
        with patch.object(bridge, "_owned", return_value=True):
            self.assertFalse(marked())
        bridge.history.enabled = False
        self.assertFalse(marked())
        bridge.history.enabled = True
        self.assertTrue(marked())

    def test_restore_across_restart_and_upgrade(self):
        a, b, c = self.add("a", "b", "c")
        self.store.set_current(b)
        # The previous queue.json format has no trash field.
        legacy = self.store.load()
        Q.write_json(self.store.path, legacy)
        self.assertEqual(self.ask("trash.list"), {"items": [], "total": 0})
        rev = self.ask("remove", id=b)["rev"]
        self.assertEqual(rev, legacy["rev"] + 1)
        self.assertEqual(self.ids(), [a, c])
        self.assertIsNone(self.store.load()["current_id"])
        self.assertIsNone(self.store.get(b))
        self.store = Q.QueueStore(self.root)
        self.store.set_current(c)
        self.assertEqual(self.ids("trash.list"), [b])
        self.assertEqual(self.ask("trash.restore", id=b), {"items": [], "total": 0})
        self.assertEqual(self.store.load()["items"], legacy["items"])
        self.assertEqual(self.store.load()["current_id"], c)
        with self.assertRaises(BridgeError):
            self.ask("trash.restore", id=b)

    def test_clear_and_restore_out_of_order(self):
        a, b, c, d, e = self.add("a", "b", "c", "d", "e")
        self.ask("remove", id=c)
        self.ask("remove", id=b)
        self.ask("clear")
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.ids("trash.list"), [a, d, e, b, c])
        self.assertEqual(self.ask("trash.restore", id=e)["total"], 4)
        self.assertEqual(self.ask("trash.purge", id=b)["total"], 3)
        for item_id in (c, a, d):
            self.ask("trash.restore", id=item_id)
        self.assertEqual(self.ids(), [a, c, d, e])
        self.assertEqual(self.ids("trash.list"), [])

    def test_conflict_and_full_queue_do_not_lose_records(self):
        old, = self.add("a")
        item = self.store.get(old)
        self.ask("remove", id=old)
        new, = self.add("a")  # different id, same retry token
        with self.assertRaises(BridgeError):
            self.ask("trash.restore", id=old)
        self.assertEqual(self.ids(), [new])
        self.assertEqual(self.ids("trash.list"), [old])
        self.ask("remove", id=new)
        self.store.add_playing(item)  # the same id finished opening after removal
        with self.assertRaises(BridgeError):
            self.ask("trash.restore", id=old)
        self.ask("remove", id=old)
        self.assertEqual(self.ids("trash.list"), [old, new])
        other, = self.add("other")
        with patch.object(Q, "MAX_ITEMS", 1), self.assertRaises(BridgeError):
            self.ask("trash.restore", id=old)
        self.assertEqual(self.ids(), [other])
        self.assertEqual(self.ids("trash.list"), [old, new])
        self.ask("trash.restore", id=old)
        self.assertEqual(self.ids(), [old, other])

    def test_same_video_at_different_positions(self):
        a, b = self.ask("add", items=[{"input": "https://example.org/video", "start_pos": pos}
                                      for pos in (100, 300)])["ids"]
        self.ask("remove", id=a)
        self.ask("trash.restore", id=a)
        self.assertEqual(self.ids(), [a, b])
        self.assertEqual([i["start_pos"] for i in self.ask("list")["items"]], [100, 300])

    def test_expiry_persisted_on_next_read(self):
        a, b, c = self.add("a", "b", "c")
        now = 1700000000
        with patch.object(Q.time, "time", return_value=now):
            self.ask("remove", id=a)
            self.assertEqual(self.ask("trash.list")["items"][0]["deleted_at"], now)
        with patch.object(Q.time, "time", return_value=now + 30 * 86400 - 1):
            self.ask("remove", id=b)
            self.assertEqual(self.ids("trash.list"), [b, a])
        with patch.object(Q.time, "time", return_value=now + 30 * 86400):
            self.assertEqual(self.ids(), [c])
            self.assertNotIn(a, Path(self.store.path).read_text(encoding="utf-8"))
            self.assertEqual(self.ids("trash.list"), [b])
            with self.assertRaises(BridgeError):
                self.ask("trash.restore", id=a)
            self.ask("trash.restore", id=b)
            self.assertEqual(self.ids(), [b, c])

    def test_bounded_trash_and_frame_size(self):
        with patch.object(Q, "TRASH_LIMIT", 2):
            a, b, c = self.add("a", "b", "c")
            for item_id in (a, c, b):
                self.ask("remove", id=item_id)
            self.assertEqual(self.ids("trash.list"), [b, c])
        self.ask("trash.clear")
        ids = self.ask("add", items=[{"input": "https://example.org/" + "x" * 1900,
                                      "title": "标题" * 100}] * Q.PAGE_ITEMS)["ids"]
        self.ask("clear")
        collected = []
        while len(collected) < len(ids):
            page = self.ask("trash.list", offset=len(collected))
            self.assertEqual(page["total"], len(ids))
            self.assertTrue(page["items"])
            self.assertLess(len(json.dumps(page, ensure_ascii=False).encode("utf-8")), MAX_LINE)
            collected.extend(it["id"] for it in page["items"])
        self.assertEqual(collected, ids)

    def test_private_files_purge_and_history(self):
        movie = self.root / "私人文件夹" / "秘密.mkv"
        movie.parent.mkdir()
        movie.write_bytes(b"movie")
        item_id, = self.ask("add", items=[{"input": str(movie), "title": "秘密片名",
                                           "client_item_id": movie.name}])["ids"]
        history = History(self.root)
        history.begin(self.store.get(item_id))
        history.track(100, 900)
        history.note()
        self.ask("clear")
        self.assertEqual(len(history.load()), 1)
        history.clear()
        self.store = Q.QueueStore(self.root, privacy="hash")
        page = self.ask("trash.list")
        self.assertEqual(page["items"][0]["id"], item_id)
        self.assertTrue(page["items"][0]["name"].startswith("#"))
        for leak in ("秘密", "私人文件夹", "local_path", "slot"):
            self.assertNotIn(leak, json.dumps(page, ensure_ascii=False))
        self.ask("trash.restore", id=item_id)
        self.assertEqual(self.store.get(item_id)["local_path"], str(movie))
        history.track(110, 900)
        history.note()
        self.assertEqual(history.load(), [])
        for action in ("trash.purge", "trash.clear"):
            self.ask("remove", id=item_id)
            self.assertEqual(self.ask(action, id=item_id), {"items": [], "total": 0})
            self.assertEqual(movie.read_bytes(), b"movie")
            self.assertNotIn(movie.name, Path(self.store.path).read_text(encoding="utf-8"))
            item_id, = self.ask("add", items=[{"input": str(movie)}])["ids"]

    def test_paths_in_metadata_and_unknown_requests(self):
        self.ask("add", items=[dict(entry("a"), title=r"C:\secret\film.mp4"),
                               dict(entry("b"), client_item_id=r"\\server\secret\url.txt")])
        self.ask("clear")
        page = self.ask("trash.list")
        self.assertNotIn("secret", json.dumps(page))
        for action in ("trash.restore", "trash.purge", "trash.unknown"):
            with self.assertRaises(BridgeError):
                self.ask(action, id="missing")
        self.assertEqual(self.ask("trash.list"), page)

    def test_storage_failure_keeps_the_previous_snapshot(self):
        item_id, = self.add("a")
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(OSError):
            self.ask("remove", id=item_id)
        self.assertEqual(self.ids(), [item_id])
        self.assertEqual(self.ids("trash.list"), [])
        self.ask("clear")
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(OSError):
            self.ask("trash.restore", id=item_id)
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.ids("trash.list"), [item_id])

    def test_positioned_batch_add_preserves_dedup_and_insert_next(self):
        a, b = self.add("a", "b")
        self.store.set_current(b)
        result = self.ask("add", items=[entry(n) for n in ("c", "a", "d")], to=1, insert_next=True)
        c, _, d = result["ids"]
        self.assertEqual(result["deduped"], [a])
        self.assertEqual(self.ids(), [a, c, d, b])
        first, = self.add("first", to=-10)
        last, = self.add("last", to=100)
        nxt, = self.add("next", insert_next=True)
        start, = self.add("start", to=0)
        self.assertEqual(self.ids(), [start, first, a, c, d, b, nxt, last])
        before = self.store.load()
        for invalid in (True, None, 0.5, "2"):
            with self.assertRaises(BridgeError):
                self.add("bad", to=invalid)
        self.assertEqual(self.store.load(), before)


class PersonalPlaybackTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-playing-")
        self.addCleanup(tmp.cleanup)
        self.b = b = Bridge("", Config({"only_trusted_domains": "no"}), data_dir=tmp.name)
        self.url = "https://www.bilibili.com/video/BV17Ky6zqETA/"
        self.first, self.second = b.store.add([Q.make_item({"input": self.url, "start_pos": pos})
                                                for pos in (0, 27)])["ids"]
        b.mpv.get = AsyncMock(side_effect={"path": self.url, "time-pos": 28}.get)
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 41})
        b.m.update({"pause": False, "duration": 300})

    async def request(self, kind, **kwargs):
        return await self.b.command("queue." + kind, kwargs, "entry:desktop")

    async def loaded(self, uid, number=41):
        b = self.b
        b.mpv.command.return_value = {"playlist_entry_id": number}
        pending = await self.request("select", id=uid)
        await b._on_mpv({"event": "start-file", "playlist_entry_id": number})
        await b._on_mpv({"event": "file-loaded"})
        await b._on_mpv({"event": "playback-restart"})
        self.assertEqual(pending.result()["item_id"], uid)
        b.mpv.command.reset_mock()

    async def test_same_url_different_entry_and_failed_removal_do_not_stop_playback(self):
        await self.loaded(self.second)
        await self.request("remove", id=self.first)
        with self.assertRaises(BridgeError):
            await self.request("remove", id=self.first)
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(OSError):
            await self.request("remove", id=self.second)
        self.b.mpv.command.assert_not_awaited()
        self.assertEqual(self.b.item_id, self.second)
        self.assertEqual(self.b.playback_state()["entry"], 41)

    async def test_paused_clear_stops_and_undo_never_restarts(self):
        b = self.b
        await self.loaded(self.first)
        b.m["pause"] = True
        b._quality.entry, b._quality.active = 41, 3
        await self.request("clear")
        self.assertEqual(b.mpv.command.await_args.args, ("stop",))
        self.assertIsNone(b._quality.active)
        self.assertIsNone(b.history.session)
        self.assertEqual(b.history.page()["items"][0]["pos"], 28)
        with self.assertRaises(BridgeError):
            b.share_source(41)
        await self.request("trash.restore", id=self.first)
        self.assertEqual(b.mpv.command.await_count, 1)
        state = b.playback_state()
        self.assertFalse(any(state[k] for k in ("entry", "item_id", "title", "ready", "loading", "pos", "dur")))

    async def test_delayed_redirect_and_eof_do_not_revive_selection_or_advance_list(self):
        b = self.b
        pending = await self.request("select", id=self.first)
        await self.request("remove", id=self.first)
        self.assertTrue(pending.result().extra["interrupted"])
        await self.request("trash.restore", id=self.first)
        b.mpv.command.reset_mock()
        for event in ({"event": "start-file", "playlist_entry_id": 41},
                      {"event": "end-file", "reason": "redirect", "playlist_entry_id": 41,
                       "playlist_insert_id": 42},
                      {"event": "start-file", "playlist_entry_id": 42},
                      {"event": "property-change", "name": "path", "data": self.url},
                      {"event": "file-loaded"}, {"event": "playback-restart"},
                      {"event": "property-change", "name": "eof-reached", "data": True}):
            await b._on_mpv(event)
        self.assertIsNone(b.m["path"])
        self.assertIsNone(b.item_id)
        self.assertFalse(b.store.get(self.first).get("played"))
        b.mpv.command.assert_not_awaited()
        await self.loaded(self.second, 43)

    async def test_delete_and_restore_during_short_link_lookup_cancels_only_that_request(self):
        b = self.b
        await self.loaded(self.first)
        short, = b.store.add([Q.make_item({"input": "https://b23.tv/offline-test"})])["ids"]
        reply = asyncio.get_running_loop().create_future()
        with patch.object(b, "defer_link", return_value=reply):
            pending = await self.request("select", id=short)
        await self.request("remove", id=short)
        await self.request("trash.restore", id=short)
        self.assertTrue(pending.result().extra["interrupted"])
        b.mpv.command.assert_not_awaited()
        self.assertEqual(b.item_id, self.first)

    async def test_deleted_selection_cannot_be_reopened_by_late_trust(self):
        b = self.b
        with patch.object(b, "trusted", return_value=False), self.assertRaises(BridgeError):
            await self.request("select", id=self.first)
        self.assertTrue(b.pending_trust)
        await self.request("remove", id=self.first)
        self.assertIsNone(b.pending_trust)

    async def test_failed_stop_does_not_lose_trash_or_report_false_idle(self):
        b = self.b
        await self.loaded(self.first)
        b.mpv.command.side_effect = MpvError("timeout")
        b.mpv.send_nowait, b.toast = Mock(), Mock()
        self.assertEqual((await self.request("remove", id=self.first))["trash_id"], self.first)
        self.assertEqual((await self.request("trash.list"))["items"][0]["id"], self.first)
        self.assertIsNone(b.item_id)
        self.assertEqual(b.playback_state()["entry"], 41)
        b.mpv.send_nowait.assert_called_once_with("set_property", "pause", True)
        b.toast.assert_called_once()

    async def test_removal_ends_temporary_boost(self):
        b = self.b
        await self.loaded(self.first)
        b.held_speed = 1.25
        await self.request("remove", id=self.first)
        self.assertIsNone(b.held_speed)
        self.assertEqual(b.mpv.command.await_args.args, ("set_property", "speed", 1.25))

    async def test_plugin_owned_playback_is_not_stopped_by_personal_removal(self):
        await self.loaded(self.first)
        self.b.plugins["owner"] = Mock(owns_playback=Mock(return_value=True))
        await self.request("remove", id=self.first)
        self.b.mpv.command.assert_not_awaited()
        self.assertEqual(self.b.entry, 41)


if __name__ == "__main__":
    unittest.main()
