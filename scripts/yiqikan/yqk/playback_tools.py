"""Desktop-only mpv controls. No paths, mpv commands or property names on the wire."""
import asyncio
from bisect import bisect_right
import logging
import math
import os
import re
import secrets
import unicodedata

from . import preferences, series_memory
from .common import BridgeError, as_int, as_number, as_pos, clean_text, without_paths
from .mpvipc import MpvError

COMMANDS = frozenset(("control.hwdec", "control.audio_devices", "control.audio_delay",
                      "control.loudness", "control.chapters",
                      "control.chapter", "control.video_view", "control.frame_step",
                      "control.ab_loop", "control.subtitle_room", "control.shield"))
DECODERS = ("auto-safe", "d3d11va", "no")
ASPECTS = {"original": -1, "16:9": 16/9, "4:3": 4/3, "21:9": 21/9}
COLORS = ("brightness", "contrast", "saturation", "gamma")
# Baseline slider values before an optional market offset. Never accept an
# option name, shader or filter graph from the webview for a mood.
MOODS = {"original": (0, 0, 0, 0), "night": (-12, -8, -12, 6),
         "film": (4, 14, -24, -6), "mono": (0, 16, -100, -4)}
GEOMETRY = ("video-aspect-override", "video-rotate", "panscan", "video-zoom")
FILENAME = "playback-preferences.json"
# This switch belongs to this mpv process. Use a separate, fixed filter label
# so switching presets never replaces the switch or changes a user's own af.
# No make-up gain. The peak limiter catches transients during compressor attack.
NIGHT_LABEL = "yiqikan-night-balance"
NIGHT_GRAPH = ("acompressor=threshold=0.05:ratio=6:attack=5:release=300:makeup=1:"
               "detection=rms:link=maximum,alimiter=limit=0.35:level=false:latency=true")
_OP = re.compile(r"^(?:op(?:ening)?(?:\s*(?:theme|song|credits))?\s*\d*(?![a-z])|"
                 r"intro(?:duction)?(?![a-z])|片[头頭](?:曲)?|オープニング)", re.I)
# Accept GUID-only and full Windows render endpoint names. Never offer sink names
# such as null, a file output or a raw backend option to the desktop.
_WASAPI = re.compile(r"wasapi/(?:\{0\.0\.0\.[0-9a-f]{8}\}\.)?"
                     r"\{[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\}", re.I | re.ASCII)
_PRIVATE_LABEL = re.compile(r"[\\/:@%<>{}|=?]|\.{2}|[0-9a-f]{8}-[0-9a-f]{4}-|[0-9a-f]{12,}|"
                            r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b|"
                            r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2}|"
                            r"\b(?:bearer|cookie|password|passwd|token|secret|serial)\b|密码|密钥", re.I)


def _device_label(description, index):
    # Device descriptions are user/driver-controlled and can contain a path or serial.
    if isinstance(description, str) and len(description) <= 256:
        text = re.sub(r"\bS/PDIF\b", "SPDIF", unicodedata.normalize("NFKC", description), flags=re.I)
        if not _PRIVATE_LABEL.search(text):
            label = " ".join(clean_text(text, 64).split())
            if label:
                return label
    return "音频设备 %d" % index


CONTROL_DEFAULTS = dict(seek_step=5, rewind_seen=False, foley_enabled=True, foley_volume=35)


def _valid_controls(data):
    step = data.get("seek_step", 5)
    volume = data.get("foley_volume", CONTROL_DEFAULTS["foley_volume"])
    return (type(step) is int and step in (3, 5, 10, 15)
            and type(data.get("rewind_seen", False)) is bool
            and type(data.get("foley_enabled", True)) is bool
            and type(volume) is int and 0 <= volume <= 100)


def valid_preferences(data):
    return (isinstance(data, dict) and set(data) <= {"v", "hwdec", *CONTROL_DEFAULTS}
            and type(data.get("v")) is int and data["v"] == 1
            and data.get("hwdec") in DECODERS and _valid_controls(data))


def _check_existing(data):
    if data and not valid_preferences(data):
        raise BridgeError("STORAGE_ERROR", "无法识别本机解码偏好，保留了原文件")
    return {"v": 1, "hwdec": data.get("hwdec", DECODERS[0])}


def _bad():
    raise BridgeError("BAD_REQUEST", "请检查播放工具参数")


def chapters(raw, duration):
    # Bound both processing and the worst-case UTF-8 reply to the 64 KiB channel.
    result = []
    if isinstance(raw, list):
        for row in raw[:160]:
            if not isinstance(row, dict):
                continue
            start = as_pos(row.get("time"))
            if (start is None or duration and start >= duration
                    or result and start <= result[-1]["start"]):
                continue
            name = row.get("title")
            title = without_paths(clean_text(name[:256], 64)) if isinstance(name, str) else ""
            if "://" in title:
                title = ""
            index = len(result)
            result.append(dict(index=index, start=start, title=title or "章节 %d" % (index+1)))
    return result


def intro_end(rows, pos):
    """Only skip an explicitly marked opening. Never skip a preceding cold open."""
    if pos is not None:
        for row, following in zip(rows, rows[1:]):
            if row["start"] <= pos < following["start"] and following["start"] - row["start"] <= 600:
                title = unicodedata.normalize("NFKC", row["title"]).lstrip(" [【(「#")
                if _OP.match(title):
                    return following["start"]
    return None


class PlaybackTools:
    def __init__(self, bridge):
        self.b = bridge
        self.config = os.path.join(bridge.store.dir, FILENAME)
        self.series_path = os.path.join(bridge.store.dir, series_memory.FILENAME)
        self.decoder = DECODERS[0]
        self.loop_entry = None
        # Original and last manual values, before any market offsets.
        self.manual = {}
        self.mood = "original"
        self._view_lock = asyncio.Lock()
        self.geometry_entry = None
        self._device_tokens = {}

    def desktop_preferences(self, args):
        # Both desktop windows share this file, independently of end/follow policy.
        if args:
            if set(args) - CONTROL_DEFAULTS.keys() or not _valid_controls(args):
                raise BridgeError("BAD_REQUEST", "请检查步长、回看提示和影院拟音设置")
            data = preferences.update(self.config, args, _check_existing)
        else:
            data = preferences.load(self.config)
            if not valid_preferences(data):
                data = {}
        return {k: data.get(k, default) for k, default in CONTROL_DEFAULTS.items()}

    async def start(self):
        data = preferences.load(self.config)
        mode = data["hwdec"] if valid_preferences(data) else DECODERS[0]
        try:
            await self._set("hwdec", mode)
            self.decoder = mode
        except MpvError:
            logging.getLogger("yiqikan.player").warning("无法应用解码偏好，保留播放器设置")
            self.decoder = None

    async def _set(self, prop, value, local=False):
        name = "file-local-options/" + prop if local else prop
        await self.b.mpv.command("set_property", name, value, timeout=.75)

    async def _get(self, prop):
        return await asyncio.wait_for(self.b.mpv.get(prop), .6)

    async def _outputs(self):
        raw = await self._get("audio-device-list")
        tokens, labels, counts = {}, {}, {"跟随系统": 1}
        for row in raw[:256] if isinstance(raw, list) else ():
            native = row.get("name") if isinstance(row, dict) else None
            if not isinstance(native, str) or len(native) > 80 or native in tokens:
                continue
            if native == "auto":
                tokens[native], labels[native] = "auto", "跟随系统"
            elif _WASAPI.fullmatch(native):
                tokens[native] = self._device_tokens.get(native) or secrets.token_hex(12)
                label = _device_label(row.get("description"), len(tokens))
                counts[label] = counts.get(label, 0) + 1
                labels[native] = label if counts[label] == 1 else "%s (%d)" % (label, counts[label])
            if len(tokens) == 64:
                break
        # Keep IDs stable for both windows, but only across consecutive enumerations.
        self._device_tokens = tokens
        if not tokens:
            raise BridgeError("PLAYER_UNAVAILABLE", "没有可用的音频输出设备，请检查设备连接")
        return labels

    async def _audio_devices(self, args):
        if not isinstance(args, dict):
            _bad()
        if args and (args.keys() != {"name"} or not isinstance(args["name"], str)
                     or not re.fullmatch(r"auto|[a-f0-9]{24}", args["name"])):
            _bad()
        labels = await self._outputs()
        target = None
        if args:
            # Never pass the caller's string to mpv. Re-enumerate before every switch
            # and do not let a removed device's menu item select another endpoint.
            target = next((n for n, token in self._device_tokens.items() if token == args["name"]), None)
            if target is None:
                raise BridgeError("AUDIO_DEVICE_GONE", "音频设备列表已变化，请重新选择")
            await self._set("audio-device", target)
            labels = await self._outputs()
            if target not in labels:
                raise BridgeError("AUDIO_DEVICE_GONE", "音频设备已断开，请重新选择")
        current = await self._get("audio-device")
        if not isinstance(current, str) or (args and current != target):
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认音频输出设备，请重试")
        devices = [dict(name=self._device_tokens[n], label=label, current=n == current)
                   for n, label in labels.items()]
        return dict(devices=devices, current=self._device_tokens.get(current))

    async def _night_active(self):
        chain = await self._get("af")
        if not isinstance(chain, list):
            raise BridgeError("PLAYER_UNAVAILABLE", "无法读取播放器音频滤镜")
        owned = [row for row in chain if isinstance(row, dict) and row.get("label") == NIGHT_LABEL]
        if not owned:
            return False
        item = owned[0]
        if (len(owned) != 1 or item.get("name") != "lavfi"
                or item.get("enabled", True) is not True
                or item.get("params") != {"graph": NIGHT_GRAPH}):
            raise BridgeError("AUDIO_FILTER_BUSY", "夜间均衡滤镜被其他设置占用，已保留原设置")
        return True

    async def _loudness(self, params):
        if params and (params.keys() != {"enabled"} or type(params["enabled"]) is not bool):
            _bad()
        active = await self._night_active()
        if params and params["enabled"] != active:
            name = "@" + NIGHT_LABEL
            if active:
                await self.b.mpv.command("af", "remove", name, timeout=.75)
            else:
                await self.b.mpv.command("af", "add", name + ":lavfi=[" + NIGHT_GRAPH + "]", timeout=.75)
            active = await self._night_active()
            if active != params["enabled"]:
                raise BridgeError("PLAYER_UNAVAILABLE", "播放器没有应用夜间均衡，请检查音频输出")
        return {"enabled": active}

    async def _hwdec(self, args):
        if args:
            if args.keys() != {"mode"} or args["mode"] not in DECODERS:
                _bad()
            mode = args["mode"]
            previous = self.decoder or await self._get("hwdec")
            await self._set("hwdec", mode)
            try:
                preferences.update(self.config, {"hwdec": mode}, _check_existing)
            except BridgeError:
                if previous is not None:
                    await self._set("hwdec", previous)
                raise
            self.decoder = mode
        actual = await self._get("hwdec-current")
        return dict(mode=self.decoder, active=clean_text(actual, 40) or None)

    async def _check(self, entry, path):
        b = self.b
        if (type(entry) is not int or entry != b.entry or not b.frame_ready or not path
                or b.loading or b._short_open or not await asyncio.wait_for(
                    b._native_entry_matches(entry, path), .6)):
            raise BridgeError("STALE_MEDIA", "请等当前影片就绪后重试")

    async def chapter_rows(self):
        return chapters(await self._get("chapter-list"), as_pos(self.b.m.get("duration")))

    def series_key(self, rows, entry, path):
        # A real OP anywhere in the file also protects cold opens before that OP.
        if any(intro_end([r, following], r["start"]) is not None
               for r, following in zip(rows, rows[1:])):
            return None
        src = self.b._share_source
        return series_memory.key(src[2] if src and src[:2] == (entry, path) else path)

    async def _chapter(self, name, entry, path, params):
        rows = await self.chapter_rows()
        pos = as_pos(await self._get("time-pos"))
        if pos is None:
            raise BridgeError("PLAYER_UNAVAILABLE", "无法读取播放进度")
        current = bisect_right([r["start"] for r in rows], pos) - 1
        if name == "control.chapters":
            result = dict(chapters=rows, current=current, intro_end=intro_end(rows, pos))
            key = self.series_key(rows, entry, path)
            if params:
                if not key or params.keys() != {"memory"}:
                    _bad()
                pair = params["memory"]
                if pair is not None and (not series_memory.valid_times(pair)
                                         or sum(pair.values()) >= (as_pos(self.b.m.get("duration")) or 0)):
                    raise BridgeError("BAD_REQUEST", "片头、片尾各限 600 秒，合计需短于片长")
                await self._check(entry, path)
                series_memory.put(self.series_path, key, pair)
            if key:
                result["memory"] = series_memory.get(self.series_path, key) or dict(intro=0, outro=0)
            return result
        if name != "control.chapter":
            _bad()
        if params.keys() == {"index"} and type(params["index"]) is int:
            target = params["index"]
        elif params.keys() == {"direction"} and params["direction"] in ("previous", "next"):
            target = current + (1 if params["direction"] == "next" else -1)
        else:
            _bad()
        if not 0 <= target < len(rows):
            raise BridgeError("NO_CHAPTER", "没有对应章节")
        start = rows[target]["start"]
        await self.b._jump_local(entry, path, start)
        self.b.seek_undo.record_local(pos)
        return dict(index=target, start=start, scope="personal", undo=self.b.seek_undo.state())

    async def _audio(self, entry, path, params):
        delay = as_number(await self._get("audio-delay"))
        if delay is None:
            raise BridgeError("PLAYER_UNAVAILABLE", "无法读取声音延迟")
        if params:
            if params.keys() == {"step"} and as_number(params["step"]) in (-.1, -.05, .05, .1):
                delay = round(delay + params["step"], 3)
            elif params.keys() == {"reset"} and params["reset"] is True:
                delay = 0.
            else:
                _bad()
            if abs(delay) > 10:
                _bad()
            local = self.b.engine == "mpv"
            prop = "file-local-options/audio-delay" if local else "audio-delay"
            if local:
                await self._check(entry, path)
            if not await asyncio.wait_for(self.b.mpv.set(prop, delay), 1.5):
                raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认音频延迟")
            actual = as_number(await self._get("audio-delay"))
            if actual is None or (local and abs(actual - delay) > .0005):
                raise BridgeError("PLAYER_UNAVAILABLE", "无法确认音频延迟")
            if local:
                from . import track_preferences
                await self._check(entry, path)
                await track_preferences.remember_delay(self.b, delay)
            delay = actual
        return dict(delay=delay)

    def _baseline(self, key, value):
        presets = self.b.market and self.b.market.presets
        return presets.baseline(key, value) if key in COLORS and presets else value

    async def _change_view(self, key, value, current):
        presets = self.b.market and self.b.market.presets
        if key in COLORS and presets:
            await presets.set_color(key, value)
        else:
            await self._set(key, value, local=key in GEOMETRY)
        if key == "video-zoom" and getattr(self.b, "shield", None):
            current = self.b.shield.manual(key, current)
        # If a different control has changed this option, its latest value
        # becomes the new default. Never reset an unrelated adjustment.
        original, last = self.manual.get(key, (current, current))
        if current is None:
            return
        if not math.isclose(current, last, abs_tol=1e-5):
            original = current
        if math.isclose(original, value, abs_tol=1e-5):
            self.manual.pop(key, None)
        else:
            self.manual[key] = original, value

    async def brightness(self, value):
        # Existing wheel/slider API. Include it in the same restore operation.
        async with self._view_lock:
            current = as_number(await self.b.mpv.get("brightness"))
            await self._change_view("brightness", value, self._baseline("brightness", current))
            self.mood = "custom"

    async def _apply_mood(self, mood, entry, path):
        if type(mood) is not str or mood not in MOODS:
            _bad()
        raw = await asyncio.gather(*(self._get(key) for key in COLORS))
        before = {k: self._baseline(k, as_number(v)) for k, v in zip(COLORS, raw)}
        if None in before.values():
            raise BridgeError("PLAYER_UNAVAILABLE", "无法读取当前画面设置")
        target = dict(zip(COLORS, MOODS[mood]))
        previous = self.manual.copy()
        touched = []
        try:
            await self._check(entry, path)
            for key in COLORS:
                if before[key] != target[key]:
                    touched.append(key)
                    await self._change_view(key, target[key], before[key])
            await self._check(entry, path)
        except (BridgeError, MpvError, asyncio.TimeoutError, asyncio.CancelledError):
            # Restore even a timed-out write if it landed. Leave unrelated
            # native edits alone, including edits made outside the desktop.
            for key in reversed(touched):
                try:
                    actual = self._baseline(key, as_number(await self._get(key)))
                    if actual == target[key]:
                        await self._change_view(key, before[key], actual)
                    elif actual != before[key]:
                        continue
                    if key in previous:
                        self.manual[key] = previous[key]
                    else:
                        self.manual.pop(key, None)
                except (MpvError, asyncio.TimeoutError):
                    continue
            raise
        self.mood = mood

    async def _view(self, params, entry, path):
        if self.geometry_entry != entry:
            for key in GEOMETRY:
                self.manual.pop(key, None)
            self.geometry_entry = entry
        if len(params) > 1:
            _bad()
        if "mood" in params:
            await self._apply_mood(params["mood"], entry, path)
        elif params.get("reset") is True:
            for key, (original, last) in list(self.manual.items()):
                current = self._baseline(key, as_number(await self._get(key)))
                if current is None:
                    raise BridgeError("PLAYER_UNAVAILABLE", "无法读取当前画面设置")
                if (key == "video-zoom" and getattr(self.b, "shield", None)
                        and self.b.shield.reset_zoom(current, original, last)):
                    self.manual.pop(key, None)
                    continue
                if math.isclose(current, last, abs_tol=1e-5):
                    await self._check(entry, path)
                    await self._change_view(key, original, current)
                self.manual.pop(key, None)
            self.mood = "original"
        elif params:
            field, value = next(iter(params.items()))
            if field == "aspect" and value in tuple(ASPECTS):
                key, value = "video-aspect-override", ASPECTS[value]
                if value == -1 and await self._get("option-info/video-aspect-override/default-value") == -2:
                    value = -2
            elif field == "rotation" and type(value) is int and value in (0, 90, 180, 270):
                key = "video-rotate"
            elif field in COLORS and type(value) is int and -100 <= value <= 100:
                key = field
            elif field == "panscan" and as_number(value) is not None and 0 <= value <= 1:
                key = "panscan"
            elif field == "zoom" and as_number(value) is not None and .5 <= value <= 3:
                key, value = "video-zoom", math.log2(value)
            else:
                _bad()
            current = self._baseline(key, as_number(await self._get(key)))
            if current is None and field not in ("aspect", "rotation"):
                raise BridgeError("PLAYER_UNAVAILABLE", "无法读取当前画面设置")
            await self._check(entry, path)
            await self._change_view(key, value, current)
            if key in COLORS:
                self.mood = "custom"

        keys = COLORS + GEOMETRY
        raw = await asyncio.gather(*(self._get(k) for k in keys))
        levels = {k: self._baseline(k, as_number(v)) for k, v in zip(keys, raw)}
        aspect = levels["video-aspect-override"]
        choice = "original" if aspect == -2 else next((
            k for k, n in ASPECTS.items() if aspect is not None and abs(n-aspect) < .001), None)
        result = dict(aspect=choice, rotation=levels["video-rotate"])
        zoom = levels["video-zoom"]
        if zoom is not None and -20 <= zoom <= 20 and levels["panscan"] is not None and all(
                levels[k] is not None for k in COLORS):
            presets = self.b.market and self.b.market.presets
            result["tuning"] = dict({k: round(levels[k]) for k in COLORS},
                                    mood=self.mood if tuple(levels[k] for k in COLORS) == MOODS.get(self.mood) else "custom",
                                    panscan=levels["panscan"], zoom=round(2 ** zoom, 5),
                                    preset=bool(presets and presets.video))
        return result

    async def clear_loop(self):
        if self.loop_entry is None:
            return
        # Both properties are file-local. Never touch the next file after EOF.
        if self.loop_entry == self.b.entry:
            await self._set("ab-loop-a", "no", True)
            await self._set("ab-loop-b", "no", True)
        self.loop_entry = None

    async def _loop(self, entry, params):
        if params.keys() == {"clear"} and params["clear"] is True:
            await self.clear_loop()
        elif params.keys() == {"a", "b"}:
            a, end = as_pos(params["a"]), as_pos(params["b"])
            duration = as_pos(self.b.m.get("duration"))
            if a is None or end is None or not duration or end + 1e-9 < a + .1 or end > duration:
                _bad()
            if not await self._get("seekable"):
                raise BridgeError("NOT_SEEKABLE", "当前片源不支持循环")
            await self.clear_loop()
            self.loop_entry = entry
            try:
                await self._set("ab-loop-a", a, True)
                await self._set("ab-loop-b", end, True)
                await self.b.mpv.command("seek", a, "absolute+exact", timeout=1.5)
            except MpvError:
                await self.clear_loop()
                raise
        elif params:
            _bad()
        a = end = None
        if self.loop_entry == entry:
            a = as_pos(await self._get("ab-loop-a"))
            end = as_pos(await self._get("ab-loop-b"))
        return dict(a=a, b=end)

    async def command(self, name, args):
        b = self.b
        if b.engine != "mpv" and not (name == "control.audio_delay" and b.capabilities.get("audio_delay")):
            raise BridgeError("PLAYER_UNSUPPORTED", "当前播放器不支持这项控制")
        try:
            if name == "control.hwdec":
                return await self._hwdec(args)
            if name == "control.audio_devices":
                return await self._audio_devices(args)
            if name == "control.subtitle_room":
                return await b.subtitle_room.command(args)
            path, entry = b.m.get("path"), args.get("entry")
            params = {k: v for k, v in args.items() if k != "entry"}
            if name == "control.shield":
                return await b.shield.command(entry, params)
            await self._check(entry, path)
            if name == "control.audio_delay":
                result = await self._audio(entry, path, params)
            elif name == "control.loudness":
                result = await self._loudness(params)
            elif name == "control.video_view":
                async with self._view_lock:
                    result = await self._view(params, entry, path)
            elif b.live_window.live:
                raise BridgeError("LIVE_STREAM", "直播没有固定时间轴")
            elif name in ("control.chapters", "control.chapter"):
                result = await self._chapter(name, entry, path, params)
            elif b._owned() and (name == "control.frame_step" or params):
                raise BridgeError("PERSONAL_ONLY", "请先进入个人回看，避免影响房间同步")
            elif name == "control.ab_loop":
                result = await self._loop(entry, params)
                result["available"] = not b._owned()
            elif name == "control.frame_step":
                if (params.keys() != {"step"} or type(params["step"]) is not int
                        or params["step"] not in (-1, 1)):
                    _bad()
                if b.m.get("vid") is False or await self._get("seekable") is not True:
                    raise BridgeError("NOT_SEEKABLE", "当前片源不支持逐帧播放")
                await self._set("pause", True)
                op = "frame-step" if params["step"] == 1 else "frame-back-step"
                await b.mpv.command(op, timeout=1.5)
                result = dict(step=params["step"])
            else:
                _bad()
            return dict(entry=entry, **result)
        except (asyncio.TimeoutError, MpvError):
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认操作，请重试") from None


class AudioStall:
    """Only the bridge queue mutates state. No device names, paths or track metadata."""

    def __init__(self, bridge):
        self.b = bridge
        self._probe = None
        self.reset()

    def reset(self):
        if self._probe is not None:
            self._probe.cancel()
            self._probe = None
        self._key = self._since = self._last = self._audio = None
        self.stalled = False

    def _sample(self):
        b = self.b
        if (b.engine != "mpv" or not b.frame_ready or not b.m.get("path") or b.live_window.live
                or b.loading is not None or b._quality.active is not None or b._seek_started is not None
                or b.m.get("pause") is not False or b.m.get("paused-for-cache") or b.m.get("eof-reached")
                or not b.control or not b.control.listening("playback")):
            return None
        pos, aid = as_pos(b.pos), as_int(b.m.get("aid"))
        if pos is None or aid is None or aid <= 0 or as_int(b.entry) is None:
            return None
        return b.entry, aid, pos

    def tick(self):
        """Called after the bridge's ordinary one-second time-pos read."""
        key, at = self._sample(), as_number(self.b.tick_sample_at)
        if key is None or at is None:
            self.reset()
            return
        # Seeking backwards counts as movement too. A suspended PC or late IPC
        # response is not evidence of three seconds of uninterrupted playback.
        if key != self._key or not 0 < at - self._last <= 2.5:
            self.reset()
            self._key, self._since = key, at
        elif self._probe is None:
            self._probe = asyncio.create_task(self._read(at))
        self._last = at

    async def _confirm(self, at):
        get = self.b.mpv.get
        _, aid, pos = self._key
        if as_int(await get("aid")) != aid:
            return None
        pts = as_number(await get("audio-pts"))
        # A still image, low frame rate or a long video frame need not mean a
        # stuck device. Only check native output if the audio clock also stopped.
        if pts is None:
            return None
        if pts != self._audio or at - self._since < 3:
            return pts, False
        output = await get("current-ao")
        if not isinstance(output, str) or output in ("", "null", "pcm"):
            return None
        for name in ("pause", "seeking", "paused-for-cache", "eof-reached", "core-idle"):
            if await get(name) is not False:
                return None
        if as_pos(await get("time-pos")) != pos:
            return None
        return pts, True

    async def _read(self, at):
        try:
            sample = await asyncio.wait_for(self._confirm(at), .15)
        except Exception:
            # Optional diagnosis: missing or timed-out IPC is not a stalled clock.
            sample = None
        self.b.post(self._publish, asyncio.current_task(), at, sample)

    async def _publish(self, task, at, sample):
        if task is not self._probe:
            return
        self._probe = None
        was = self.stalled
        if sample is None or at != self.b.tick_sample_at or self._key != self._sample():
            self.reset()
        else:
            if self._audio is not None and self._audio != sample[0]:
                self._since = at
            self._audio, self.stalled = sample
        if was != self.stalled:
            self.b._push_playback()
