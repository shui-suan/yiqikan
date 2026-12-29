"""Playback-only desktop controls never forward a local operation to the room."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE, encode
from yqk.config import Config
from yqk.mpvipc import MpvError
from yqk.playback_tools import PlaybackTools, COMMANDS, chapters, intro_end
from yqk.player_adapter import capabilities


def output(index, description="耳机"):
    return dict(name="wasapi/{12345678-abcd-1234-abcd-%012x}" % index, description=description)


class Playback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Bridge("yiqikan-desktop-demo", Config({}), data_dir=tmp.name)
        self.state = {"playlist-pos": 0, "playlist/0/id": 53, "time-pos": 20, "path": "clip",
                      "seekable": True, "audio-delay": 0., "video-rotate": 0, "hwdec-current": "no",
                      "chapter-list": [{"title": "序章", "time": 0}, {"title": "OP1", "time": 20},
                                       {"title": "正文", "time": 92.5}]}
        b.entry, b.frame_ready, b.pos = 53, True, 20
        b.m.update(path="clip", duration=360, vid=1)
        b.mpv.get = AsyncMock(side_effect=self.state.get)

        async def write(name, value):
            self.state[name.removeprefix("file-local-options/")] = value
            return True

        async def cmd(op, *args, **opts):
            if op == "set_property":
                await write(*args)
        b.mpv.set = AsyncMock(side_effect=write)
        b.mpv.command = AsyncMock(side_effect=cmd)
        self.settings = Path(b.playback_tools.config)

    async def request(self, op, **kw):
        if op not in ("hwdec", "audio_devices"):
            kw.setdefault("entry", 53)
        return await self.b.command("control." + op, kw, "entry:desktop")

    async def deny(self, code, op, **kw):
        with self.assertRaises(BridgeError) as e:
            await self.request(op, **kw)
        self.assertEqual(e.exception.code, code)

    async def test_only_desktop_and_stale_click(self):
        for name in COMMANDS:
            with self.assertRaises(BridgeError) as err:
                await self.b.command(name, {}, "entry:browser-ext")
            self.assertEqual(err.exception.code, "FORBIDDEN")
        for entry in [True, 54, "53", -1]:
            await self.deny("STALE_MEDIA", "audio_delay", step=.05, entry=entry)
        self.state["playlist/0/id"] = 99
        await self.deny("STALE_MEDIA", "video_view", rotation=90)
        self.b.mpv.command.assert_not_awaited()
        self.b.mpv.set.assert_not_awaited()

    async def test_seek_step_and_rewind_flag_are_local_and_do_not_change_playback_policy(self):
        async def prefs(**args):
            return await self.b.command("desktop.preferences", args, "entry:desktop")

        self.b.emit_entry = Mock()
        defaults = dict(seek_step=5, rewind_seen=False, foley_enabled=True, foley_volume=35)
        self.assertEqual(await prefs(), defaults)
        self.assertFalse(self.settings.exists())
        self.b.emit_entry.assert_not_called()
        await prefs(end="next", follow="always")
        for seconds in (3, 5, 10, 15):
            expected = dict(defaults, seek_step=seconds)
            self.assertEqual(await prefs(seek_step=seconds), expected)
            self.b.emit_entry.assert_called_with("preferences.updated", expected)
        self.assertEqual((self.b.end_pref, self.b.follow_pref), ("next", "always"))
        self.b.mpv.command.assert_not_awaited()
        self.b.mpv.set.assert_not_awaited()
        await self.request("hwdec", mode="no")
        await prefs(rewind_seen=True)
        expected = dict(defaults, seek_step=15, rewind_seen=True)
        self.assertEqual(PlaybackTools(self.b).desktop_preferences({}), expected)
        self.assertEqual(json.loads(self.settings.read_bytes()), dict(v=1, hwdec="no", seek_step=15, rewind_seen=True))
        self.assertEqual(await prefs(rewind_seen=False), dict(defaults, seek_step=15))

    async def test_foley_is_local_and_persists_without_changing_movie_volume(self):
        self.settings.write_bytes(b'{"v":1,"hwdec":"no","seek_step":10}')
        self.b.emit_entry = Mock()
        expected = dict(foley_enabled=False, foley_volume=35, seek_step=10, rewind_seen=False)
        self.assertEqual(await self.b.command("desktop.preferences", {"foley_enabled": False}, "entry:desktop"), expected)
        for volume in (0, 100, 13):
            expected.update(foley_volume=volume)
            got = await self.b.command("desktop.preferences", {"foley_volume": volume}, "entry:desktop")
            self.assertEqual(got, expected)
            self.b.emit_entry.assert_called_with("preferences.updated", expected)
            self.assertEqual(PlaybackTools(self.b).desktop_preferences({}), expected)
        self.assertEqual(json.loads(self.settings.read_bytes())["hwdec"], "no")
        with self.assertRaises(BridgeError):
            await self.b.command("desktop.preferences", {"foley_enabled": True}, "entry:browser-ext")
        self.b.mpv.set.assert_not_awaited()
        self.b.mpv.command.assert_not_awaited()

    async def test_invalid_or_remote_control_preferences_leave_storage_untouched(self):
        self.settings.write_bytes(b'{"v":1,"hwdec":"no"}')
        before = self.settings.read_bytes()
        self.b.emit_entry = Mock()
        for args in ([dict(seek_step=x) for x in (None, False, 0, 4, 3.0, "10", [], 16)] +
                     [dict(rewind_seen=x) for x in (None, 0, 1, "true", {})] +
                     [dict(foley_enabled=x) for x in (None, 0, 1, "true", {})] +
                     [dict(foley_volume=x) for x in (None, -1, True, 3.0, 101, "30", [])] +
                     [dict(foley_enabled=True, end="stay"), dict(foley_volume=1, path="reject")] +
                     [dict(seek_step=10, end="stay"), dict(rewind_seen=True, hwdec="no")]):
            with self.assertRaises(BridgeError) as err:
                await self.b.command("desktop.preferences", args, "entry:desktop")
            self.assertEqual(err.exception.code, "BAD_REQUEST")
        with self.assertRaises(BridgeError):
            await self.b.command("desktop.preferences", {"seek_step": 3}, "entry:browser-ext")
        self.b.emit_entry.assert_not_called()
        self.assertEqual(self.settings.read_bytes(), before)
        self.settings.write_bytes(b'{"v":1,"hwdec":"no","seek_step":7}')
        self.assertEqual(self.b.playback_tools.desktop_preferences({}),
                         dict(seek_step=5, rewind_seen=False, foley_enabled=True, foley_volume=35))
        with self.assertRaises(BridgeError):
            self.b.playback_tools.desktop_preferences({"rewind_seen": True})
        self.assertEqual(json.loads(self.settings.read_bytes())["seek_step"], 7)

    async def test_decoder_local_preference_and_failed_save(self):
        await self.b.playback_tools.start()
        self.assertEqual(self.state["hwdec"], "auto-safe")
        self.assertFalse(self.settings.exists())
        for bad in ("cuda", True, [], None, "no --script=oops"):
            await self.deny("BAD_REQUEST", "hwdec", mode=bad)
        self.assertEqual(await self.request("hwdec", mode="d3d11va"), dict(mode="d3d11va", active="no"))
        new = PlaybackTools(self.b)
        await new.start()
        self.assertEqual(new.decoder, "d3d11va")
        self.settings.write_text('{"v":2}', encoding="utf8")
        await self.deny("STORAGE_ERROR", "hwdec", mode="no")
        self.assertEqual(self.state["hwdec"], "d3d11va")
        self.assertEqual(json.loads(self.settings.read_text()), {"v": 2})

    async def test_audio_delay_bounds_and_reset(self):
        for delta in (-.1, -.05, .05, .1):
            self.assertEqual((await self.request("audio_delay", step=delta))["delay"], delta)
            self.assertEqual((await self.request("audio_delay", reset=True))["delay"], 0)
        for args in ({"step":True}, {"step":.2}, {"step":float("inf")}, {"reset":1},
                     {"step":.1, "reset":True}, {"raw":"volume"}):
            await self.deny("BAD_REQUEST", "audio_delay", **args)
        self.state["audio-delay"] = 10.
        await self.deny("BAD_REQUEST", "audio_delay", step=.05)

    async def test_output_selection_is_session_local_and_works_without_a_movie(self):
        speaker = output(1, "  扬声器  (USB DAC) ")
        phones = output(2)
        phones["name"] = "wasapi/{0.0.0.00000000}." + phones["name"].split("/")[1]
        self.state["audio-device-list"] = [dict(name="auto"), speaker, phones, speaker]
        self.state["audio-device"] = "auto"
        self.b.entry = self.b.m["path"] = None
        self.b.frame_ready = False
        res = await self.request("audio_devices")
        auto, first, second = res["devices"]
        self.assertEqual(auto, dict(name="auto", label="跟随系统", current=True))
        self.assertEqual(res["current"], "auto")
        self.assertEqual(first["label"], "扬声器 (USB DAC)")
        self.assertRegex(second["name"], r"^[a-f0-9]{24}$")
        self.assertNotEqual(first["name"], second["name"])
        self.assertNotIn("wasapi", repr(res))
        self.b.mpv.command.assert_not_awaited()
        self.state["audio-device-list"].reverse()
        other = await self.request("audio_devices", name=second["name"])
        self.b.mpv.command.assert_awaited_once_with("set_property", "audio-device", phones["name"], timeout=.75)
        self.assertEqual(other["current"], second["name"])
        self.assertEqual([row["label"] for row in other["devices"] if row["current"]], ["耳机"])
        self.assertNotIn("wasapi", repr(other))
        self.assertNotIn(second["name"], repr(self.b.snapshot()))
        self.assertFalse(self.settings.exists())
        self.assertEqual((await self.request("audio_devices", name="auto"))["current"], "auto")
        self.assertEqual(self.state["audio-device"], "auto")

    async def test_audio_device_tokens_cannot_outlive_disconnect_or_be_native_commands(self):
        row = output(2)
        self.state["audio-device-list"] = [dict(name="auto"), row]
        self.state["audio-device"] = row["name"]
        token = (await self.request("audio_devices"))["current"]
        for bad in (row["name"], "auto\n", "null", "file", True, None, 1, ["auto"], {"name": token}):
            await self.deny("BAD_REQUEST", "audio_devices", name=bad)
        await self.deny("BAD_REQUEST", "audio_devices", name=token, entry=53)
        await self.deny("BAD_REQUEST", "audio_devices", prop="ao")
        self.state["audio-device-list"] = [dict(name="auto"), output(3)]
        await self.deny("AUDIO_DEVICE_GONE", "audio_devices", name=token)
        self.assertIsNone((await self.request("audio_devices"))["current"])
        self.state["audio-device-list"].append(row)
        await self.deny("AUDIO_DEVICE_GONE", "audio_devices", name=token)
        self.assertNotEqual((await self.request("audio_devices"))["current"], token)
        self.b.mpv.command.assert_not_awaited()
        self.b.mpv.path = "another-instance"
        await self.deny("FORBIDDEN", "audio_devices", name="auto")

    async def test_audio_output_rows_are_bounded_and_scrubbed(self):
        unsafe = [r"Z:\fixtures\demo", "//private/share", "https://example.org/demo", "server@example.org",
                  "<img>", "Ｓｅｃｒｅｔ＝abcd", "AA-BB-CC-DD-EE-FF", "12345678-abcd-1234-abcd-765432100000",
                  "password sample", "x"*512, None, ["array"], "192.0.2.25"]
        self.state["audio-device"] = "not-a-device"
        self.state["audio-device-list"] = [
            None, {}, dict(name=[]), dict(name="openal"), dict(name="wasapi/../sink"),
            dict(name="auto", description=r"Z:\fixtures"), *(output(i, label) for i, label in enumerate(unsafe)),
            output(30, "\u202eSpeaker\x00\ud800"), output(31, "Speaker"), output(32, "S/PDIF"),
            *(output(i, "🔊"*64) for i in range(100, 300))]
        res = await self.request("audio_devices")
        labels = [d["label"] for d in res["devices"]]
        self.assertEqual(len(labels), 64)
        self.assertTrue(all(s.startswith("音频设备 ") for s in labels[1:1+len(unsafe)]))
        self.assertEqual(labels[len(unsafe)+1:len(unsafe)+4], ["Speaker", "Speaker (2)", "SPDIF"])
        self.assertLess(len(encode(res)), MAX_LINE-1024)
        self.assertNotIn("not-a-device", repr(res))
        self.assertFalse(any(d["current"] for d in res["devices"]))
        self.assertIsNone(res["current"])

    async def test_output_failures_dont_claim_success_or_echo_raw_device(self):
        for empty in [None, [], "broken", [dict(name="null")]]:
            self.state["audio-device-list"] = empty
            await self.deny("PLAYER_UNAVAILABLE", "audio_devices")
        self.state["audio-device-list"] = [dict(name="auto"), output(2)]
        self.state["audio-device"] = "auto"
        token = (await self.request("audio_devices"))["devices"][1]["name"]
        self.b.mpv.command.side_effect = None
        await self.deny("PLAYER_UNAVAILABLE", "audio_devices", name=token)
        self.b.mpv.command.side_effect = MpvError("device error", output(2)["name"])
        with self.assertRaises(BridgeError) as err:
            await self.request("audio_devices", name=token)
        self.assertEqual(err.exception.code, "PLAYER_UNAVAILABLE")
        self.assertNotIn("wasapi", str(err.exception.as_dict()))

    async def test_hot_unplug_during_switch_does_not_pick_a_fallback(self):
        row = output(7)
        self.state["audio-device-list"] = [dict(name="auto"), row]
        self.state["audio-device"] = "auto"
        token = (await self.request("audio_devices"))["devices"][1]["name"]
        foreign = PlaybackTools(self.b)
        with self.assertRaises(BridgeError) as err:
            await foreign.command("control.audio_devices", {"name": token})
        self.assertEqual(err.exception.code, "AUDIO_DEVICE_GONE")

        async def unplug(*args, **opts):
            self.state["audio-device-list"].remove(row)

        self.b.mpv.command.side_effect = unplug
        await self.deny("AUDIO_DEVICE_GONE", "audio_devices", name=token)
        self.b.mpv.command.assert_awaited_once_with("set_property", "audio-device", row["name"], timeout=.75)

    async def test_only_chapter_opening_no_cold_open_or_false_prefix(self):
        for title in ("OP", "Opening Credits", "片頭曲", "【ＯＰ】", "オープニング"):
            self.state["chapter-list"][1]["title"] = title
            rows = chapters(self.state["chapter-list"], 200)
            self.assertIsNone(intro_end(rows, 19))
            self.assertIsNone(intro_end(rows, 92.5))
            self.assertEqual(intro_end(rows, 21), 92.5)
        for name in ("Opera", "OPPO", "ED", "人物介绍", "opinion"):
            self.state["chapter-list"][1]["title"] = name
            self.assertIsNone(intro_end(chapters(self.state["chapter-list"], 200), 20))
        rows = chapters([None, {}, {"time": True}, {"time": -5},
                         {"time": 7, "title": "https://example.com/private"}, {"time": 7}], 30)
        self.assertEqual(rows, [dict(index=0, start=7, title="章节 1")])
        rows = chapters([{"time":i, "title":"🌙"*1024} for i in range(500)], 400)
        self.assertLess(len(encode(dict(chapters=rows))), MAX_LINE-1024)

    async def test_chapters_navigation_and_smart_skip(self):
        state = await self.request("chapters")
        self.assertEqual((state["current"], state["intro_end"]), (1, 92.5))
        self.assertEqual((await self.request("chapter", direction="next"))["start"], 92.5)
        self.assertEqual((await self.request("chapter", direction="previous"))["start"], 0)
        self.assertEqual((await self.request("chapter", index=1))["start"], 20)
        await self.deny("NO_CHAPTER", "chapter", index=3)
        await self.deny("BAD_REQUEST", "chapter", index=True)
        for kwargs, expected in (({}, 92.5), ({"seconds":70}, 90), ({"smart":False}, 110)):
            result = await self.request("skip_intro", **kwargs)
            self.assertEqual(result["target"], expected)
            self.assertIsNotNone(result["undo"])
        self.state["chapter-list"] = None
        self.assertFalse((await self.request("skip_intro"))["chapter"])

    async def test_room_op_uses_offset_and_no_chapter_on_wire(self):
        r = self.b.plugins["sync"] = Mock()
        r._in_room.return_value = r._on_current.return_value = True
        r._room_live.return_value = False
        r._current_item.return_value = {"dur": 350}
        r.current, r.source_offset, r.pending_ctl = 7, 5., None
        r._room_position.return_value = 15.
        await self.request("skip_intro", room_item_id="7", scope="room")
        # _room_seek converts an absolute *local* target to room time exactly once.
        r._room_seek.assert_called_once_with({"mode":"absolute", "pos":92.5})
        self.b.mpv.command.assert_not_awaited()

    async def test_frame_and_loop_guard(self):
        for kw in ({"a":0,"b":.001}, {"a":True,"b":2}, {"a":4,"b":2}, {"a":0,"b":361},
                   {"a":0,"b":float("nan")}, {"clear":"yes"}):
            await self.deny("BAD_REQUEST", "ab_loop", **kw)
        await self.deny("BAD_REQUEST", "frame_step", step=True)
        with patch.object(self.b, "_owned", return_value=True):
            await self.deny("PERSONAL_ONLY", "ab_loop", a=1, b=2)
            await self.deny("PERSONAL_ONLY", "frame_step", step=1)
        self.b.live_window.live = True
        for op in ("chapters","chapter","frame_step","ab_loop"):
            await self.deny("LIVE_STREAM", op)
        self.b.mpv.command.assert_not_awaited()

    async def test_partial_loop_write_rolled_back_and_next_file(self):
        original = self.b.mpv.command.side_effect

        async def fail(op, *args, **opts):
            if args == ("file-local-options/ab-loop-b", 2.):
                raise MpvError("timeout")
            return await original(op, *args, **opts)
        self.b.mpv.command.side_effect = fail
        await self.deny("PLAYER_UNAVAILABLE", "ab_loop", a=1., b=2.)
        self.assertEqual(self.state["ab-loop-a"], "no")
        self.assertEqual(self.state["ab-loop-b"], "no")
        await self.request("ab_loop", a=0, b=1)
        await self.b._on_mpv(dict(event="start-file", playlist_entry_id=54))
        self.assertIsNone(self.b.playback_tools.loop_entry)

    async def test_tuning_bounds_and_no_arbitrary_option(self):
        for kw in (dict(brightness=101), dict(gamma=False), dict(contrast=2.4), dict(saturation=-101),
                   dict(panscan=1.1), dict(panscan=True), dict(zoom=.45), dict(zoom="1"),
                   dict(zoom=float("nan")), dict(zoom=float("inf")), dict(zoom=3.01),
                   dict(reset=1), dict(reset=False), dict(reset=True, rotation=0), dict(vf="crop")):
            await self.deny("BAD_REQUEST", "video_view", **kw)
        self.b.mpv.command.assert_not_called()
        self.assertNotIn("tuning", await self.request("video_view"))

    async def test_mood_whitelist_only(self):
        for mood in ("custom", "no", "mono;vf add", [], {}, 1, None):
            await self.deny("BAD_REQUEST", "video_view", mood=mood)
        await self.deny("BAD_REQUEST", "video_view", mood="mono", zoom=1)
        await self.deny("STALE_MEDIA", "video_view", mood="mono", entry=5)
        await self.deny("PLAYER_UNAVAILABLE", "video_view", mood="mono")
        self.b.mpv.command.assert_not_called()

    async def test_mood_manual_restore_and_market_offsets(self):
        from yqk.market.playback import PlaybackPresets
        keys = ("brightness", "contrast", "saturation", "gamma")
        shift = dict(zip(keys, (1, 5, 16, 0)))
        base = (2, -4, 1, 5)
        presets = PlaybackPresets(self.b)
        self.b.market = Mock(presets=presets)
        presets.video = dict(shift)
        for key, level in zip(keys, base):
            self.state[key] = level + shift[key]
            presets.color[key] = [level, self.state[key]]
        self.state.update({"panscan": .15, "video-zoom": -1})
        for mood, want in [("night", (-12, -8, -12, 6)), ("film", (4, 14, -24, -6)),
                           ("mono", (0, 16, -100, -4)), ("original", (0, 0, 0, 0))]:
            result = (await self.request("video_view", mood=mood))["tuning"]
            self.assertTrue(result["preset"])
            self.assertEqual((result["mood"], result["zoom"], result["panscan"]), (mood, .5, .15))
            self.assertEqual(tuple(result[k] for k in keys), want)
            self.assertEqual(tuple(self.state[k] - shift[k] for k in keys), want)
            self.assertEqual(presets.video, shift)
        custom = await self.request("video_view", gamma=0)
        self.assertEqual(custom["tuning"]["mood"], "custom")
        await self.request("video_view", mood="night")
        await self.b.playback_tools.brightness(2)
        self.assertEqual((await self.request("video_view"))["tuning"]["mood"], "custom")
        reset = (await self.request("video_view", reset=True))["tuning"]
        self.assertEqual(tuple(reset[k] for k in keys), base)
        self.assertEqual(tuple(self.state[k] - shift[k] for k in keys), base)
        self.assertFalse(self.settings.exists())

    async def test_mood_partial_native_failure_undo(self):
        self.state.update(brightness=0, contrast=0, saturation=0, gamma=0, panscan=0)
        self.state["video-zoom"] = 0
        await self.request("video_view", mood="night")
        start, old = self.state.copy(), self.b.playback_tools.manual.copy()
        cmd = self.b.mpv.command.side_effect

        async def fail_on_third_write(op, key, value, **opts):
            await cmd(op, key, value, **opts)
            if key == "saturation" and value == -100:
                raise MpvError("timeout after write")
        self.b.mpv.command.side_effect = fail_on_third_write
        await self.deny("PLAYER_UNAVAILABLE", "video_view", mood="mono")
        self.assertEqual(self.state, start)
        self.assertEqual(self.b.playback_tools.manual, old)
        self.assertEqual((await self.request("video_view"))["tuning"]["mood"], "night")
        self.assertEqual((await self.request("video_view", reset=True))["tuning"]["mood"], "original")

    async def test_tuning_reset_keeps_user_values(self):
        self.state.update(brightness=4, contrast=-7, saturation=3, gamma=1, panscan=.25)
        self.state.update({"video-zoom": -1, "video-aspect-override": 1.55})
        self.assertEqual((await self.request("video_view"))["tuning"]["zoom"], .5)
        await self.b.playback_tools.brightness(14)
        for key, n in (("contrast", 100), ("contrast", -77), ("gamma", 10),
                       ("saturation", 60), ("zoom", 1.35), ("rotation", 90),
                       ("aspect", "4:3"), ("panscan", 1)):
            result = await self.request("video_view", **{key: n})
        self.assertEqual(result["tuning"]["zoom"], 1.35)
        self.state["gamma"] = -5             # changed outside the panel
        self.state["saturation"] = 18
        await self.request("video_view", saturation=15)
        self.assertEqual((await self.request("video_view", reset=True))["tuning"],
                         dict(brightness=4, contrast=-7, gamma=-5, saturation=18, mood="custom",
                              panscan=.25, zoom=.5, preset=False))
        self.assertEqual(self.state["video-aspect-override"], 1.55)
        self.assertEqual(self.state["video-rotate"], 0)
        self.b.mpv.command.reset_mock()
        await self.request("video_view", reset=True)
        self.b.mpv.command.assert_not_called()

    async def test_tuning_does_not_reset_new_films_geometry(self):
        self.state.update(panscan=0., contrast=1)
        await self.request("video_view", panscan=.5)
        await self.request("video_view", contrast=9)
        self.b.entry = self.state["playlist/0/id"] = 54
        await self.request("video_view", entry=54, reset=True)
        self.assertEqual(self.state["panscan"], .5)
        self.assertEqual(self.state["contrast"], 1)

    async def test_engine_capabilities_and_view_values(self):
        for kw in (dict(aspect="0:0"), dict(rotation=90.5), dict(rotation=False), dict(aspect={})):
            await self.deny("BAD_REQUEST","video_view", **kw)
        self.assertEqual((await self.request("video_view", aspect="21:9"))["aspect"], "21:9")
        self.state["option-info/video-aspect-override/default-value"] = -2
        self.assertEqual((await self.request("video_view", aspect="original"))["aspect"], "original")
        self.assertEqual(self.state["video-aspect-override"], -2)
        for engine in ("mpc-be","mpc-hc","vlc"):
            self.b.engine, self.b.capabilities = engine, capabilities(engine)
            for op in ("video_view","hwdec","chapters","frame_step","ab_loop"):
                await self.deny("PLAYER_UNSUPPORTED",op)
            if engine == "vlc":
                self.assertEqual((await self.request("audio_delay",step=.05))["delay"],.05)
            else:
                await self.deny("PLAYER_UNSUPPORTED","audio_delay")


if __name__ == "__main__":
    unittest.main(verbosity=2)
