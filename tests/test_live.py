"""Rolling media, source isolation and the optional protocol-1 live extension."""
from pathlib import Path
import asyncio
import json
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError, decode, live_page
from yqk.config import Config
from yqk.live import LiveWindow, expose_variants, failure_hint, probe_before_start
from yqk.media import normalize_url
from yqk.mpvipc import MpvError
from yqk.server import Conn, Member, Room, Server

BILI = "https://live.bilibili.com/481?from=share"
FEED = "https://media.example.org/stream"
VOD = "https://media.example.org/film.m3u8"
DRY = {"eof": False, "idle": False, "underrun": True, "fw-bytes": 0,
       "cache-end": 5.25, "total-bytes": 64 * 1024 * 1024}


class Detection(unittest.IsolatedAsyncioTestCase):
    def test_public_channels_and_individual_replays(self):
        for url, channel in (
                ("https://m.twitch.tv/Some_Show/?referrer=private", "https://www.twitch.tv/some_show"),
                ("https://youtube.com/@show/live?si=secret", "https://www.youtube.com/@show/live"),
                ("https://m.youtube.com/@猫/live", "https://www.youtube.com/@%E7%8C%AB/live")):
            self.assertTrue(live_page(url))
            self.assertEqual(normalize_url(url), channel)
            self.assertTrue(live_page(channel))
        for url in ("https://www.twitch.tv/videos/1234", "https://www.twitch.tv/directory",
                    "https://clips.twitch.tv/post", "https://www.twitch.tv/user/clip/foo",
                    "https://www.twitch.tv:8443/post", "https://twitch.tv.evil/post",
                    "https://person@www.youtube.com/@name/live", "https://www.youtube.com/live/abcdefghijk",
                    "https://youtube.com/@named/live/past", "https://m.youtube.com/@u%2Flive"):
            self.assertFalse(live_page(url), url)
        self.assertTrue(probe_before_start(normalize_url("https://youtube.com/live/abcdefghijk")))

    async def test_extractor_flag_precedes_container_guess(self):
        url = "https://www.youtube.com/watch?v=abcdefghijk"
        for flag, fmt, expected in (("true", "multi/edl", True), ("false", "hls", False),
                                    (None, "hls", True), (None, "multi/edl", False)):
            obj = await self.detect({"metadata/by-key/ytdl_is_live": flag, "file-format": fmt}, url)
            self.assertEqual(obj.live, expected)
        obj = await self.detect({"metadata/by-key/ytdl_is_live": True, "file-format": "mp4"})
        self.assertFalse(obj.live)

    async def test_variant_support_is_optional_and_file_local(self):
        mpv = Mock(get=AsyncMock(return_value={}))
        options = []
        await expose_variants(mpv, "https://example.com/movie.mp4?name=live.m3u8", options)
        mpv.get.assert_not_called()
        for info in (None, {"set-from-commandline": True}, "no"):
            mpv.get.return_value = info
            await expose_variants(mpv, VOD, options)
        self.assertFalse(options)
        mpv.get.return_value = {"type": "Flag", "set-from-commandline": False}
        await expose_variants(mpv, VOD, options)
        self.assertEqual(options, ["flatten-editions=yes"])

    def test_error_hints_return_only_fixed_guidance(self):
        for reason, hint in (("This channel is offline", "未开播"), ("Sign in", "登录"),
                             ("Blocked in your country", "地区"), ("HTTP error 403", "过期")):
            event = dict(prefix="ytdl_hook", text="ERROR: " + reason + " https://example.org?secret")
            msg = failure_hint(event)
            self.assertIn(hint, msg)
            self.assertNotIn("secret", msg)
            self.assertIsNone(failure_hint(dict(event, prefix="other")))
        self.assertIsNone(failure_hint(dict(prefix="curl", text="Timeout")))

    async def test_live_trim_follows_elapsed_time_not_segment_size(self):
        window = LiveWindow()
        mpv = Mock(get=AsyncMock(return_value=4))
        with patch("yqk.live.now") as clock:
            for stamp, pos, expected in ((1, 10, 1.), (2, 11, 1.), (4, 11, 1.), (5, 12, 1.08),
                                         (12, 20.5, 1.04), (19, 27.9, 1.), (20, 5, 1.)):
                clock.return_value = stamp
                window.trim_rate = await window.edge_rate(mpv, pos)
                self.assertEqual(window.trim_rate, expected)
        self.assertEqual(mpv.get.await_count, 2)

    async def test_one_manifest_refresh_does_not_drain_the_next_segment(self):
        # A real 1.036 s wait left 1.3 s of forward cache on the observer
        # while another client caught up. Keep normal playback on this end.
        window = LiveWindow()
        mpv = Mock(get=AsyncMock(return_value=1.3))
        with patch("yqk.live.now") as clock:
            for stamp, pos in ((1.967, 5.7), (32.001, 35.7), (34.002, 36.7),
                               (35.004, 37.7), (36.009, 38.7)):
                clock.return_value = stamp
                self.assertEqual(await window.edge_rate(mpv, pos), 1.)
        mpv.get.assert_not_awaited()

    async def test_live_trim_needs_buffer_and_consecutive_evidence(self):
        window = LiveWindow()
        mpv = Mock(get=AsyncMock(return_value=.1))
        with patch("yqk.live.now") as clock:
            clock.return_value = 1
            self.assertEqual(await window.edge_rate(mpv, 0), 1.)
            for stamp in (10, 11, 12):
                clock.return_value = stamp
                self.assertEqual(await window.edge_rate(mpv, stamp - 10), 1.)
            mpv.get.return_value = 8
            clock.return_value = 13
            self.assertIsNone(await window.edge_rate(mpv, 3))
            self.assertEqual(await window.edge_rate(mpv, None), 1.)

    def test_ambiguous_streams_do_not_pass_old_clock_to_the_demuxer(self):
        for uri in (FEED, FEED + "?key=.mp4", VOD, FEED + ".M3U8?sig=test",
                    FEED + ".mpd", FEED + ".flv", FEED + ".ts"):
            self.assertTrue(probe_before_start(uri), uri)
        for uri in (None, "movie.m3u8", FEED + ".mp4?redirect=movie.m3u8",
                    "https://www.bilibili.com/video/BV1234567890/?p=2",
                    "https://www.bilibili.com/bangumi/play/ep123",
                    "https://www.youtube.com/watch?v=local"):
            self.assertFalse(probe_before_start(uri), uri)

    def test_room_pages_only(self):
        for uri in (BILI, "https://live.bilibili.com/blanc/1243/",
                    "HTTP://LIVE.BILIBILI.COM/h5/7?share_source=web#top"):
            self.assertTrue(live_page(uri), uri)
        for uri in (None, 1, {}, "http://[invalid", "file:///live.bilibili.com/1",
                    "https://live.bilibili.com.evil/123", "https://user@live.bilibili.com/1",
                    "https://live.bilibili.com:xx/1", "https://live.bilibili.com:9000/3",
                    "https://live.bilibili.com/record/123", "https://live.bilibili.com/0",
                    "https://live.bilibili.com/1/video", "https://live.bilibili.com/1%2F2",
                    "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2", VOD):
            self.assertFalse(live_page(uri), uri)

    def test_normalize_public_room_but_not_signed_origins_or_replays(self):
        for url in (BILI, "https://live.bilibili.com/blanc/481/?from=app",
                    "https://live.bilibili.com/h5/481?from=mobile"):
            self.assertEqual(normalize_url(url), "https://live.bilibili.com/481")
        for url in (VOD + "?order=5&signed=7", "https://live.bilibili.com/record/123?x=1"):
            self.assertEqual(normalize_url(url), url)

    async def detect(self, props, uri=FEED):
        self.mpv = Mock(get=AsyncMock(side_effect=props.get))
        stream = LiveWindow()
        await stream.identify(self.mpv, uri)
        return stream

    async def test_skip_local_and_known_page_probes(self):
        for uri, flag in ((BILI, True), (None, False), ("my.m3u8", False)):
            self.assertEqual((await self.detect({}, uri)).live, flag)
            self.mpv.get.assert_not_awaited()

    async def test_missing_metadata_does_not_turn_every_film_into_a_broadcast(self):
        for fmt, seekable, flag in (("flv", False, True), ("mpegts", False, True),
                                    ("flv", True, False), ("mpegts", None, False),
                                    ("mp4", False, False), ("matroska,webm", False, False),
                                    (None, None, False), ("dash", True, True), ("hls", False, True)):
            obj = await self.detect({"file-format": fmt, "seekable": seekable})
            self.assertEqual(obj.live, flag, fmt)
            self.assertFalse(obj.grew(99))

    async def test_rolling_window_with_positive_duration_and_seekable(self):
        cache = {"bof-cached": False, "eof": False, "cache-end": 7.8,
                 "seekable-ranges": [{"start": 5.07, "end": 7.65}]}
        props = {"file-format": "hls", "duration": 7.8, "seekable": True,
                 "demuxer-cache-state": cache}
        obj = await self.detect(props)
        self.assertTrue(obj.live)
        self.assertEqual(obj.opening_offset, 5.07)
        self.assertFalse(obj.grew(9))
        self.assertFalse((await self.detect(dict(props, start=5))).live)
        for diff in ({"bof-cached": True}, {"eof": True}, {"eof-cached": True},
                     {"cache-end": 6}, {"seekable-ranges": [{"start": 0}]},
                     {"seekable-ranges": [None]}, {"seekable-ranges": [{"start": True}]},
                     {"seekable-ranges": None}):
            stream = await self.detect({**props, "demuxer-cache-state": {**cache, **diff}}, VOD)
            self.assertFalse(stream.live, diff)
            self.assertIsNone(stream.opening_offset)

    async def test_long_gop_without_a_second_keyframe_yet(self):
        cache = {"bof-cached": False, "eof": False, "idle": False,
                 "cache-end": 23.7, "seekable-ranges": []}
        props = {"file-format": "hls", "duration": 23.7, "demuxer-cache-state": cache,
                 "start": "none", "time-pos": 20.0}
        obj = await self.detect(props)
        self.assertTrue(obj.live)
        self.assertEqual(obj.opening_offset, 20)
        for diff in ({"duration": 200}, {"time-pos": 0}, {"time-pos": None}, {"start": 20.0}):
            self.assertFalse((await self.detect({**props, **diff}, VOD)).live)

    async def test_short_feed_and_same_length_replay_with_nonzero_origin(self):
        cache = {"bof-cached": True, "eof": False, "idle": False, "cache-end": 2.7,
                 "seekable-ranges": [{"start": 0, "end": 1.9}]}
        props = {"file-format": "hls", "duration": 2.7, "demuxer-start-time": 9.0,
                 "demuxer-cache-state": cache}
        self.assertTrue((await self.detect(props)).live)
        for diff in ({"idle": True}, {"cache-end": 2.6}, {"eof": True}, {"eof-cached": True}):
            self.assertFalse((await self.detect({**props, "demuxer-cache-state": {**cache, **diff}})).live)
        self.assertFalse((await self.detect({**props, "demuxer-start-time": 0})).live)

    async def test_optional_probe_cannot_block_following_room_events(self):
        async def silent(name):
            await asyncio.sleep(5)
        stream = LiveWindow()
        mpv = Mock(get=AsyncMock(side_effect=silent))
        await asyncio.wait_for(stream.identify(mpv, FEED), 1)
        self.assertFalse(stream.live)

    async def test_vod_end_marker_has_priority_over_late_duration_update(self):
        stream = await self.detect({"file-format": "hls", "duration": 45,
                                    "demuxer-cache-state": {"eof-cached": True}}, VOD)
        self.assertFalse(stream.grew(46.1))
        self.assertFalse(stream.live)

    async def test_window_can_grow_once_after_file_loaded(self):
        for fmt in ("hls", "dash"):
            obj = await self.detect({"file-format": fmt, "duration": 3.5})
            for d in (None, False, 3.5, 3.9, -1, float("nan"), 1e9):
                self.assertFalse(obj.grew(d))
            self.assertTrue(obj.grew(4.5))
            self.assertTrue(obj.live)
            self.assertFalse(obj.grew(10))
            self.assertIsNone(obj.opening_offset)

    def test_only_one_recovery_after_a_real_cache_pause(self):
        obj = LiveWindow()
        obj.live = True
        with patch("yqk.live.now", return_value=11) as clock:
            self.assertFalse(obj.buffering(True, True))
            clock.return_value = 12
            self.assertFalse(obj.buffering(False, True))
            obj.buffering(True, True)
            clock.return_value = 16
            self.assertTrue(obj.buffering(False, True))
            self.assertFalse(obj.buffering(False, True))
            obj.buffering(True, True)
            obj.pause(True)
            obj.pause(False)
            clock.return_value = 22
            self.assertFalse(obj.buffering(False, True))
            obj.buffering(True, False)
            clock.return_value = 40
            self.assertFalse(obj.buffering(False, True))

    def test_pause_deadline_is_not_extended_by_duplicate_notifications(self):
        obj = LiveWindow()
        with patch("yqk.live.now", return_value=44) as clock:
            obj.pause(True)
            clock.return_value = 46.99
            obj.pause(True)
            self.assertFalse(obj.stale())
            clock.return_value = 47
            self.assertTrue(obj.stale())
            obj.pause(False)
            self.assertFalse(obj.stale())

    async def test_dry_cache_requires_two_matching_samples_after_a_real_outage(self):
        obj = LiveWindow()
        obj.live = True
        mpv = Mock(get=AsyncMock(return_value=DRY))
        with patch("yqk.live.now", return_value=1) as clock:
            obj.buffering(True, True)
            clock.return_value = 3.9
            self.assertFalse(await obj.stalled(mpv))
            mpv.get.assert_not_awaited()
            clock.return_value = 4
            self.assertFalse(await obj.stalled(mpv))
            for time, change in ((7, {"cache-end": 6}), (10, {"total-bytes": 15_000_000}),
                                 (13, {"fw-bytes": 8}), (16, {"eof": True}), (19, {"idle": True}),
                                 (22, {"underrun": False}), (25, {"eof-cached": True}),
                                 (28, {"total-bytes": -1}), (31, {})):
                mpv.get.return_value = dict(DRY, **change)
                clock.return_value = time
                self.assertFalse(await obj.stalled(mpv), change)
            clock.return_value = 34
            self.assertTrue(await obj.stalled(mpv))
            obj.pause(True)
            self.assertFalse(await obj.stalled(mpv))
            obj.pause(False)
            obj.buffering(True, True)
            clock.return_value = 60
            self.assertFalse(await obj.stalled(mpv))

    async def test_cache_probe_timeout_is_not_proof_of_an_outage(self):
        obj = LiveWindow()
        obj.live = True
        mpv = Mock(get=AsyncMock(return_value=DRY))
        with patch("yqk.live.now", return_value=1) as clock:
            obj.buffering(True, True)
            clock.return_value = 4
            self.assertFalse(await obj.stalled(mpv))
            clock.return_value = 8
            mpv.get.side_effect = lambda _: None
            self.assertFalse(await obj.stalled(mpv))
            mpv.get.side_effect = asyncio.TimeoutError()
            self.assertFalse(await obj.stalled(mpv))
            clock.return_value = 12
            mpv.get.side_effect = None
            self.assertFalse(await obj.stalled(mpv))


class RoomClock(unittest.TestCase):
    def setUp(self):
        self.t = 500.0
        clock = patch("yqk.server.now", side_effect=lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        self.s = Server()
        self.r = room = self.s.rooms["room"] = Room("room")
        for name in ("owner", "viewer", "other"):
            m = Member(Conn(None, Mock()), name, name)
            m.conn.member = m
            m.conn.live = True
            room.members[name] = m
            m.room = room
        self.owner = room.owner = room.members["owner"]
        self.viewer = room.members["viewer"]
        self.other = room.members["other"]
        room.rate = 1.5
        room.items = [dict(id=1, kind="url", uri=FEED), dict(id=2, kind="url", uri=VOD),
                      dict(id=3, kind="file", name="local.mp4"), dict(id=4, kind="url", uri=BILI)]
        self.s._set_current(room, 1, self.viewer.name)

    def report(self, member, **kwargs):
        msg = dict(item=self.r.current, rev=self.r.rev, pos=None, at=self.t, paused=False,
                   synced=True, live=True, file=dict(dur=7.75, size=42), live_offset=5.125)
        msg.update(kwargs)
        self.s._on_report(member, msg)

    @staticmethod
    def take(member):
        return decode(member.conn.queue.get_nowait())

    def test_only_current_public_stream_and_authorized_controller_can_promote(self):
        r = self.r
        for change in (dict(view="away"), dict(view="waiting"), dict(view="catching_up"),
                       dict(item=2), dict(rev=r.rev + 1), dict(rev=r.rev - 1), dict(at=490),
                       dict(loading=1), dict(missing=1), dict(live=1)):
            self.report(self.owner, **change)
            self.assertFalse(r.live, change)
        self.report(self.other)
        self.assertFalse(r.live)
        self.viewer.conn.live = False
        self.report(self.viewer)
        self.assertFalse(r.live)
        self.viewer.conn.live = True
        r.control_mode = "host"
        self.report(self.viewer)
        self.assertFalse(r.live)
        r.control_mode = "free"
        self.report(self.viewer)
        self.assertTrue(r.live)
        rev = r.rev
        self.report(self.owner, live_offset=12)
        self.assertEqual((r.rev, r.legacy_offset), (rev, 5.125))
        self.s._set_current(r, 3, self.owner.name)
        self.report(self.owner)
        self.assertFalse(r.live)
        self.assertEqual(r.legacy_offset, 0)

    def test_reused_nickname_cannot_announce_live_for_a_selection(self):
        self.s._leave(self.viewer.conn)
        conn = Conn(None, Mock())
        conn.live = True
        self.s._join(conn, "viewer", "room", "other-session")
        self.report(conn.member)
        self.assertFalse(self.r.live)

    def test_bilibili_room_enters_live_before_any_report(self):
        self.s._set_current(self.r, 4, self.owner.name)
        snapshot = self.r.snapshot(self.t)["state"]
        self.assertTrue(snapshot["live"])
        self.assertEqual(snapshot["rate"], 1.0)
        self.assertEqual(snapshot["pos"], 0)

    def test_no_eof_next_seek_rate_drift_or_public_duration(self):
        r = self.r
        r.paused = False
        self.report(self.owner)
        self.assertEqual(self.take(self.owner)["cause"], "live")
        rev = r.rev
        self.report(self.owner, pos=7.74, ended=True, auto_next=True)
        self.s._on_pl_next(self.owner, {"from": 1, "autoplay": True})
        self.assertEqual(set(self.owner.public()["file"]), {"name"})
        for op in ("seek", "rate"):
            self.s._on_ctl(self.owner, dict(op=op, pos=25, rate=1.75, item=1, rev=rev))
            self.assertEqual(self.take(self.owner)["code"], "live_control")
        self.assertEqual((r.rev, r.current, r.rate, r.ended), (rev, 1, 1.5, False))
        self.t += 1
        self.s._sync_room(r, self.t)
        state = self.take(self.owner)
        self.assertEqual((state["lags"], state["pos"], state["rate"]), ({}, 0, 1))
        for op in ("pause", "play"):
            self.s._on_ctl(self.owner, dict(op=op, pos=999, item=1, rev=r.rev))
            self.assertEqual(r.paused, op == "pause")
            self.assertEqual(r.pos_now(self.t + 50), 0)
        self.s._set_current(r, 2, self.owner.name)
        self.assertEqual(r.snapshot(self.t)["state"]["rate"], 1.5)
        self.assertFalse(r.live)
        self.assertEqual(r.legacy_offset, 0)

    def test_old_player_gets_its_own_clock_while_new_players_have_none(self):
        r = self.r
        r.paused = False
        self.report(self.owner)
        self.take(self.owner)
        conn = Conn(None, Mock())
        self.s._join(conn, "old", "room", "old")
        legacy = conn.member
        self.assertEqual(self.take(legacy)["t"], "joined")
        self.assertEqual(self.take(legacy)["state"]["pos"], 5.125)
        self.assertEqual(self.take(legacy)["t"], "members")
        self.take(self.owner)
        self.s._sync_room(r, self.t)
        self.assertTrue(conn.queue.empty(), "never send zero before first frame")
        self.take(self.owner)
        self.report(legacy, live=False, pos=41)
        self.t += 1
        self.s._sync_room(r, self.t)
        self.assertEqual(self.take(legacy)["pos"], 42)
        self.assertEqual(self.take(self.owner)["pos"], 0)
        self.report(legacy, live=False, pos=42, buffering=True)
        self.s._sync_room(r, self.t)
        self.assertTrue(conn.queue.empty(), "do not seek on a stale report or a stall")
        self.report(legacy, live=False, pos=80, view="away")
        self.s._sync_room(r, self.t)
        self.assertEqual(self.take(legacy)["pos"], 5.125)

    def test_bad_legacy_offsets_do_not_create_a_seek_target(self):
        for invalid in (-1, True, float("inf"), float("nan"), "41", [5], 1337):
            self.report(self.viewer, live_offset=invalid)
            self.assertEqual(self.r.legacy_offset, 0)
        self.report(self.owner)
        self.assertEqual(self.r.legacy_offset, 5.125)


class LocalEdge(unittest.IsolatedAsyncioTestCase):
    async def test_temporary_speed_never_targets_another_entry(self):
        b = self.b
        b.live_window.edge_rate = AsyncMock(return_value=1.08)
        await b._tick_live()
        b.mpv.set.assert_awaited_once_with("file-local-options/speed", 1.08)
        self.assertEqual(b.live_window.trim_rate, 1.08)
        b.m["paused-for-cache"] = True
        await b._tick_live()
        self.assertEqual(b.live_window.trim_rate, 1.)
        b.mpv.set.reset_mock()
        b.m["paused-for-cache"] = False
        b.mpv.get.side_effect = {"playlist-pos": 0, "playlist/0/id": 8, "path": VOD}.get
        await b._tick_live()
        b.mpv.set.assert_not_awaited()

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.b = b = Bridge("", Config({"watch_history": "yes"}), data_dir=root.name)
        self.entry = b.entry = 7
        b.frame_ready = True
        b.m.update(path=FEED, duration=7.7, pause=False, speed=1.0)
        b._share_source = (self.entry, FEED, BILI)
        b.live_window.live = True
        b.mpv.command = AsyncMock(return_value={"playlist_entry_id": 9})
        b.mpv.set = AsyncMock(return_value=True)
        b.mpv.get = AsyncMock(side_effect={"path": FEED, "time-pos": 5.1,
                                           "playlist-pos": 0, "playlist/0/id": self.entry}.get)

    async def reject(self, code, payload, origin="entry:desktop", kind="control.live_edge"):
        with self.assertRaises(BridgeError) as caught:
            await self.b.command(kind, payload, origin)
        self.assertEqual(caught.exception.code, code)

    async def test_only_the_confirmed_entry_can_reopen_without_new_input(self):
        b = self.b
        await self.reject("FORBIDDEN", {"entry": 7}, "entry:browser")
        await self.reject("BAD_REQUEST", {"entry": 7, "url": VOD})
        await self.reject("STALE_ROOM", {"entry": 7, "room_session": "old"})
        for payload in ({}, {"entry": 7.0}, {"entry": 8}):
            await self.reject("STALE_MEDIA", payload)
        b.m.update(path=VOD)
        await self.reject("STALE_MEDIA", {"entry": 7})
        b.m.update(path=FEED)
        b.mpv.command.assert_not_called()
        pending = await b.command("control.live_edge", {"entry": 7}, "entry:desktop")
        b.mpv.command.assert_awaited_once_with("loadfile", "https://live.bilibili.com/481", "replace")
        await self.reject("STALE_MEDIA", {"entry": 7})
        self.assertFalse(b.loading["keep"])
        b.cancel_open()
        self.assertTrue(pending.done())

    async def test_recovery_cannot_cancel_a_native_switch_or_unconfirmed_open(self):
        b = self.b
        b.mpv.get.side_effect = {"playlist-pos": 1, "playlist/1/id": 8, "path": FEED}.get
        await self.reject("STALE_MEDIA", {"entry": 7})
        b.pending_trust = object()
        await self.reject("BUSY", {"entry": 7})
        b.mpv.command.assert_not_called()

    async def test_bookmark_never_moves_a_different_or_live_entry(self):
        b = self.b
        props = {"playlist-pos": 1, "playlist/1/id": 7, "path": FEED, "duration": 45.0}
        b.mpv.get.side_effect = props.get
        await b._resume_after_probe(17.5, FEED)
        b.live_window.live = False
        for diff in ({"playlist-pos": None}, {"playlist/1/id": 8}, {"path": VOD},
                     {"duration": None}, {"duration": 17.5}, {"duration": 3}):
            b.mpv.get.side_effect = {**props, **diff}.get
            await b._resume_after_probe(17.5, FEED)
        b.mpv.command.assert_not_called()
        b.mpv.get.side_effect = props.get
        await b._resume_after_probe(17.5, FEED)
        b.mpv.command.assert_awaited_once_with("seek", 17.5, "absolute+exact", timeout=.5)

    async def test_refused_or_slow_resume_does_not_fail_the_open(self):
        b = self.b
        b.live_window.live = False
        b.mpv.get.side_effect = {"playlist-pos": 0, "playlist/0/id": 7, "path": FEED, "duration": 45}.get
        b.mpv.command.side_effect = MpvError("refused")
        await b._resume_after_probe(12, FEED)
        b.mpv.command.assert_awaited_once()
        b.mpv.get.side_effect = asyncio.TimeoutError()
        await b._resume_after_probe(12, FEED)
        b.mpv.command.assert_awaited_once()
        self.assertEqual(b.entry, 7)

    async def test_repeated_stalls_have_a_cooldown_but_not_a_timer(self):
        b = self.b
        b._go_live = AsyncMock()

        async def cache(value):
            await b._on_mpv(dict(event="property-change", name="paused-for-cache", data=value))
        with patch("yqk.live.now", return_value=100) as clock, patch("yqk.bridge.now", clock):
            for at, count in ((100, 1), (111, 1), (115, 1), (131, 2)):
                clock.return_value = at
                await cache(True)
                clock.return_value = at + 4
                await cache(False)
                self.assertEqual(b._go_live.await_count, count)

    async def test_tick_reopens_only_a_playing_empty_cache_and_cannot_retry_twice(self):
        b = self.b
        b._go_live = AsyncMock()
        b.mpv.get.side_effect = {"demuxer-cache-state": DRY, "time-pos": 5.25}.get
        with patch("yqk.live.now", return_value=1) as clock, patch("yqk.bridge.now", clock):
            await b._on_mpv(dict(event="property-change", name="paused-for-cache", data=True))
            clock.return_value = 4
            await b._on_tick()
            clock.return_value = 7
            for attr in ("pending_trust", "_short_open"):
                setattr(b, attr, object())
                await b._on_tick()
                setattr(b, attr, None)
            b.m["eof-reached"] = True
            await b._on_tick()
            b.m["eof-reached"] = False
            b._go_live.assert_not_awaited()
            await b._on_tick()
            b._go_live.assert_awaited_once()
            clock.return_value = 12
            await b._on_tick()
            await b._on_mpv(dict(event="property-change", name="paused-for-cache", data=False))
            b._go_live.assert_awaited_once()

    async def test_delayed_segment_cannot_unpause_or_override_reconnecting_room(self):
        b = self.b
        b._go_live = AsyncMock()
        b.mpv.get.side_effect = {"demuxer-cache-state": DRY, "time-pos": 5.25}.get
        with patch("yqk.live.now", return_value=1) as clock, patch("yqk.bridge.now", clock):
            await b._on_mpv(dict(event="property-change", name="paused-for-cache", data=True))
            clock.return_value = 5
            await b._on_tick()
            await b._on_mpv(dict(event="property-change", name="pause", data=True))
            clock.return_value = 20
            await b._on_tick()
            await b._on_mpv(dict(event="property-change", name="paused-for-cache", data=False))
            b._go_live.assert_not_awaited()
            b.m["pause"] = False
            b._owned = Mock(return_value=True)
            b.emit = AsyncMock()
            await b._recover_live()
            b.emit.assert_awaited_once_with("media.live_delayed", {})
            self.assertEqual(b._live_recovery_after, 0)
            b._go_live.assert_not_awaited()

    async def test_live_refuses_trim_scrub_and_preview_but_allows_release(self):
        b = self.b
        for op in ("control.seek", "control.rate", "control.boost", "playback.preview"):
            await self.reject("LIVE_STREAM", dict(entry=7, pos=2, rate=2), kind=op)
        release = await b.command("control.boost", {"rate": None}, "entry:desktop")
        self.assertFalse(release["boost"])
        b.mpv.command.assert_not_called()
        b._buffered_until = 7.1
        state = b.playback_state()
        self.assertTrue(state["live"])
        self.assertIsNone(state["dur"])
        self.assertIsNone(state["buffered_until"])
        self.assertNotIn(FEED, json.dumps(state))
        self.assertNotIn(BILI, json.dumps(state))

    async def test_end_resets_only_the_matching_entry_and_cannot_autoplay(self):
        b = self.b
        b._step = AsyncMock()
        b.item_id = "local"
        await b._on_eof()
        b._step.assert_not_awaited()
        await b._on_end_file({"playlist_entry_id": 6, "reason": "stop"})
        self.assertTrue(b.live_window.live)
        await b._on_end_file({"playlist_entry_id": 7, "reason": "stop"})
        self.assertFalse(b.live_window.live)
        self.assertIsNone(b._share_source)

    async def test_adopt_after_bridge_reconnect_does_not_resume_history(self):
        b = self.b
        b.entry = b._share_source = None
        b.live_window = LiveWindow()
        b.mpv.get.side_effect = {"path": BILI, "playlist-pos": 0,
                                 "playlist/0/id": 12, "time-pos": 41}.get
        await b._adopt()
        self.assertTrue(b.playback_state()["live"])
        self.assertEqual(b.entry, 12)
        self.assertIsNone(b.history.session)
        b.mpv.command.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
