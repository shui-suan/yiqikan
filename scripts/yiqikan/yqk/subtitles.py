"""Local subtitle ownership. No filenames leave the player process boundary."""
from __future__ import annotations

from dataclasses import dataclass
import os
import re

from .common import BridgeError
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


async def control(bridge, kind, payload):
    mpv = bridge.mpv
    entry = bridge.entry
    if type(entry) is not int or not bridge.m.get("path") or bridge.loading:
        raise BridgeError("PLAYER_UNAVAILABLE", "请先打开影片，再加载字幕")
    if kind != "control.subtitles" and (type(payload.get("entry")) is not int or payload["entry"] != entry):
        raise BridgeError("STALE_MEDIA", "已切换影片，请重新选择字幕")
    try:
        managed = {overlay.track for overlay in bridge._overlays.values()}
        secondary = await mpv.get("secondary-sid")
        tracks = {i: t for i, t in (await _tracks(mpv)).items() if i not in managed}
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
            elif keys == {"delay"} and type(payload["delay"]) in (int, float) and -30 <= payload["delay"] <= 30:
                await mpv.command("set_property", "file-local-options/sub-delay", round(payload["delay"], 3))
            else:
                raise BridgeError("BAD_REQUEST", "无效的字幕轨或时间调整")
        selected = await mpv.get("sid")
        return {"entry": entry, "visible": await mpv.get("sub-visibility") is not False,
                "delay": round(await mpv.get("sub-delay") or 0, 3),
                "tracks": [{"id": i, "selected": i == selected, "secondary": i == secondary,
                            "language": _metadata(t.get("lang")), "codec": _metadata(t.get("codec")),
                            "external": bool(t.get("external"))} for i, t in list(tracks.items())[:128]]}
    except MpvError:
        raise BridgeError("SUBTITLE_FAILED", "播放器无法应用字幕，请检查字幕格式或重试")
