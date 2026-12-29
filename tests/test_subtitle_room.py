"""播控盖住画面边缘时字幕让开：只动当前影片，收起后回到原位，和字幕预设互不覆盖。"""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.market import schema
from yqk.market.playback import PlaybackPresets, SUB_OPTIONS
from yqk.mpvipc import MpvError
from yqk.subtitle_room import MEMORY, SubtitleRoom

LARGE = schema.parse_index((ROOT / "market/index.v3.json").read_bytes())["yiqikan.large-text"]["1.0.0"]["defaults"]
STYLE = {"sub-font-size": 38, "sub-outline-size": 1.65, "sub-pos": 100, "sub-back-color": "#00000000",
         "sub-border-style": "outline-and-shadow"}
LOCAL = "file-local-options/"


class Player:
    """像 mpv 一样按先后处理，换片时把当前影片自己的选项还原。"""
    def __init__(self):
        self.props = {**STYLE, "secondary-sub-pos": 0, "sub-margin-y": 34, "sub-text": "一句话", "secondary-sub-text": "ひとこと",
                      "playlist-playing-pos": 0, "playlist/0/id": 7, "sid": 1, "secondary-sid": False,
                      "current-tracks/sub/codec": "subrip", MEMORY: None}
        self.globals, self.log = {}, []

    def _set(self, name, value):
        key = name.removeprefix(LOCAL)
        if key not in self.props and key != "user-data/yiqikan-playback-presets":
            raise MpvError("property not found")
        if name.startswith(LOCAL):
            self.globals.setdefault(key, self.props[key])
        self.props[key] = value
        self.log.append((key, value))

    def send_nowait(self, op, name, value):
        assert op == "set_property"
        try:
            self._set(name, value)
        except MpvError:
            pass

    async def command(self, op, name, *args, timeout=None):
        await asyncio.sleep(0)
        if op == "set_property":
            return self._set(name, *args)
        if name not in self.props:
            raise MpvError("property not found")
        return self.props[name]

    async def get(self, name, default=None):
        return self.props.get(name, default)

    async def observe(self, name):
        pass

    def next_file(self, entry):
        self.props.update(self.globals)
        self.globals = {}
        self.props["playlist/0/id"] = entry


class Room(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mpv = Player()
        self.b = Mock(entry=7, loading=None, _overlays={}, mpv=self.mpv)
        self.room = self.b.subtitle_room = SubtitleRoom(self.b)
        self.presets = PlaybackPresets(self.b)

    def at(self):
        return self.mpv.props["sub-pos"], self.mpv.props["secondary-sub-pos"]

    async def cover(self, top=0, bottom=0, **more):
        await self.room.command(dict(top=top, bottom=bottom, **more))

    async def preset(self, values):
        self.presets.update(None, values)
        await self.presets._flush()

    async def test_only_two_bounded_numbers(self):
        for bad in ({}, {"top": .1}, {"top": .1, "bottom": "0.2"}, {"top": True, "bottom": 0}, {"top": -.1, "bottom": 0},
                    {"top": 0, "bottom": .61}, {"top": 0, "bottom": float("nan")}, {"top": 0, "bottom": .1, "smooth": 1},
                    {"top": 0, "bottom": .1, "property": "volume"}):
            with self.subTest(bad), self.assertRaises(BridgeError):
                await self.room.command(bad)
        self.assertFalse(self.mpv.log)

    async def test_moves_only_while_covered(self):
        await self.cover(.063, .129)
        self.assertEqual(self.at(), (87.1, 13.5))       # 顶上那条：顶栏 6.3%，加上自己一行的高度
        await self.cover()
        self.assertEqual(self.at(), (100, 0))
        self.assertEqual((self.room.held, self.mpv.props[MEMORY]), ({}, {}))
        await self.cover()
        self.assertEqual(len([k for k, _ in self.mpv.log if k == "sub-pos"]), 2, "没变化就不再写")

    async def test_two_lines_on_top_need_more_room(self):
        await self.cover(.063)
        one = self.at()[1]
        await self.cover()
        self.mpv.props["secondary-sub-text"] = "上の\n二行"
        await self.cover(.063)
        two = self.at()[1]
        self.assertGreater(two, one + 5)
        await self.cover()
        self.mpv.props["secondary-sub-text"] = ""           # 这会儿没人说话，按两行留
        await self.cover(.063)
        self.assertEqual(self.at(), (100, two))

    async def test_ass_and_bitmap_follow_the_picture_not_the_window(self):
        self.mpv.props.update({"current-tracks/sub/codec": "ass", "sub-ass-override": "scale",
                               "osd-dimensions": {"w": 1264, "h": 761, "mt": 116, "mb": 116}})
        await self.cover(.063, .129)
        self.assertEqual(self.at()[0], 100, "宽银幕的黑边比播控还高，本来就没被盖住")
        await self.cover()
        self.mpv.props["osd-dimensions"].update(mt=25, mb=25)
        for codec in ("ass", "ssa", "hdmv_pgs_subtitle", "dvd_subtitle"):
            self.mpv.props["current-tracks/sub/codec"] = codec
            await self.cover(0, .129)
            self.assertEqual(self.at()[0], 89.7, codec)       # (98 - 25) / 711
            await self.cover()
        self.mpv.props.update({"current-tracks/sub/codec": "ass", "sub-ass-override": "force"})
        await self.cover(0, .129)
        self.assertEqual(self.at()[0], 87.1, "强制改样式后也排进黑边")
        await self.cover()
        self.mpv.props.update({"current-tracks/sub/codec": "ass", "sub-ass-override": "yes"})
        for odd in (None, {}, {"h": 0, "mt": 0, "mb": 0}, {"h": 100, "mt": 60, "mb": 60}, {"h": "761", "mt": 1, "mb": 1}):
            self.mpv.props["osd-dimensions"] = odd
            await self.cover(0, .129)
            self.assertEqual(self.at()[0], 87.1, odd)
            await self.cover()
        self.assertEqual(self.at(), (100, 0))

    async def test_user_position_already_clear_stays(self):
        self.mpv.props.update({"sub-pos": 80, "secondary-sub-pos": 30})
        await self.cover(.063, .129)
        self.assertEqual(self.at(), (80, 30))
        self.mpv.props["sub-pos"] = 95
        await self.cover(.063, .13)
        self.assertEqual(self.at(), (87, 30))
        await self.cover()
        self.assertEqual(self.at(), (95, 30))

    async def test_glide_turns_back_halfway_and_ends_exactly(self):
        await self.cover(.1, .2, smooth=True)
        await asyncio.sleep(.05)
        half = self.at()[0]
        self.assertTrue(80 < half < 100, half)
        await self.cover(smooth=True)
        self.assertLess(self.at()[0], 100)
        await asyncio.sleep(.3)
        self.assertEqual(self.at(), (100, 0))
        self.assertEqual((self.room.held, self.room._task), ({}, None))
        steps = [v for k, v in self.mpv.log if k == "sub-pos"]
        self.assertGreater(len(steps), 5)
        self.assertLess(max(abs(a - b) for a, b in zip([100] + steps, steps)), 13, "一步别跳太远")

    async def test_someone_else_moved_it_meanwhile(self):
        await self.cover(0, .13)
        self.mpv.props["sub-pos"] = 60                      # 用户自己的快捷键
        await self.cover()
        self.assertEqual(self.at()[0], 60)

    async def test_new_file_starts_clean_and_is_covered_again(self):
        await self.cover(.063, .13)
        self.mpv.next_file(8)
        self.b.entry = 8
        self.assertEqual(self.at(), (100, 0), "mpv 自己还原")
        await self.room.refresh()
        self.assertEqual(self.at(), (87, 13.5))
        self.assertEqual(self.mpv.props[MEMORY]["entry"], 8)
        await self.cover()
        self.assertEqual(self.at(), (100, 0))
        self.b.entry = None
        await self.cover(0, .2)
        self.assertEqual(self.at(), (100, 0), "没有影片时不写")

    async def test_old_player_without_second_position(self):
        del self.mpv.props["secondary-sub-pos"]
        await self.cover(.063, .13)
        self.assertEqual(self.mpv.props["sub-pos"], 87)
        await self.cover()
        self.assertEqual(self.mpv.props["sub-pos"], 100)

    async def test_preset_while_covered_keeps_both_rules(self):
        wanted = LARGE["position"]
        await self.cover(0, .13)
        await self.preset(LARGE)
        self.assertEqual(self.at()[0], min(wanted, 87))
        self.assertEqual((self.presets.original["sub-pos"], self.presets.applied["sub-pos"]), (100, wanted), "记的都是没挪过的位置")
        await self.cover()
        self.assertEqual(self.at()[0], wanted)
        await self.cover(0, .3)
        self.assertEqual(self.at()[0], 70)
        await self.preset(None)
        self.assertEqual(self.at()[0], 70, "停用预设时播控还在，仍旧让着")
        await self.cover()
        self.assertEqual({k: self.mpv.props[k] for k in SUB_OPTIONS}, STYLE)

    async def test_preset_in_the_middle_of_a_glide(self):
        await self.cover(0, .3, smooth=True)
        await asyncio.sleep(.03)
        await self.preset(LARGE)
        self.assertEqual(self.at()[0], 70)
        self.assertEqual(self.presets.original["sub-pos"], 100)
        await asyncio.sleep(.2)
        self.assertEqual(self.at()[0], 70, "挪到一半的那次不会再写")
        await self.preset(None)
        await self.cover()
        self.assertEqual(self.at()[0], 100)

    async def test_failed_preset_restores_the_plain_position(self):
        await self.cover(0, .3)
        command = self.mpv.command

        async def broken(op, name, *args, **kw):
            if op == "set_property" and name.endswith("sub-border-style"):
                raise MpvError("not available")
            return await command(op, name, *args, **kw)
        self.mpv.command = broken
        await self.preset(LARGE)
        await self.cover()
        self.assertEqual({k: self.mpv.props[k] for k in SUB_OPTIONS}, STYLE)

    async def test_bridge_restart_puts_it_back(self):
        await self.cover(.063, .13)
        again = SubtitleRoom(self.b)
        await again.adopt()
        self.assertEqual(self.at(), (100, 0))
        self.assertEqual(self.mpv.props[MEMORY], {})
        for junk in ("text", {"entry": 6, "base": {"sub-pos": 20}}, {"entry": 7, "base": {"sub-pos": 900}}, {"entry": 7, "base": [1]}):
            self.mpv.props[MEMORY] = junk
            await SubtitleRoom(self.b).adopt()
            self.assertEqual(self.at(), (100, 0))


if __name__ == "__main__":
    unittest.main()
