"""Synthetic local tickets, delayed artwork and explicitly confirmed moment playback."""
import base64
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
sys.path.insert(0, str(ROOT / "tests"))
from test_diary import ticket
from test_public_posters import JPEG, YT
from yqk import diary, diary_posters, history, queue_store, watch_journal
from yqk.common import BridgeError
from yqk.watch_journal import WatchJournal


class TicketArt(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = diary.Diary(self.home)
        self.media = "ab" * 32
        self.row = ticket(media_key=self.media)
        self.key = self.row["id"]
        self.index = self.home / diary.FILENAME
        self.art = self.home / diary_posters.DIR / (self.key + ".jpg")
        self.assertTrue(self.store.archive(self.row))

    def call(self, op):
        return self.store.request("diary." + op, {} if op in ("list", "recap") else {"id": self.key})

    def test_only_explicit_poster_read_includes_bytes_and_no_reply_exposes_identity(self):
        self.assertFalse(self.call("list")["items"][0]["poster"])
        self.assertTrue(self.store.install_poster(self.key, JPEG))
        self.assertFalse(self.store.install_poster(self.key, JPEG))
        self.assertTrue(self.store.archive(dict(id=self.key, duration_s=2000)))
        self.assertTrue(self.call("list")["items"][0]["poster"])
        self.assertTrue(self.call("get")["poster"])
        encoded = base64.b64encode(JPEG).decode("ascii")
        self.assertEqual(self.call("poster")["image"], "data:image/jpeg;base64," + encoded)
        for op in ("list", "get", "recap", "export", "poster"):
            wire = json.dumps(self.call(op))
            self.assertNotIn("media_key", wire)
            self.assertNotIn(self.media, wire)
            if op != "poster":
                self.assertNotIn(encoded, wire)
        self.assertNotIn(encoded, self.index.read_text("utf-8"))
        self.art.write_bytes(JPEG + b"metadata")
        self.assertEqual(self.call("poster")["image"], "")
        self.art.unlink()
        self.assertEqual(self.call("poster")["image"], "")
        self.assertEqual(self.call("get")["title"], self.row["title"])

    def test_delete_and_late_cross_instance_result_cannot_resurrect_art_or_ticket(self):
        late = diary.Diary(self.home)
        self.assertTrue(self.store.install_poster(self.key, JPEG))
        self.assertTrue(self.call("delete")["deleted"])
        self.assertFalse(self.art.exists())
        self.assertFalse(late.install_poster(self.key, JPEG))
        self.assertFalse(late.archive(self.row))
        self.assertFalse(self.art.exists())
        self.assertEqual(self.call("list")["items"], [])
        with self.assertRaises(BridgeError) as err:
            self.call("poster")
        self.assertEqual(err.exception.code, "NOT_FOUND")

    def test_evict_only_displaced_ticket_art(self):
        with patch.object(diary, "MAX_ITEMS", 2):
            second = ticket(2)
            self.assertTrue(self.store.install_poster(self.key, JPEG))
            self.assertTrue(self.store.archive(second))
            self.assertTrue(self.store.install_poster(second["id"], JPEG))
            self.assertTrue(self.store.archive(ticket(3)))
            self.assertFalse(self.art.exists())
            self.assertFalse(self.store.install_poster(self.key, JPEG))
            self.assertEqual(diary_posters.read(self.home, second["id"]), JPEG)
            self.assertEqual(len(diary_posters.list_names(self.home)), 1)

    def test_disabled_while_capture_pending_and_poster_write_failure(self):
        late = diary.Diary(self.home)
        self.store.request("diary.prefs", {"enabled": False})
        self.assertFalse(late.install_poster(self.key, JPEG))
        self.assertFalse(self.art.exists())
        self.store.request("diary.prefs", {"enabled": True})
        before = self.index.read_bytes()
        self.assertFalse(self.store.install_poster(self.key, b"not a picture"))
        with patch.object(diary_posters, "write", return_value=False):
            self.assertFalse(self.store.install_poster(self.key, JPEG))
        self.assertEqual(self.index.read_bytes(), before)
        self.assertFalse(self.call("get")["poster"])
        self.assertFalse(self.art.exists())

    def test_index_write_failure_cleans_uncommitted_image_and_retains_old_art_on_failed_delete(self):
        before = self.index.read_bytes()
        with patch.object(queue_store, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(BridgeError):
                self.store.install_poster(self.key, JPEG)
        self.assertFalse(self.art.exists())
        self.assertEqual(self.index.read_bytes(), before)
        self.assertTrue(self.store.install_poster(self.key, JPEG))
        with patch.object(queue_store, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(BridgeError):
                self.call("delete")
        self.assertTrue(self.call("get")["poster"])
        self.assertEqual(self.art.read_bytes(), JPEG)

    def test_moment_requires_exact_recorded_timestamp_kind_and_private_identity(self):
        args = dict(id=self.key, pos=8.25, kind="resonance")
        self.assertEqual(self.store.moment_key(args), ("url", self.media))
        self.assertEqual(self.store.moment_key(dict(args, kind="high", pos=512, confirm=True)),
                         ("url", self.media))
        for change in (dict(kind="high"), dict(pos=8.251), dict(id=ticket(2)["id"])):
            self.assertIsNone(self.store.moment_key(dict(args, **change)))
        for bad in (dict(kind="note"), dict(pos=float("nan")), dict(pos=-1), dict(pos=True),
                    dict(confirm=1), dict(id="../m"), dict(path="film.mkv"), dict(media_key=self.media)):
            with self.assertRaises(BridgeError) as err:
                self.store.moment_key(dict(args, **bad))
            self.assertEqual(err.exception.code, "BAD_REQUEST")
        for n, options in enumerate(({}, dict(media_key=self.media, film_s=8.25),
                                     dict(media_key=self.media, kind="library")), 2):
            item = ticket(n, **options)
            self.assertTrue(self.store.archive(item))
            self.assertIsNone(self.store.moment_key(dict(args, id=item["id"])))
        for key, value in (("media_key", "private-name.mkv"), ("poster", 1), ("poster", "true")):
            with self.assertRaises(BridgeError):
                self.store.archive({**self.row, key: value})


class Revisit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "profile"
        self.path = self.root / "private-name.mkv"
        self.path.write_bytes(b"synthetic fixture")
        self.b = SimpleNamespace(
            store=queue_store.QueueStore(str(self.home)), history=history.History(self.home),
            _bookmarks=history.Bookmarks(self.home), item_id=None, _poster_private=False, pos=0, entry=3, plugins={},
            frame_ready=True, live_window=SimpleNamespace(live=False), engine="mpv", _local_names=False,
            emit_entry=Mock(), is_substitute=Mock(return_value=False), trusted=Mock(return_value=True),
            play=AsyncMock(return_value={"ok": True}), poster_service=Mock())
        self.journal = WatchJournal(self.b)

    def watched(self, path=None):
        path = path or str(self.path)
        self.b.m = {"path": path, "duration": 100}
        self.b._share_source = self.b.entry, path, path
        self.journal.begin()
        self.journal.current["moments"].append(dict(kind="resonance", pos=8.25, peers=["阿屿"]))
        self.journal.finish(ended=True)
        return dict(id=self.journal.current["id"], pos=8.25, kind="resonance")

    def add(self, path=None):
        row = queue_store.make_item({"input": path or str(self.path), "start_pos": 53})
        return self.b.store.add([row])["ids"][0]

    async def test_no_play_until_explicit_confirmation_and_no_title_guessing(self):
        other = self.root / "other" / self.path.name
        other.parent.mkdir()
        other.write_bytes(self.path.read_bytes())
        self.add(str(other))
        payload = self.watched()
        self.assertFalse((await self.journal.revisit(payload))["available"])
        self.add()
        preview = await self.journal.revisit(payload)
        self.assertEqual(preview, dict(available=True, source="queue", pos=8.25))
        self.b.play.assert_not_awaited()
        for change in ({"pos": 8.5}, {"kind": "high"}):
            self.assertFalse((await self.journal.revisit(dict(payload, confirm=True, **change)))["available"])
        self.b.play.assert_not_awaited()
        await self.journal.revisit(dict(payload, confirm=True))
        item = dict(history.item_for(str(self.path)), start_pos=8.25)
        self.b.play.assert_awaited_once_with(item, "entry:desktop", keep=False)

    async def test_history_highlights_keep_seconds_only_and_refresh_after_watch(self):
        item = history.item_for(str(self.path))
        media = history.media_id(history.key_of(item))
        self.b.history.begin(item)
        self.b.history.track(60, 100)
        self.b.history.end()
        self.b._bookmarks.add(media, 15.75, "private-note", True)
        self.b._bookmarks.add(media, 25, "private-bookmark", False)
        self.b._bookmarks.add(media, 120, "private-overrun", True)
        payload = self.watched()
        self.b._bookmarks.add(media, 55, "private-late", True)
        self.journal.bookmarks_changed(media)
        raw = (self.home / diary.FILENAME).read_text("utf8")
        self.assertNotIn("private-", raw)
        self.assertNotIn(self.root.name, raw)
        row = json.loads(raw)["items"][0]
        self.assertEqual([m["pos"] for m in row["moments"] if m["kind"] == "high"], [15.75, 55])
        args = dict(payload, pos=15.75, kind="high")
        self.assertEqual(await self.journal.revisit(args), dict(available=True, source="history", pos=15.75))
        self.b.history.enabled = False
        self.assertFalse((await self.journal.revisit(dict(args, confirm=True)))["available"])
        self.b.play.assert_not_awaited()
        self.b.history.enabled = True
        await self.journal.revisit(dict(args, confirm=True))
        self.b.play.assert_awaited_once_with(dict(item, start_pos=15.75), "entry:desktop", keep=False)

    async def test_confirmation_rechecks_queue_file_identity_and_presence(self):
        key = self.add()
        payload = self.watched()
        self.assertTrue((await self.journal.revisit(payload))["available"])
        confirm = dict(payload, confirm=True)
        self.b.store.remove(key)
        self.assertFalse((await self.journal.revisit(confirm))["available"])
        self.add()
        self.assertTrue((await self.journal.revisit(payload))["available"])
        self.path.write_bytes(b"a different movie")
        self.assertFalse((await self.journal.revisit(confirm))["available"])
        self.path.unlink()
        self.assertFalse((await self.journal.revisit(confirm))["available"])
        self.b.play.assert_not_awaited()

    async def test_deleted_ticket_during_disk_match_aborts_pending_play(self):
        self.add()
        payload = self.watched()
        lookup = watch_journal._match

        def remove_first(*args):
            found = lookup(*args)
            diary.Diary(self.home).request("diary.delete", {"id": payload["id"]})
            return found

        with patch.object(watch_journal, "_match", side_effect=remove_first):
            self.assertFalse((await self.journal.revisit(dict(payload, confirm=True)))["available"])
        self.b.play.assert_not_awaited()

    async def test_untrusted_and_damaged_indexes_fail_closed_without_repair(self):
        self.add()
        payload = dict(self.watched(), confirm=True)
        outside = self.root / "unrelated-index"
        queue = Path(self.b.store.path)
        outside.hardlink_to(queue)
        self.assertFalse((await self.journal.revisit(payload))["available"])
        outside.unlink()
        queue.write_bytes(b"invalid")
        self.assertFalse((await self.journal.revisit(payload))["available"])
        self.assertEqual(queue.read_bytes(), b"invalid")
        self.b.play.assert_not_awaited()

    async def test_public_page_rechecks_trust_and_engine_without_url_in_reply(self):
        self.add(YT)
        payload = self.watched(YT)
        self.assertEqual(await self.journal.revisit(payload), dict(available=True, source="queue", pos=8.25))
        self.assertNotIn(YT, (self.home / diary.FILENAME).read_text("utf8"))
        confirm = dict(payload, confirm=True)
        self.b.engine = "vlc"
        self.assertFalse((await self.journal.revisit(confirm))["available"])
        self.b.engine = "mpv"
        self.b.trusted.return_value = False
        self.assertFalse((await self.journal.revisit(confirm))["available"])
        self.b.play.assert_not_awaited()

    async def test_signed_and_private_sources_never_capture_or_replay(self):
        signed = "https://private.invalid/private-name.mp4?token=private-secret"
        for field, value, path in (("_poster_private", True, str(self.path)),
                                   ("is_substitute", lambda: True, str(self.path)),
                                   ("_poster_private", False, signed)):
            with patch.object(self.b, field, value):
                payload = self.watched(path)
                self.assertFalse((await self.journal.revisit(dict(payload, confirm=True)))["available"])
        self.b.poster_service.assert_not_called()
        self.b.play.assert_not_awaited()
        self.assertNotIn("private-", (self.home / diary.FILENAME).read_text("utf8"))


if __name__ == "__main__":
    unittest.main()
