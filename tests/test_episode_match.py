"""Only user-selected sibling files may become local, single-use episode suggestions."""
import asyncio
import ctypes
from contextlib import nullcontext
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))

from yqk import episode_match as match
from yqk import history as hist
from yqk.common import BridgeError
from yqk.local_inputs import scan_playlist
from yqk.local_video import local_path_key, long_local_path, scan_folder
from yqk.media import same_target
from yqk.plugins.sync import SyncPlugin
from yqk.queue_store import QueueStore, make_item, same_media


class Pairing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-episode-private-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "private folder"
        self.root.mkdir()
        self.path = self.root / "[组 B] 另一版本 S03E13.mkv"
        self.other = self.root / "[组 B] 另一版本 s03e14.mp4"
        self.path.write_bytes(b"video")
        self.other.write_bytes(b"second")
        self.session = "local-room"
        self.tokens = {}
        self.current, self.next = self.room(1), self.room(2)
        self.match = match.EpisodeMatch.bind(self.session, self.current, str(self.path))
        self.assertIsNotNone(self.match)

    def room(self, number, folder="private parent"):
        hint = match.episode_hint("片名 第%02d集.mp4" % number, self.tokens, folder=folder)
        return dict(kind="file", id=number, name="#abcdef0123456789", size=234, **hint)

    def test_public_hint_has_no_folder_or_title_and_is_not_cross_room_stable(self):
        first = match.episode_hint("EP01.mkv", self.tokens, folder="private")
        self.assertEqual(set(first), {"series_id", "episode"})
        self.assertRegex(first["series_id"], r"^[a-f0-9]{16}$")
        self.assertEqual(first["series_id"], match.episode_hint("ep2.mp4", self.tokens, folder="private")["series_id"])
        self.assertNotEqual(first, match.episode_hint("EP01.mkv", {}, folder="private"))
        self.assertNotEqual(first, match.episode_hint("EP01.mkv", self.tokens, folder="elsewhere"))
        for bad in ("全片.mkv", "../EP1.mp4", "剧.EP01-02.mkv", "剧.EP02 SP.mkv", "片名 1080p.mp4", "EP01.srt",
                    "EP01E02.mp4", "片名 2026.mkv", "#6789123456701234", "预告 EP01.mp4", "EP000.mp4", 5):
            self.assertEqual(match.episode_hint(bad, self.tokens), {}, bad)
        with patch.object(match, "_MAX_GROUPS", 1):
            self.assertEqual(match.episode_hint("brand new EP01.mkv", self.tokens), {})

    def test_explicit_one_time_confirmation_and_episode_offset(self):
        found = self.match.suggest(self.session, self.next)
        self.assertEqual(found.title, self.other.name)
        self.assertEqual(found.episode, 14)
        self.assertNotIn("private", json.dumps(found._asdict()))
        for session, item, token in (
                ("other", self.next, found.token), (self.session, self.room(3), found.token),
                (self.session, dict(self.next, id=4), found.token), (self.session, self.next, "guess"),
                (self.session, dict(self.next, size=901), found.token), (self.session, self.next, str(self.path))):
            self.assertIsNone(self.match.confirm(session, item, token))
        self.assertEqual(self.match.confirm(self.session, self.next, found.token), str(self.other))
        self.assertIsNone(self.match.confirm(self.session, self.next, found.token))

    def test_release_tags_and_season_are_not_episode_numbers(self):
        for first, second in (("星光 第2季 第１集.mkv", "星光 第2季 第02集.mp4"),
                              ("[Team A] Story - 01 (1080p) [cdef8901].mkv",
                               "[Team A] Story - 02 (720p) [aa89ff12].mkv"),
                              ("Name S01E01-1080p.mkv", "Name S01E02-1080p.mkv")):
            a, b = (match.episode_hint(s, self.tokens) for s in (first, second))
            self.assertEqual((a["episode"], b["episode"]), (1, 2))
            self.assertEqual(a["series_id"], b["series_id"])
        a, b = (match.episode_hint("星光 第%d季 第1集.mkv" % n, self.tokens) for n in (1, 2))
        self.assertNotEqual(a["series_id"], b["series_id"])

    def test_stale_timeout_change_and_replay(self):
        for action in ("episode", "timeout", "replace"):
            found = self.match.suggest(self.session, self.next)
            if action == "episode":
                self.match.invalidate()
            elif action == "replace":
                self.other.write_bytes(b"changed on disk")
            timer = patch.object(match.time, "monotonic", return_value=10**12) if action == "timeout" else nullcontext()
            with timer:
                self.assertIsNone(self.match.confirm(self.session, self.next, found.token))

    def test_season_numbers_and_multi_episode_ranges_never_offer_a_single_episode(self):
        for name in ("片名第2季", "Series S02", "Series Season 2", "剧 第3集至04集", "剧 第3集-04集",
                     "Show E03—04", "Show E03–04", "Show Episode 3 to 4", "剧 第03话、04话"):
            with self.subTest(name=name):
                self.assertEqual(match.episode_hint(name + ".mkv", self.tokens), {})
        self.assertEqual(match.episode_hint("片名第2季第3集.mkv", self.tokens)["episode"], 3)

    def test_corrupt_room_metadata_never_triggers_a_scan(self):
        with patch("os.scandir", side_effect=AssertionError("unexpected scan")):
            for key, bad in (("size", True), ("size", []), ("size", 2 ** 53),
                             ("size", -1), ("id", 2 ** 53), ("id", True)):
                with self.subTest(key=key, value=bad):
                    self.assertIsNone(self.match.suggest(self.session, dict(self.next, **{key: bad})))
        for by in (None, [], "", " ", "a\nb"):
            first = dict(kind="file", id=10, name="片名 01.mkv", by=by)
            self.assertIsNone(match.EpisodeMatch.bind(self.session, first, str(self.path)))

    def test_file_changed_in_place_while_being_checked(self):
        found = self.match.suggest(self.session, self.next)
        check = match.checked_file

        def during_probe(path, extensions):
            result = check(path, extensions)
            self.other.write_bytes(b"#EXTM3U\nhttps://invalid.example/stream")
            return result

        with patch.object(match, "checked_file", side_effect=during_probe):
            self.assertIsNone(self.match.confirm(self.session, self.next, found.token))

    def test_stalled_confirm_cannot_consume_a_newer_offer(self):
        old = self.match.suggest(self.session, self.next)
        start, finish = threading.Event(), threading.Event()
        original = self.match._find
        result = []

        def wait(number):
            if threading.current_thread() is worker:
                start.set()
                finish.wait(5)
            return original(number)

        with patch.object(self.match, "_find", side_effect=wait):
            worker = threading.Thread(target=lambda: result.append(
                self.match.confirm(self.session, self.next, old.token)))
            worker.start()
            try:
                self.assertTrue(start.wait(3))
                self.assertIsNone(self.match.confirm(self.session, self.next, old.token))
                self.match.invalidate()
                current = self.match.suggest(self.session, self.next)
            finally:
                finish.set()
                worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, [None])
        self.assertEqual(self.match.confirm(self.session, self.next, current.token), str(self.other))

    def test_disconnected_disk_consumes_old_offer_and_new_scan_recovers(self):
        found = self.match.suggest(self.session, self.next)
        with patch("os.scandir", side_effect=OSError(str(self.root))):
            self.assertIsNone(self.match.confirm(self.session, self.next, found.token))
            self.assertIsNone(self.match.suggest(self.session, self.next))
        self.assertIsNone(self.match.confirm(self.session, self.next, found.token))
        self.assertIsNotNone(self.match.suggest(self.session, self.next))

    def test_selection_change_during_slow_disk_check(self):
        start, ready = threading.Event(), threading.Event()
        original = self.match._find
        def wait(number):
            start.set()
            ready.wait(5)
            return original(number)

        with patch.object(self.match, "_find", side_effect=wait):
            results = []
            t = threading.Thread(target=lambda: results.append(self.match.suggest(self.session, self.next)))
            t.start()
            self.assertTrue(start.wait(3))
            self.match.invalidate()
            ready.set()
            t.join(5)
        self.assertEqual(results, [None])

    def test_other_or_ambiguous_items_do_not_probe_user_disk(self):
        with patch("os.scandir", side_effect=AssertionError("unexpected scan")):
            for item in (dict(self.next, episode=True), dict(self.next, episode=-4),
                         dict(self.next, episode="2"), dict(self.next, episode=100000),
                         dict(self.next, kind="url"), dict(self.next, series_id="not a group"),
                         self.room(2, folder="unrelated"), dict(self.next, name="../EP2.mkv"),
                         self.current, dict(kind="file", name="#abc", id=2), None):
                self.assertIsNone(self.match.suggest(self.session, item))
            self.assertIsNone(self.match.suggest("another-room", self.next))

    def test_raw_fallback_same_submitter_and_series_only(self):
        first = dict(kind="file", id=10, name="片名 01.mkv", by="甲")
        second = dict(first, id=11, name="片名 02.mkv")
        pair = match.EpisodeMatch.bind(self.session, first, str(self.path))
        self.assertTrue(pair.suggest(self.session, second))
        for bad in (dict(second, by="乙"), dict(second, name="另一部 02.mkv")):
            self.assertIsNone(pair.suggest(self.session, bad))
        for bad in ("#ab0123", "#123.mkv", "本机影片 #007.mp4", "01.mkv", "EP01.mkv", "TV01.mp4", "CCTV5.ts"):
            self.assertIsNone(match.EpisodeMatch.bind(self.session, dict(first, name=bad), str(self.path)), bad)

    def test_no_tie_breaking_no_subdirs_or_playlist(self):
        wrong = self.root / "[组 B] 另一版本 s03e14.mkv"
        wrong.write_bytes(b"third")
        self.assertIsNone(self.match.suggest(self.session, self.next))
        wrong.unlink()
        with patch.object(match, "MAX_ENTRIES", 1):
            self.assertIsNone(self.match.suggest(self.session, self.next))
        nested = self.root / "subfolder"
        nested.mkdir()
        shutil.copyfile(self.other, nested / self.other.name)
        self.other.write_bytes(b"#EXTM3U\nhttps://example.org/stream")
        self.assertIsNone(self.match.suggest(self.session, self.next))
        self.other.unlink()
        for name in ("[组 B] 另一版本 S02E14.mkv", "[组 B] 另一版本 S03E15.mkv", "别的 S03E14.mkv"):
            (self.root / name).write_bytes(b"movie")
        self.assertIsNone(self.match.suggest(self.session, self.next))

    def test_changed_folder_identity(self):
        found = self.match.suggest(self.session, self.next)
        self.root.rename(self.base / "previous")
        self.root.mkdir()
        self.other.write_bytes(b"second")
        self.assertIsNone(self.match.confirm(self.session, self.next, found.token))
        self.assertIsNone(self.match.suggest(self.session, self.next))

    def test_symlink_and_hardlink_rejected(self):
        outside = self.base / "elsewhere.mkv"
        outside.write_bytes(b"other")
        self.other.unlink()
        os.link(outside, self.other)
        self.assertIsNone(self.match.suggest(self.session, self.next))
        self.other.unlink()
        try:
            self.other.symlink_to(outside)
        except OSError:
            self.skipTest("symbolic link creation unavailable")
        self.assertIsNone(self.match.suggest(self.session, self.next))

    def test_no_choice_outside_local_video(self):
        with patch("os.lstat") as check:
            for bad in (None, 1, "", "https://example.org/EP01.mp4", "//host/share/EP01.mkv",
                        str(self.root / ".." / "EP01.mp4"), "EP01.mkv", str(self.root / "EP01.m3u8")):
                self.assertIsNone(match.EpisodeMatch.bind(self.session, self.current, bad))
            check.assert_not_called()


class EpisodeBridge(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-episode-api-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        first = self.folder / "SECRET EP07.mkv"
        self.second = self.folder / "SECRET EP08.mkv"
        for movie in (first, self.second):
            movie.write_bytes(b"test")
        ctx = Mock()
        b = self.b = ctx.bridge
        b.cfg.str.return_value = "hash"
        b.cfg.list.return_value = []
        b.cfg.bool.return_value = False
        b.loading = None
        b.m = {"pause": True}
        b.mpv.set = AsyncMock()
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 42})
        b.post = lambda fn, *args: asyncio.create_task(fn(*args))
        b.is_substitute.return_value = False
        b.live_window.live = False
        b.end_pref = "stay"
        b._local_names = False
        s = self.sync = SyncPlugin()
        b.plugins = {"sync": s}
        await s.on_enable(ctx)
        s.net, s.joined, s._desktop = Mock(connected=True), True, True
        s.net.server_now.return_value = 15
        s._room_session = "private"
        s._room_features({"episode_match": True})
        s.items = [dict(id=n, kind="file", name="#%016x" % n, episode=n, series_id="a" * 16)
                   for n in (1, 2)]
        s.current = s.missing = 1
        s.rs.update(pos=11, rev=3)
        bound = await s.on_call("room.substitute", dict(room_session="private", room_item_id="1", path=str(first)))
        self.assertTrue((await bound)["substitute"])
        s._clear_substitute()
        s.current = s.missing = 2
        s.loading = None
        s.mpv.command.reset_mock()
        s._suggest_episode(s.items[1])
        for _ in range(100):
            if s._episode_offer:
                break
            await asyncio.sleep(.01)
        self.assertTrue(s.get_ui_state()["episode_available"])
        self.args = dict(room_session="private", room_item_id="2")

    async def test_only_the_private_query_can_return_a_basename(self):
        s = self.sync
        offer = (await s.on_call("room.episode_candidate", self.args))["candidate"]
        self.assertEqual(set(offer), {"episode", "token"})
        self.assertEqual(offer["episode"], 8)
        self.b._local_names = True
        visible = (await s.on_call("room.episode_candidate", self.args))["candidate"]
        self.assertEqual(visible, dict(offer, local_title=self.second.name))
        self.assertNotIn(str(self.folder), str(visible))
        s.mpv.command.assert_not_awaited()
        s.net.send.assert_not_called()
        for private in ("SECRET", offer["token"]):
            self.assertNotIn(private, str(s.get_ui_state()))
            self.assertNotIn(private, str(s.ctx.emit_plugin_event.call_args_list))
        s._room_features({})
        self.assertIsNone((await s.on_call("room.episode_candidate", self.args))["candidate"])

    async def test_confirm_is_bound_to_room_entry_token_and_matching_file(self):
        s = self.sync
        token = (await s.on_call("room.episode_candidate", self.args))["candidate"]["token"]
        args = dict(self.args, token=token)
        for fields in ({"token": "bad"}, {"path": str(self.second)}, {"room_item_id": "1"},
                       {"room_session": "other"}, {"token": None}):
            with self.assertRaises(BridgeError):
                await s.on_call("room.match_episode", dict(args, **fields))
        s.mpv.command.assert_not_awaited()
        response = await (await s.on_call("room.match_episode", args))
        self.assertTrue(response["substitute"])
        self.assertNotIn("SECRET", str(response))
        s.mpv.command.assert_awaited_once_with("loadfile", str(self.second), "replace")
        s.net.send.assert_not_called()
        with self.assertRaises(BridgeError):
            await s.on_call("room.match_episode", args)


@unittest.skipUnless(os.name == "nt", "requires a real Windows DOS alias")
class ShortPath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-dos-long-path-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.movie = self.base / "long folder name" / "episode 001 movie.mkv"
        self.movie.parent.mkdir()
        self.movie.write_bytes(b"movie")
        buf = ctypes.create_unicode_buffer(4097)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(self.movie), buf, len(buf))
        if not n or "~" not in buf.value:
            self.skipTest("DOS short names disabled on this volume")
        self.short = buf.value
        self.long = str(self.movie)
        self.assertNotEqual(self.short, self.long)
        self.a = make_item(dict(input=self.short))
        self.b = make_item(dict(input=self.long))
        self.store = QueueStore(str(self.base / "data"), "hash")

    def test_same_target_and_folder_reimport(self):
        self.assertEqual(long_local_path(self.short), self.long)
        self.assertTrue(same_target(self.short, self.long))
        self.assertTrue(same_media(self.a, self.b))
        self.assertEqual(hist.key_of(self.a), hist.key_of(self.b))
        self.assertEqual(self.store.add_playing(self.a), self.store.add_playing(self.b))
        self.assertEqual(self.store.add_folder(scan_folder(str(self.movie.parent)))["duplicates"], 1)
        self.assertEqual(len(self.store.load()["items"]), 1)

    def test_mixed_paths_playlist_order(self):
        first = self.store.add_playing(self.a)
        (self.movie.parent / "EP10.mkv").write_bytes(b"video")
        playlist = self.movie.parent / "order.m3u8"
        playlist.write_text("#EXTM3U\nEP10.mkv\n%s\n" % self.movie.name, encoding="utf8")
        added = self.store.add_folder(scan_playlist(str(playlist)))
        self.assertEqual((added["added"], added["duplicates"], added["total"]), (1, 1, 2))
        self.assertEqual(self.store.load()["items"][0]["id"], first)
        self.assertEqual(self.store.load()["items"][1]["name"], "EP10.mkv")

    def test_explicit_add_keeps_distinct_positions(self):
        self.store.add([self.b])
        self.assertEqual(self.store.add([self.a])["deduped"], [self.b["id"]])
        reply = self.store.add([dict(self.a, start_pos=30.)])
        self.assertEqual(reply["total"], 2)
        self.assertEqual(local_path_key(self.short), local_path_key(self.long))

    def test_same_filename_in_two_folders_and_explicit_replays_are_distinct(self):
        other = self.base / "different folder" / self.movie.name
        other.parent.mkdir()
        shutil.copyfile(self.movie, other)
        self.store.add([self.a])
        repeated = make_item(dict(input=self.short))
        different = make_item(dict(input=str(other)))
        reply = self.store.add([repeated, different])
        self.assertEqual(reply["deduped"], [])
        self.assertEqual(reply["total"], 3)
        self.assertFalse(same_media(self.a, different))
        self.assertFalse(same_target(self.short, str(other)))

    def test_old_history_alias_and_current_key_merge_when_rewatched(self):
        h = hist.History(self.store.dir)
        old = "f:" + os.path.normcase(self.short)
        rows = [dict(self.a, key=old, id=hist.id_of(old), pos=60, dur=600, updated=120)]
        self.base.joinpath("data").mkdir(exist_ok=True)
        hist.write_json(h.path, dict(v=1, items=rows))
        for path in (self.long, self.short):
            h.begin(hist.item_for(path))
            h.track(80, 600)
            h.note()
        self.assertEqual(len(h.load()), 1)
        self.assertEqual(h.load()[0]["key"], hist.key_of(self.b))
        self.assertEqual(h.load()[0]["pos"], 80)


if __name__ == "__main__":
    unittest.main()
