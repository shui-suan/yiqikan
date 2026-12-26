"""Privacy and clock behavior for mixed desktop/server versions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import BridgeError, as_pos, validate_item
from yqk.plugins.sync import SyncPlugin
from yqk.server import Server, Member, Room
from yqk.sleep_timer import SleepTimer


class Reports(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.room = room = Room("friends")
        self.m = m = Member(Mock(), "观众", "m")
        room.members[m.name] = room.owner = m
        m.room = room
        room.items = [{"id": 1, "kind": "url", "uri": "https://example.org/video?a=shown"},
                      {"id": 2, "kind": "file", "name": "#abcde"}]
        room.current = 1
        self.sample = dict(item=1, pos=20, paused=False, buffering=True, synced=True,
                           file=dict(name="https://personal.example/?q=private", size=32, dur=210))

    def report(self, **changes):
        self.server._on_report(self.m, dict(self.sample, **changes))
        return self.m.report

    def test_ignore_non_current_or_non_viewer_metadata_from_older_clients(self):
        for kw in (dict(item=None), dict(item=2), dict(loading=1), dict(missing=1),
                   dict(view="away"), dict(view="waiting"), dict(view="catching_up")):
            with self.subTest(data=kw):
                record = self.report(**kw)
                self.assertIsNone(record["file"])
                self.assertIsNone(record["pos"])
                self.assertIsNone(record["item"])
                self.assertFalse(record["buffering"] or record["synced"])
                self.assertNotIn("personal.example", str(self.room.members_msg()))
        self.room.current = None
        self.assertIsNone(self.report(item=None)["file"])

    def test_public_item_is_the_only_source_of_names(self):
        self.assertEqual(self.report()["file"], {"name": "example.org", "size": 32, "dur": 210})
        self.assertNotIn("?a=shown", str(self.m.public()))
        self.room.current = 2
        self.assertEqual(self.report(item=2)["file"]["name"], "#abcde")
        self.assertNotIn("personal", str(self.m.public()))

    def test_remove_current_rejects_late_controls_and_eof_even_after_undo(self):
        r, srv, m = self.room, self.server, self.m
        srv._on_ctl(m, dict(item=1, op="play", pos=20))
        old_rev = r.rev
        srv._on_pl_remove(m, dict(id=1))
        self.assertEqual((r.current, r.paused, r.pos), (None, True, 0))
        self.assertEqual([row["id"] for row in r.items], [2])
        srv._on_trash(m, dict(op="restore", id=1))
        srv._on_ctl(m, dict(op="play", pos=20))          # older clients omit item
        srv._on_ctl(m, dict(item=1, op="seek", pos=20, rev=old_rev))
        srv._on_pl_next(m, {"autoplay": True, "from": 1})
        self.report(ended=True, auto_next=True, rev=old_rev)
        self.assertEqual((r.current, r.paused, r.pos, r.rev), (None, True, 0, old_rev + 1))
        self.assertEqual([row["id"] for row in r.items], [1, 2])
        self.assertTrue(r.items[0]["played"])
        srv._on_pl_select(m, dict(id=1))
        srv._on_ctl(m, dict(item=1, op="play", pos=20, rev=old_rev))
        self.assertTrue(r.paused)
        srv._on_ctl(m, dict(item=1, op="play", pos=0, rev=r.rev))
        self.assertFalse(r.paused)

    def test_monotonic_uptime_is_not_a_video_position(self):
        with patch("yqk.server.now", return_value=20_000_000):
            self.assertEqual(self.report(at=19_999_999.8)["at"], 19_999_999.8)
            self.assertEqual(self.report(at=float("inf"))["at"], 20_000_000)
            self.assertEqual(self.report(at=10**500)["at"], 20_000_000)
        self.assertIsNone(as_pos(10**500))
        self.assertIsNone(as_pos(20_000_000))

    def test_title_filter_on_both_ends(self):
        sync = SyncPlugin()
        sync.items = self.room.items
        sync.current = sync.loaded_item = 1
        sync.net = Mock(connected=True)
        sync.private = sync._between_files = False
        sync.loading, sync.joined = None, True
        uri = self.room.items[0]["uri"]
        sync.m = {"path": uri}
        for title in (r"C:\private\file.mkv", "路径 D:\\私人影片\\文件.mkv", "/home/private/video.mp4",
                      r"\\host\private\video.mkv", "https://stream.example/video?login=secret", "video?a=shown"):
            sync.m["media-title"] = title
            sync._maybe_title()
            sync.net.send.assert_not_called()
            self.server._on_pl_title(self.m, dict(id=1, title=title))
            self.assertNotIn("title", self.room.items[0])
            self.assertNotIn("title", validate_item(dict(kind="url", uri=uri, title=title)))
        sync.m["media-title"] = "片名"
        sync.m["path"] = "https://other.example/private"
        sync._maybe_title()
        sync.net.send.assert_not_called()
        sync.m["path"] = uri
        sync._maybe_title()
        sync.net.send.assert_called_once_with({"t": "pl_title", "id": 1, "title": "片名"})


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        s = self.sync = SyncPlugin()
        ctx = Mock()
        ctx.bridge.m = {"path": "https://public.example/old", "pause": True}
        ctx.bridge.cfg.str.return_value = "room"
        ctx.bridge.cfg.bool.return_value = False
        ctx.bridge.cfg.list.return_value = []
        ctx.bridge.mpv.set = AsyncMock()
        ctx.bridge.loading = ctx.bridge._short_open = None
        ctx.bridge.entry = 42
        ctx.bridge.sleep_timer = SleepTimer(ctx.bridge)
        ctx.bridge.frame_ready = True
        ctx.bridge.live_window.live = False
        ctx.bridge.m["duration"] = 120
        ctx.bridge.stop_removed = AsyncMock()
        ctx.bridge.mpv.path = ""
        await s.on_enable(ctx)
        s._desktop = s.entered = True
        s.net = Mock(connected=True)
        s.net.to_local.return_value = 0
        s._apply = AsyncMock()
        s._list_changed = s._changed = Mock()
        s.current = s.loaded_item = 7
        s.synced = True
        s.items = [dict(kind="url", id=7, uri=s.m["path"])]

    async def test_lookup_tracks_replacement_move_removal_and_reused_id(self):
        s = self.sync
        first = s._current_item()
        other = dict(first, id=3)
        replacement = dict(first, title="new metadata")
        s.items = [other, replacement]
        self.assertIs(s._current_item(), replacement)
        s.items.reverse()
        self.assertIs(s._current_item(), replacement)
        s.items = [other]
        self.assertIsNone(s._current_item())
        s.items = [first]
        self.assertIs(s._current_item(), first)
        s.current = None
        self.assertIsNone(s._current_item())

    async def test_room_updates_ignore_clock_and_lag_jitter_but_keep_actual_values(self):
        s = self.sync
        del s._changed  # exercise the real event filter
        s.joined = True
        s._room_session = "first"
        s.members = {"guest": {"item": 7}}
        s.lags = {"guest": 3.1}
        s._changed()
        send = s.ctx.emit_plugin_event
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1]["members"][0]["lag"], 3.1)
        s.lags["guest"] = 3.2
        s.rs["pos"] += 1
        s._changed()
        send.assert_called_once()
        s.lags["guest"] = 3.4
        s._changed()
        self.assertEqual(send.call_args.args[1]["members"][0]["lag"], 3.4)
        s.rs["rev"] += 1
        s._changed()
        s._room_session = "rejoined"
        s._changed()
        s.members["guest"]["ready"] = True
        s._changed()
        self.assertEqual(send.call_count, 5)

    async def test_desktop_share_needs_a_valid_selection_in_the_same_room(self):
        s = self.sync
        s.joined = True
        s._room_session = "new"
        s.bridge.share_source.return_value = "https://public.example/picked"
        for args in ({}, {"entry": 1}, {"entry": True}, {"entry": None, "room_session": "new"},
                     {"entry": 1, "room_session": "old"}, {"id": None}, {"id": ""},
                     {"id": 1}, {"id": "one", "item_id": "two"}, {"id": "a", "entry": 1},
                     {"item_id": [], "id": "two"}, {"item_id": "xx", "room_session": "old"}):
            with self.subTest(args=args), self.assertRaises(BridgeError):
                await s.on_call("room.share", args)
        s.bridge.share_source.assert_not_called()
        s.net.send.assert_not_called()
        await s.on_call("room.share", dict(entry=1, room_session="new", play_now=False))
        s.bridge.share_source.assert_called_once_with(1)
        sent = s.net.send.call_args.args[0]
        self.assertTrue(sent["queue_only"])
        self.assertEqual(sent["items"], [dict(kind="url", uri="https://public.example/picked")])
        for name in ("room_session", "entry", "local_path", "item_id"):
            self.assertNotIn(name, sent)

    async def test_delayed_actions_cannot_target_another_room_with_reused_ids(self):
        s = self.sync
        s.joined = True
        s._room_session = "new"
        for command in ("trash_restore", "remove", "add", "add_files", "chat", "select"):
            with self.subTest(command=command), self.assertRaises(BridgeError) as error:
                await s.on_call("room." + command, dict(room_session="old", id=7, text="Only them"))
            self.assertEqual(error.exception.code, "STALE_ROOM")
        s.net.send.assert_not_called()

    async def test_guarded_playback_intent_never_changes_another_room_or_film(self):
        s = self.sync
        s.joined, s._room_session = True, "new"
        for session, item in ((None, None), ("old", "7"), ("new", "6")):
            for action in ("seek", "rate", "pause", "play", "boost", "toggle_pause"):
                with self.subTest(session=session, item=item, action=action), self.assertRaises(BridgeError) as error:
                    await s.on_intercept_command("control." + action, {
                        "scope": "room", "rate": 1.25, "pos": 18, "room_session": session,
                        "room_item_id": item}, "entry:desktop")
                self.assertEqual(error.exception.code, "STALE_ROOM")
        s.net.send.assert_not_called()
        self.assertTrue(await s.on_intercept_command("control.seek", {
            "room_session": "new", "room_item_id": "7", "pos": 16, "scope": "room"}, "entry:desktop"))
        self.assertEqual(s.net.send.call_args.args[0]["item"], 7)

    async def test_desktop_personal_open_keeps_legacy_mpv_preference_local(self):
        s = self.sync
        s.joined = True
        s.cfg.bool.return_value = True
        await s._user_load("https://public.example/personal?secret=keep-local")
        self.assertTrue(s.private)
        s.net.send.assert_not_called()

    async def test_snapshot_resumes_same_item(self):
        s = self.sync
        await s._on_snapshot(dict(current=7, items=[dict(s.items[0], title="片名")]))
        s._apply.assert_awaited_once_with("snapshot")
        self.assertTrue(s._on_current())

    async def test_reconnect_after_room_advanced_keeps_only_armed_episode(self):
        s = self.sync
        timer = s.bridge.sleep_timer
        await timer.command("set", {"mode": "episode", "entry": 42})
        new = dict(kind="url", id=8, uri="https://new.example/watch")
        await s._on_snapshot(dict(current=8, items=[s.items[0], new]))
        self.assertTrue(s.private)
        self.assertTrue(timer.for_entry(42))
        self.assertEqual(s.current, 8)
        self.assertIsNone(s.loaded_item)
        self.assertFalse(s._on_current())
        s._apply.assert_not_awaited()
        s.mpv.set.assert_not_awaited()
        s._report(52)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])

    async def test_reused_id_requires_fresh_domain_consent(self):
        s = self.sync
        s.bridge.trusted.return_value = False
        s._follow_selection = 7
        s._failed = {"id": 7}
        new = dict(kind="url", id=7, uri="https://new.example/watch")
        await s._on_snapshot(dict(current=7, items=[new]))
        s._apply.assert_not_awaited()
        self.assertFalse(s._on_current())
        self.assertFalse(s._follow_selection)
        self.assertIsNone(s._failed)
        self.assertEqual(s.pending_untrusted["uri"], new["uri"])
        s._report(52)
        self.assertIsNone(s.net.send.call_args.args[0]["pos"])

    async def test_removed_selection_during_reconnect_invalidates_inflight_load(self):
        s = self.sync
        s.loading = {"id": 7, "target": s.m["path"]}
        s.loaded_item = None
        s.after_load = True
        await s._on_snapshot(dict(current=None, items=[]))
        self.assertIsNone(s.loading)
        self.assertFalse(s.after_load)
        self.assertFalse(s.synced)
        s.mpv.set.assert_awaited_once_with("start", "none")
        s.bridge.stop_removed.assert_awaited_once_with({"id": 7, "target": s.m["path"]})

    async def test_legacy_server_selecting_neighbor_on_remove_waits_for_consent(self):
        s = self.sync
        s.joined, s.follow_pref = True, "always"
        replacement = dict(id=8, kind="url", uri="https://public.example/next")
        await s._on_playlist(dict(current=8, items=[replacement], cause="remove"))
        s.bridge.stop_removed.assert_awaited_once_with(None)
        self.assertTrue(s.waiting)
        self.assertIsNone(s.loaded_item)
        self.assertIsNone(s.loading)
        s.bridge.trusted.assert_not_called()

    async def test_clear_while_replaying_stops_the_same_room_entry(self):
        s = self.sync
        s.bridge.entry = 17
        await s._on_private_open()
        self.assertTrue(s.private)
        await s._on_playlist(dict(current=None, items=[], cause="clear"))
        s.bridge.stop_removed.assert_awaited_once_with(None)
        self.assertTrue(s.waiting)

    async def test_independently_opened_copy_survives_room_removal(self):
        s = self.sync
        s.bridge.entry = 17
        await s._on_private_open()
        s.bridge.entry = 18
        await s._on_mpv(dict(event="start-file", playlist_entry_id=18))
        await s._on_file_loaded(s.m["path"], "entry:desktop")
        s._hold = 1.0
        await s._on_playlist(dict(current=None, items=[], cause="clear"))
        s.bridge.stop_removed.assert_not_awaited()
        self.assertTrue(s.private)
        self.assertEqual(s._hold, 1.0)

    async def test_review_stays_private_even_if_id_reused(self):
        s = self.sync
        s.private = True
        s._failed = {"id": 7}
        new = dict(kind="url", id=7, uri="https://new.example/watch")
        await s._on_snapshot(dict(current=7, items=[new]))
        self.assertTrue(s.private)
        s._apply.assert_not_awaited()
        self.assertIsNone(s._failed)
        self.assertIsNone(s.loaded_item)
        s.bridge.trusted.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
