"""Local audio and subtitle ownership. No filenames leave the player process boundary."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
import re

from .common import BridgeError, as_number
from .media import same_target
from .mpvipc import MpvError


def _busy():
    return BridgeError("SUBTITLE_BUSY", "当前字幕轨已占用，已保留原字幕。请先关闭第二字幕，再加载弹幕。")


async def _tracks(mpv):
    return {t["id"]: t for t in await mpv.get("track-list") or ()
            if isinstance(t, dict) and t.get("type") == "sub" and type(t.get("id")) is int}


@dataclass
class Overlay:
    path: str
    track: int
    secondary: bool
    override: object
    visible: object

    @property
    def visibility(self):
        return "secondary-sub-visibility" if self.secondary else "sub-visibility"

    async def remove(self, mpv):
        # IDs are reused after loadfile. Check both markers before removing anything.
        t = (await _tracks(mpv)).get(self.track)
        if not t or not same_target(t.get("external-filename"), self.path):
            return
        selected = await mpv.get("secondary-sid" if self.secondary else "sid")
        await mpv.command("sub-remove", self.track)
        if self.secondary:
            # File-local writes do not leak into the next movie, even on abort.
            if await mpv.get("secondary-sub-ass-override") in (False, "no"):
                await mpv.set("file-local-options/secondary-sub-ass-override", self.override)
            if selected == self.track and self.visible is not None:
                await mpv.set("file-local-options/secondary-sub-visibility", self.visible)


async def attach(mpv, path, title):
    """Prefer a free secondary slot, even when a user loads their .srt later."""
    before = await _tracks(mpv)
    if any(same_target(t.get("external-filename"), path) for t in before.values()):
        raise _busy()  # this path is already managed by someone else
    override = await mpv.get("secondary-sub-ass-override")
    secondary = override is not None
    slot = "secondary-sid" if secondary else "sid"
    if await mpv.get(slot):
        raise _busy()
    # On older builds danmaku must occupy the primary slot. Never shift it
    # by a delay left over from local captions, or erase the user's setting.
    if not secondary and as_number(await mpv.get("sub-delay")) != 0:
        raise BridgeError("SUBTITLE_BUSY", "当前播放器仅支持主字幕轨，请先将字幕延迟归零再加载弹幕。")
    visible = await mpv.get("secondary-sub-visibility") if secondary else None
    await mpv.command("sub-add", path, "auto" if secondary else "select", title)
    added = next((i for i, t in (await _tracks(mpv)).items()
                  if i not in before and same_target(t.get("external-filename"), path)), None)
    if added is None:
        raise BridgeError("SUBTITLE_FAILED", "播放器没有加载弹幕轨道")
    overlay = Overlay(path, added, secondary, override, visible)
    if secondary:
        try:
            if await mpv.get(slot):
                raise _busy()
            # mpv strips \move, \pos and colors from secondary ASS by default.
            await mpv.command("set_property", "file-local-options/secondary-sub-ass-override", "no")
            await mpv.command("set_property", slot, added)
        except (MpvError, BridgeError):
            await overlay.remove(mpv)
            raise
    return overlay


EXTENSIONS = {".srt", ".vtt", ".ass", ".ssa", ".lrc"}


def _metadata(value):
    # A title or external-filename can contain the user's absolute path or a
    # signed URL. Only return short language / codec tokens for local display.
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,16}", value) else ""


async def _current(bridge, entry, path):
    # An external load can reuse track IDs before the queued start-file event.
    if not await asyncio.wait_for(bridge._native_entry_matches(entry, path), .5):
        raise BridgeError("STALE_MEDIA", "影片已切换，请重新选择轨道")


async def _audio(bridge, kind, payload, entry, path):
    mpv = bridge.mpv
    try:
        switching = kind == "control.audio_track"
        if not switching and payload:
            raise BridgeError("BAD_REQUEST", "读取音轨无需参数")
        raw = await mpv.command("get_property", "track-list")
        if not isinstance(raw, list):
            raise BridgeError("AUDIO_FAILED", "未能读取音轨，请重试")
        tracks = {t["id"]: t for t in raw if isinstance(t, dict) and t.get("type") == "audio"
                  and type(t.get("id")) is int and t["id"] > 0}
        if switching:
            track = payload.get("id")
            if set(payload) != {"entry", "id"} or type(track) is not int or track not in tracks:
                raise BridgeError("BAD_REQUEST", "无效的音轨")
            await _current(bridge, entry, path)
            await mpv.command("set_property", "file-local-options/aid", track)
        selected = await mpv.get("aid")
        if type(selected) is not int:
            selected = None
        await _current(bridge, entry, path)
        if switching and selected != track:
            raise BridgeError("AUDIO_FAILED", "播放器未确认音轨切换")
        ids = list(tracks)[:128]
        if selected in tracks and selected not in ids:
            ids[-1] = selected  # keep the current selection even in a very long list
        return {"entry": entry, "tracks": [
            {"id": i, "selected": i == selected, "language": _metadata(tracks[i].get("lang")),
             "codec": _metadata(tracks[i].get("codec"))} for i in ids]}
    except (asyncio.TimeoutError, MpvError):
        raise BridgeError("AUDIO_FAILED", "未能读取或切换音轨，请重试") from None


def _delay(keys, payload, current):
    if keys == {"reset"} and payload["reset"] is True:
        return 0
    if keys == {"delay"}:
        target = as_number(payload["delay"])
    elif keys == {"step"}:
        step = as_number(payload["step"])
        if step is None or not .001 <= abs(step) <= 1 or current is None:
            raise BridgeError("BAD_REQUEST", "单次字幕调整为 0.001 至 1 秒")
        target = round(current + step, 3)
    else:
        target = None
    if target is None or not -30 <= target <= 30:
        raise BridgeError("BAD_REQUEST", "字幕延迟须在正负 30 秒内")
    return round(target, 3)


async def control(bridge, kind, payload):
    # Bound the complete operation, including optional property reads whose
    # default IPC timeout would otherwise stall the shared serial queue.
    try:
        return await asyncio.wait_for(_control(bridge, kind, payload), 2.)
    except asyncio.TimeoutError:
        audio = kind in ("control.audio_tracks", "control.audio_track")
        raise BridgeError("AUDIO_FAILED" if audio else "SUBTITLE_FAILED", "读取或切换轨道超时，请重试") from None


async def _control(bridge, kind, payload):
    mpv, entry, source = bridge.mpv, bridge.entry, bridge.m.get("path")
    if type(entry) is not int or not source or bridge.loading or bridge._short_open:
        raise BridgeError("PLAYER_UNAVAILABLE", "请先打开影片，再选择轨道")
    if kind not in ("control.subtitles", "control.audio_tracks") and (
            type(payload.get("entry")) is not int or payload["entry"] != entry):
        raise BridgeError("STALE_MEDIA", "已切换影片，请重新选择轨道")
    if kind in ("control.audio_tracks", "control.audio_track"):
        return await _audio(bridge, kind, payload, entry, source)
    try:
        managed = {overlay.track for overlay in bridge._overlays.values()}
        primary_overlay = any(not layer.secondary for layer in bridge._overlays.values())
        secondary = await mpv.get("secondary-sid")
        tracks = {i: t for i, t in (await _tracks(mpv)).items() if i not in managed}
        if kind != "control.subtitles":
            await _current(bridge, entry, source)
            if primary_overlay:
                raise BridgeError("SUBTITLE_BUSY", "主字幕轨正用于弹幕，请先停用弹幕再调整字幕")
        if kind == "control.subtitle_file":
            path = payload.get("path")
            if (not isinstance(path, str) or not os.path.isabs(path) or "\0" in path
                    or os.path.splitext(path)[1].lower() not in EXTENSIONS):
                raise BridgeError("INVALID_SUBTITLE", "请选择 SRT、ASS、SSA、VTT 或 LRC 字幕文件")
            try:
                if not os.path.isfile(path) or not 0 < os.path.getsize(path) <= 16 * 1024 * 1024:
                    raise OSError()
            except OSError:
                raise BridgeError("INVALID_SUBTITLE", "字幕无法读取、为空或超过 16 MB")
            existing = next((i for i, t in tracks.items() if same_target(t.get("external-filename"), path)), None)
            if existing is None:
                await mpv.command("sub-add", path, "select", "本地字幕")
                tracks = {i: t for i, t in (await _tracks(mpv)).items() if i not in managed}
                if not any(same_target(t.get("external-filename"), path) for t in tracks.values()):
                    raise BridgeError("INVALID_SUBTITLE", "无法解析字幕内容")
            elif existing == secondary:
                raise _busy()
            else:
                await mpv.command("set_property", "file-local-options/sid", existing)
            await mpv.command("set_property", "file-local-options/sub-visibility", True)
        elif kind == "control.subtitle":
            keys = set(payload) - {"entry"}
            if keys == {"id"} and type(payload["id"]) is int and payload["id"] in tracks:
                if payload["id"] == secondary:
                    raise _busy()
                await mpv.command("set_property", "file-local-options/sid", payload["id"])
                await mpv.command("set_property", "file-local-options/sub-visibility", True)
            elif keys == {"visible"} and type(payload["visible"]) is bool:
                await mpv.command("set_property", "file-local-options/sub-visibility", payload["visible"])
            elif keys in ({"delay"}, {"step"}, {"reset"}):
                primary = await mpv.get("sid")
                if type(primary) is not int or primary not in tracks or primary == secondary:
                    raise BridgeError("NO_SUBTITLE", "请先选择主字幕")
                target = _delay(keys, payload, as_number(await mpv.get("sub-delay")))
                await _current(bridge, entry, source)
                await mpv.command("set_property", "file-local-options/sub-delay", target)
                confirmed = as_number(await mpv.get("sub-delay"))
                if confirmed is None or abs(confirmed - target) > .0005:
                    raise BridgeError("SUBTITLE_FAILED", "播放器未确认字幕延迟，请重试")
            else:
                raise BridgeError("BAD_REQUEST", "无效的字幕轨或时间调整")
        selected = await mpv.get("sid")
        if type(selected) is not int:
            selected = None
        visible = await mpv.get("sub-visibility") is not False
        delay = as_number(await mpv.get("sub-delay"))
        await _current(bridge, entry, source)
        return {"entry": entry, "visible": visible,
                "can_delay": (not primary_overlay and selected in tracks and selected != secondary
                              and delay is not None),
                "delay": round(delay or 0, 3),
                "tracks": [{"id": i, "selected": i == selected, "secondary": i == secondary,
                            "language": _metadata(t.get("lang")), "codec": _metadata(t.get("codec")),
                            "external": bool(t.get("external"))} for i, t in list(tracks.items())[:128]]}
    except MpvError:
        raise BridgeError("SUBTITLE_FAILED", "播放器无法应用字幕，请检查字幕格式或重试")
