"""Local mpv effects. Only this trusted code constructs commands and colors."""
from __future__ import annotations

import asyncio
import logging
import math
import re

from .schema import settings

log = logging.getLogger("yiqikan.presets")
LABEL = "yiqikan-market-audio"
SESSION = "user-data/yiqikan-playback-presets"
# These codecs have no ASS typesetting to preserve. Unknown/bitmap formats
# and styled ASS/SSA remain under the author's control, including danmaku.
TEXT_CODECS = frozenset(("subrip", "srt", "webvtt", "mov_text", "text", "lrc"))
SUB_OPTIONS = ("sub-font-size", "sub-outline-size", "sub-pos", "sub-border-style", "sub-back-color")


def audio_graph(values):
    """Bound all inputs again at the last boundary before native playback."""
    v = settings("audio", values)
    filters = []
    if v["bass"]:
        filters.append("bass=f=110:t=q:w=0.7:g=%.3f" % v["bass"])
    if v["voice"]:
        filters.append("equalizer=f=2200:t=q:w=1.1:g=%.3f" % v["voice"])
    c = v["compression"]
    if c:
        filters.append("acompressor=threshold=%.4f:ratio=%.3f:attack=8:release=220:makeup=1:detection=peak"
                       % (.4 - .3 * c, 1 + 5 * c))
    # Disable automatic gain compensation. The ceiling is a signal level
    # before user/system volume, never a promise about sound at the ear.
    filters.append("alimiter=limit=%.6f:level=false:latency=true" % (10 ** (v["ceiling"] / 20)))
    return ",".join(filters)


def subtitle_style(values):
    v = settings("subtitle", values)
    alpha = round(v["background"] * 255)
    return {"sub-font-size": v["size"], "sub-outline-size": v["outline"], "sub-pos": v["position"],
            "sub-border-style": "background-box" if alpha else "outline-and-shadow",
            "sub-back-color": "#%02X000000" % alpha}


VIDEO_OPTIONS = ("brightness", "contrast", "saturation", "gamma")


def _level(value):
    return type(value) in (int, float) and -100 <= value <= 100


def _adjust(base, offset):
    return min(100, max(-100, base + offset))


def video_colors(values, base):
    offsets = settings("video", values)
    return {k: _adjust(base[k], offsets[k]) for k in VIDEO_OPTIONS}


def _same(a, b):
    if type(a) in (int, float) and type(b) in (int, float):
        return math.isclose(a, b, abs_tol=1e-5)
    return a == b


def _style_record(value):
    """Only accept the five native properties returned by mpv itself."""
    return (isinstance(value, dict) and set(value) == set(SUB_OPTIONS)
            and all(type(value[k]) in (int, float) and -100000 <= value[k] <= 100000
                    for k in SUB_OPTIONS[:3])
            and isinstance(value["sub-border-style"], str)
            and re.fullmatch("[a-z-]{1,40}", value["sub-border-style"])
            and isinstance(value["sub-back-color"], str)
            and re.fullmatch("#[0-9a-fA-F]{8}", value["sub-back-color"]))


class PlaybackPresets:
    """Coalesce updates behind the bridge's current load/track selection."""
    def __init__(self, bridge):
        self.bridge = bridge
        self.mpv = bridge.mpv
        self.audio = self.subtitle = self.video = None
        self.color = {}  # native option -> [unmodified baseline, last value we wrote]
        self.graph = self.entry = None
        self.original = {}
        self.applied = {}
        self.observed = set()
        self.pending = set()
        self.warned = set()
        self.recovered = False

    def update(self, audio, subtitle, video=None):
        if audio != self.audio:
            self.audio = audio
            self.schedule("audio")
        if subtitle != self.subtitle:
            self.subtitle = subtitle
            self.schedule("subtitle")
        if video != self.video:
            self.video = video
            self.schedule("video")

    def schedule(self, kind):
        if not self.pending:
            self.bridge.post(self._flush)
        self.pending.add(kind)

    def media_changed(self, *, tracks_only=False):
        if not tracks_only and (self.audio or self.graph):
            self.schedule("audio")
        if not tracks_only and (self.video or self.color):
            self.schedule("video")
        if self.subtitle or self.applied:
            self.schedule("subtitle")

    def _record(self):
        # Named, volatile mpv memory survives a bridge restart, never a player
        # restart. Do not store an IPC endpoint, path, title or track name.
        record = {}
        if self.color:
            record["color"] = self.color
        if self.graph:
            record["graph"] = self.graph
        if self.applied:
            record.update(entry=self.entry, original=self.original, applied=self.applied)
        return record

    async def _recover(self, pending):
        record = await asyncio.wait_for(self.mpv.get(SESSION), .5)
        self.recovered = True
        if not isinstance(record, dict):
            return
        color = record.get("color")
        if (isinstance(color, dict) and color and color.keys() <= set(VIDEO_OPTIONS)
                and all(isinstance(v, list) and len(v) == 2 and all(map(_level, v)) for v in color.values())):
            self.color = color
            pending.add("video")
        graph = record.get("graph")
        if isinstance(graph, str) and 0 < len(graph) <= 1024:
            self.graph = graph  # comparison only, never used to construct an af command
            pending.add("audio")
        if (type(record.get("entry")) is int and _style_record(record.get("original"))
                and _style_record(record.get("applied"))):
            self.entry = record["entry"]
            self.original, self.applied = record["original"], record["applied"]
            pending.add("subtitle")

    async def _flush(self):
        pending, self.pending = self.pending, set()
        if not self.recovered:
            try:
                await self._recover(pending)
            except Exception as exc:
                log.warning("preset recovery unavailable (%s)", type(exc).__name__)
                return
        before = self._record()
        for kind, apply, title in (("audio", self._audio, "音效"), ("subtitle", self._subtitle, "字幕"),
                                   ("video", self._video, "画面")):
            if kind not in pending:
                continue
            try:
                await apply()
                self.warned.discard(kind)
            except Exception as exc:
                # Do not include IPC arguments, media metadata or user settings.
                log.warning("%s preset unavailable (%s)", kind, type(exc).__name__)
                if kind not in self.warned:
                    self.warned.add(kind)
                    self.bridge.toast("error", title + "预设未能应用，请检查播放器设置或切换预设")
        if before != self._record():
            await self._remember()

    async def _remember(self):
        try:
            await self.mpv.command("set_property", SESSION, self._record(), timeout=.5)
        except Exception as exc:
            log.warning("preset recovery record unavailable (%s)", type(exc).__name__)

    def baseline(self, key, actual):
        # An external control may have changed an option. Never undo a newer edit.
        pair = self.color.get(key)
        return pair[0] if pair and _same(actual, pair[1]) else actual

    async def set_brightness(self, base):
        await self.set_color("brightness", base)

    async def set_color(self, key, base):
        # The slider owns the baseline, even if the active offset clips to ±100.
        if key not in VIDEO_OPTIONS or not _level(base):
            raise ValueError("invalid manual color adjustment")
        shift = self.video[key] if self.video and key in self.color else 0
        effective = _adjust(base, shift)
        await self.mpv.command("set_property", key, effective, timeout=.75)
        if key in self.color:
            self.color[key] = [base, effective]
            await self._remember()

    async def _write_color(self, values):
        # No untrusted string becomes a property name or a native command.
        names = [k for k in VIDEO_OPTIONS if k in values]
        replies = await asyncio.gather(*(self.mpv.command("set_property", k, values[k], timeout=.5)
                                         for k in names), return_exceptions=True)
        return {k for k, result in zip(names, replies) if isinstance(result, BaseException)}

    async def _video(self):
        wanted = self.video
        if wanted is None and not self.color:
            return
        current = dict(zip(VIDEO_OPTIONS, await self._read(*VIDEO_OPTIONS)))
        if self.video != wanted:
            return
        if not all(map(_level, current.values())):
            raise ValueError("invalid native color levels")
        base = {k: self.baseline(k, v) for k, v in current.items()}
        target = video_colors(wanted, base) if wanted is not None else base
        changes = {k: v for k, v in target.items() if not _same(v, current[k])}
        if changes and await self._write_color(changes):
            # A timed out IPC write may have succeeded. Restore the entire owned
            # subset, retaining a record only for properties still unconfirmed.
            restore = {k: base[k] for k in base if k in changes or not _same(base[k], current[k])}
            failed = await self._write_color(restore)
            self.color = {}
            for k in failed:
                # A failed revocation must not lose the pre-preset value. Keep
                # ownership if a later load/reconnect needs to retry the undo.
                try:
                    actual, = await self._read(k)
                except Exception:
                    actual = current[k] if wanted is None else target[k]
                if (not _same(actual, base[k]) and _level(actual)
                        and (_same(actual, current[k]) or _same(actual, target[k]))):
                    self.color[k] = [base[k], actual]
            raise ValueError("video write failed")
        self.color = {k: [base[k], v] for k, v in target.items()} if wanted is not None else {}

    async def _audio(self):
        wanted = self.audio
        graph = audio_graph(wanted) if wanted else None
        if graph is None and self.graph is None:
            return
        chain = await self.mpv.command("get_property", "af", timeout=.75)
        if self.audio != wanted:
            return  # a newer choice or a revocation is already queued
        matches = [f for f in chain if f.get("label") == LABEL]
        if matches:
            item = matches[0]
            current = item.get("params", {}).get("graph")
            if (len(matches) != 1 or item.get("name") != "lavfi" or not current or
                    current != self.graph):
                # A user changed or owns this label. Never replace their chain.
                self.graph = None
                raise ValueError("audio label in use")
            if current == graph:
                self.graph = graph
                return
        if graph:
            # mpv replaces the matching label in-place, leaving other filters alone.
            await self.mpv.command("af", "add", "@" + LABEL + ":lavfi=[" + graph + "]", timeout=.75)
        elif matches:
            await self.mpv.command("af", "remove", "@" + LABEL, timeout=.75)
        self.graph = graph

    async def _current(self, entry):
        if self.bridge.loading or self.bridge.entry != entry:
            return False
        index = await self.mpv.command("get_property", "playlist-playing-pos", timeout=.5)
        return (type(index) is int and index >= 0 and
                await self.mpv.command("get_property", "playlist/%d/id" % index, timeout=.5) == entry)

    async def _read(self, *names):
        return await asyncio.gather(*(self.mpv.command("get_property", k, timeout=.5) for k in names))

    async def _write(self, values):
        # Enqueue one batch. Wait for every reply before considering rollback.
        # Our records keep the plain position. Only the written value makes
        # room for controls that currently cover the edge of the picture.
        room, sent = self.bridge.subtitle_room, dict(values)
        if "sub-pos" in sent:
            sent["sub-pos"] = room.aim(values["sub-pos"])
        replies = await asyncio.gather(*(self.mpv.command("set_property", "file-local-options/" + k, v,
                                                          timeout=.5) for k, v in sent.items()),
                                       return_exceptions=True)
        failed = [k for k, result in zip(sent, replies) if isinstance(result, BaseException)]
        if "sub-pos" in sent and "sub-pos" not in failed:
            room.keep("sub-pos", values["sub-pos"], sent["sub-pos"])
        return failed

    async def _subtitle(self):
        wanted = self.subtitle
        if wanted:
            for prop in ("sid", "secondary-sid"):
                if prop not in self.observed:
                    await asyncio.wait_for(self.mpv.observe(prop), .5)
                    self.observed.add(prop)
        entry = self.bridge.entry
        if type(entry) is not int or self.bridge.loading:
            # The existing item may still be under adoption after reconnect.
            return
        if self.entry != entry:
            # mpv itself resets file-local options on a new item. Never
            # replay an old movie's values onto a different item.
            self.entry = entry
            self.original, self.applied = {}, {}
        style = {}
        if wanted:
            sid, second = await self._read("sid", "secondary-sid")
            managed = {overlay.track for overlay in self.bridge._overlays.values()}
            if (type(sid) is int and sid not in managed and (not second or second in managed)
                    and await asyncio.wait_for(self.mpv.get("current-tracks/sub/codec"), .5) in TEXT_CODECS):
                style = subtitle_style(wanted)
        if style == self.applied:
            return
        room = self.bridge.subtitle_room
        room.settle()
        actual = dict(zip(SUB_OPTIONS, await self._read(*SUB_OPTIONS)))
        actual["sub-pos"] = room.base("sub-pos", actual["sub-pos"])
        # A user may adjust an option externally while a preset is active.
        # Only revert our own writes, preserving the user's newer selection.
        original = {k: self.original[k] if k in self.applied and _same(v, self.applied[k]) else v
                    for k, v in actual.items()}
        changes = {k: v for k, v in (style or original).items() if not _same(v, actual[k])}
        if changes:
            if not await self._current(entry) or self.subtitle != wanted:
                return
            failed = await self._write(changes)
            if failed:
                # Even if a single option is unsupported, leave no partial style.
                if await self._current(entry):
                    restore = {k: v for k, v in original.items()
                               if k not in failed and (k in changes or not _same(v, actual[k]))}
                    failed = set(failed) | set(await self._write(restore))
                    self.applied = {k: v for k, v in self.applied.items() if k in failed}
                    self.original = original if self.applied else {}
                raise ValueError("subtitle write failed")
        self.original, self.applied = (original, style) if style else ({}, {})
