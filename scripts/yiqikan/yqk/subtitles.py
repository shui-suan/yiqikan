"""Audio, captions and overlays. Only desktop track replies may include local basenames."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import os
import re

from . import subtitle_encoding, track_preferences
from .common import MAX_LINE, BridgeError, as_number
from .media import same_target
from .mpvipc import MpvError
from .queue_store import local_filename

log = logging.getLogger("yiqikan.subtitles")

AUDIO_EXTENSIONS = {".mka", ".flac", ".aac", ".ac3", ".opus", ".wav", ".mp3",
                    ".ogg", ".m4a", ".dts", ".eac3", ".wma"}


def _busy():
    return BridgeError("SUBTITLE_BUSY", "当前字幕轨已占用，已保留原字幕。请先关闭第二字幕，再加载弹幕。")


def _primary_only(track, secondary):
    if track == secondary:
        raise BridgeError("SUBTITLE_BUSY", "该轨道正用作第二字幕，请先关闭第二字幕再设为主字幕")


async def _tracks(mpv):
    return _by_type(await mpv.get("track-list") or (), "sub")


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
    # Even builds without secondary ASS styling may already have a second
    # caption. Do not fall back to primary danmaku in that case.
    if await mpv.get("secondary-sid") or (not secondary and await mpv.get("sid")):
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
            if await mpv.command("get_property", "secondary-sid"):
                raise _busy()
            # mpv strips \move, \pos and colors from secondary ASS by default.
            await mpv.command("set_property", "file-local-options/secondary-sub-ass-override", "no")
            await mpv.command("set_property", "file-local-options/secondary-sid", added)
        except (MpvError, BridgeError):
            await overlay.remove(mpv)
            raise
    return overlay


def clear(bridge):
    # A DAV response may still be in flight. Let its worker close any
    # just-created snapshot, but never attach it to the next entry.
    bridge._dav_sub_job = None
    files = getattr(bridge, "_caption_files", {})
    for caption in files.values():
        caption.close()
    files.clear()


def _metadata(value):
    # A title or external-filename can contain the user's absolute path or a
    # signed URL. Only return short language / codec tokens for local display.
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,16}", value) else ""


async def _current(bridge, entry, path, *, timeout=.5):
    # An external load can reuse track IDs before the queued start-file event.
    if not await asyncio.wait_for(bridge._native_entry_matches(entry, path), timeout):
        raise BridgeError("STALE_MEDIA", "影片已切换，请重新选择轨道")


def _caption(bridge, track):
    item = getattr(bridge, "_caption_files", {}).get(track["id"])
    source = track.get("external-filename")
    if item and _local_path(source) and same_target(source, item.path):
        return item
    return None


def _local_path(path):
    # Never probe UNC shares, device paths or a stream's external URLs.
    return (isinstance(path, str) and "\0" not in path and os.path.isabs(path)
            and not os.path.normcase(path).startswith(("//", "\\\\")))


def _sidecar(bridge, track):
    """Only reopen a local file the user picked or mpv loaded beside the movie."""
    caption = _caption(bridge, track)
    if caption:
        return caption.original if caption.encoding else None
    path, movie = track.get("external-filename"), bridge.m.get("path")
    if not track.get("external") or not _local_path(path) or not _local_path(movie):
        return None
    stem, ext = os.path.splitext(os.path.normcase(path))
    base = os.path.splitext(os.path.normcase(movie))[0]
    if (ext.lower() in subtitle_encoding.EXTENSIONS and (stem == base or stem.startswith(base + "."))
            and same_target(os.path.dirname(movie), os.path.dirname(path))):
        return path
    return None


def _local_tracks(bridge, tracks):
    managed = {o.track for o in bridge._overlays.values()}
    return {i: t for i, t in tracks.items() if i not in managed}


def _track_filename(bridge, track):
    """Use the source of an actual external track, never mpv's free-form title."""
    path = track.get("external-filename")
    if track.get("external") is not True or not _local_path(path):
        return ""
    if track["type"] == "sub":
        # Re-encoded and auto-discovered tracks refer to private snapshots.
        caption = _caption(bridge, track)
        if caption:
            path = caption.original
        elif (os.path.splitext(path)[1].lower() not in subtitle_encoding.EXTENSIONS
              or os.path.basename(os.path.dirname(path)).startswith("yqk-sub-")):
            return ""
    elif os.path.splitext(path)[1].lower() not in AUDIO_EXTENSIONS:
        return ""
    if not _local_path(path) or ".." in path.replace("\\", "/").split("/"):
        return ""
    return local_filename(path)


def _local_labels(bridge, rows, tracks):
    """Decorate fresh reply rows only. Never mutate mpv data or saved preferences."""
    # Reserve half the 64 KiB frame for the 128 regular rows and envelope.
    # Preserve labels on both active captions even if the list is very long.
    budget = MAX_LINE // 2
    for row in sorted(rows, key=lambda r: not (r["selected"] or r.get("secondary"))):
        name = _track_filename(bridge, tracks[row["id"]])
        if name:
            cost = len(name.encode("utf-8")) + len(',"local_title":""')
            if cost <= budget:
                row["local_title"] = name
                budget -= cost


async def _load_caption(bridge, tracks, path, requested, secondary, *, check_timeout=.5):
    """Select a caption, keeping the old track until its replacement is confirmed."""
    mpv, entry, source = bridge.mpv, bridge.entry, bridge.m["path"]
    if not isinstance(path, str) or not path or "\0" in path:
        raise BridgeError("INVALID_SUBTITLE", "请选择本机字幕文件")
    if any(same_target(layer.path, path) for layer in bridge._overlays.values()):
        raise _busy()
    old = next((t for t in tracks.values()
                if same_target(_sidecar(bridge, t) or t.get("external-filename"), path)), None)
    previous = _caption(bridge, old) if old else None
    if old:
        _primary_only(old["id"], secondary)
    if previous and requested == previous.requested:
        await _current(bridge, entry, source, timeout=check_timeout)
        await mpv.command("set_property", "file-local-options/sid", old["id"])
        return old["id"]
    loop = asyncio.get_running_loop()
    prepare = (subtitle_encoding.prepare_auto if old and (not previous or previous.automatic)
               else subtitle_encoding.prepare)
    caption = await loop.run_in_executor(None, prepare, path, requested)
    try:
        await _current(bridge, entry, source, timeout=check_timeout)
        if old and same_target(old.get("external-filename"), caption.path):
            selected = old["id"]
            await mpv.command("set_property", "file-local-options/sid", selected)
        else:
            lang = _metadata(old.get("lang")) if old else ""
            await mpv.command("sub-add", caption.path, "select", "本地字幕", lang)
            current = await _tracks(mpv)
            selected = next((i for i, t in current.items() if i not in tracks
                             and same_target(t.get("external-filename"), caption.path)), None)
            if selected is None or await mpv.get("sid") != selected:
                raise BridgeError("INVALID_SUBTITLE", "无法解析字幕内容")
            await _current(bridge, entry, source, timeout=check_timeout)
            if (old and same_target(current.get(old["id"], {}).get("external-filename"),
                                    old.get("external-filename")) and old["id"] != await mpv.get("secondary-sid")):
                await mpv.command("sub-remove", old["id"])
        if previous:
            bridge._caption_files.pop(old["id"]).close()
        bridge._caption_files[selected] = caption
        return selected
    finally:
        if not any(current is caption for current in bridge._caption_files.values()):
            caption.close()


async def restore(bridge):
    if (getattr(bridge, "engine", None) != "mpv" or "yiqikan-desktop-" not in str(bridge.mpv.path)
            or type(bridge.entry) is not int or not bridge.m.get("path") or bridge.live_window.live):
        return
    library = getattr(bridge, "_library", None)
    if library and library.library:
        key = next((k for k, url in library.streams.items() if url == bridge.m["path"]), None)
        if key:
            _discover_remote(bridge, library.library, key)
            return
    try:
        # Initial seek / video output setup can delay mpv's identity replies
        # past the interactive 500 ms deadline. Share this single budget with
        # discovery and initial track selection. Never skip the identity check.
        await asyncio.wait_for(_restore(bridge), 1.5)
    except asyncio.TimeoutError:
        log.warning("local track restore timed out")
    except (BridgeError, MpvError, ValueError, OSError):
        # Failed preferences or a malformed sidecar must never fail playback.
        log.info("could not apply local track preferences")


def _discover_remote(bridge, library, key):
    """Do network I/O off the serial command queue. Recheck identity on that queue."""
    entry, movie = bridge.entry, bridge.m["path"]

    def current():
        return (bridge._dav_sub_job is task and bridge.entry == entry and not bridge.loading
                and bridge._library.library is library and bridge._library.streams.get(key) == movie
                and bridge.m.get("path") == movie)

    async def add(caption, language):
        mpv = bridge.mpv
        tracks = await _tracks(mpv)
        # mpv also forces the movie's file-local container on sub-add.
        # Pin only the validated subtitle parser during this command, then
        # restore the movie parser. Keep the protocol allowlist intact.
        option = "file-local-options/demuxer-lavf-format"
        movie_format = bridge._library.formats.get(movie)
        if not movie_format:
            return
        parser = subtitle_encoding.REMOTE_PARSERS[os.path.splitext(caption.path)[1]]
        await _current(bridge, entry, movie)
        try:
            await mpv.command("set_property", option, parser)
            await mpv.command("sub-add", caption.path, "auto", "片库字幕", language)
        finally:
            await _current(bridge, entry, movie)
            await mpv.command("set_property", option, movie_format, timeout=.5)
        selected = next((i for i, t in (await _tracks(mpv)).items()
                         if i not in tracks and same_target(t.get("external-filename"), caption.path)), None)
        if selected is not None:
            await _current(bridge, entry, movie)
            bridge._caption_files[selected] = caption
            # Don't displace an embedded or manually loaded track while a
            # slow network request completes. Never touch secondary-sid.
            if not tracks and not await mpv.get("sid"):
                await mpv.command("set_property", "file-local-options/sid", selected)

    async def install(caption, language):
        try:
            if current():
                await asyncio.wait_for(add(caption, language), 1.)
        except (BridgeError, MpvError, asyncio.TimeoutError):
            pass  # an optional caption must not interrupt the film
        finally:
            if not any(c is caption for c in bridge._caption_files.values()):
                caption.close()

    async def fetch():
        try:
            items = library.captions(key)
            while current():
                result = await asyncio.to_thread(next, items, None)
                if result is None:
                    return
                if not current():
                    result[0].close()
                    return
                bridge.post(install, *result)
        except (BridgeError, OSError, ValueError):
            pass

    task = bridge._dav_sub_job = asyncio.create_task(fetch())


def _by_type(raw, kind):
    return {t["id"]: t for t in raw if isinstance(t, dict) and t.get("type") == kind
            and type(t.get("id")) is int and t["id"] > 0}


async def _discover(bridge, tracks, row):
    """Open validated snapshots without selecting them or disturbing the secondary slot."""
    mpv, entry, movie = bridge.mpv, bridge.entry, bridge.m["path"]
    files = await asyncio.to_thread(subtitle_encoding.discover, movie)
    encodings = {row[k]["tag"]: row[k]["encoding"] for k in ("secondary", "subtitle") if k in row}
    first = None
    for path, language in files:
        if (any(same_target(t.get("external-filename"), path) for t in tracks.values())
                or any(same_target(c.original, path) for c in bridge._caption_files.values())
                or any(same_target(o.path, path) for o in bridge._overlays.values())):
            continue
        requested = encodings.get(track_preferences.tag({}, path), "auto") if encodings else "auto"
        try:
            caption = await asyncio.to_thread(subtitle_encoding.prepare_auto, path, requested)
        except (BridgeError, OSError, ValueError):
            continue
        try:
            await _current(bridge, entry, movie, timeout=None)
            try:
                await mpv.command("sub-add", caption.path, "auto", "本地字幕", language)
            except MpvError:
                continue  # one malformed caption must not hide the rest
            new = _local_tracks(bridge, await _tracks(mpv))
            for i, track in new.items():
                if i not in tracks and same_target(track.get("external-filename"), caption.path):
                    bridge._caption_files[i] = caption
                    first = first or i
            tracks = new
        finally:
            if not any(current is caption for current in bridge._caption_files.values()):
                caption.close()
    return tracks, first


async def _restore(bridge):
    mpv, entry, source = bridge.mpv, bridge.entry, bridge.m["path"]
    defaults, row = ({}, {}) if bridge.is_substitute() else await track_preferences.read(bridge)
    if not _local_path(source) and not row and not any(defaults.values()):
        return
    if "audio_delay" in row:
        await _current(bridge, entry, source, timeout=None)
        await mpv.set("file-local-options/audio-delay", row["audio_delay"])
    raw = await mpv.get("track-list")
    if not isinstance(raw, list):
        return
    audio = track_preferences.choose(_by_type(raw, "audio"), row.get("audio"), defaults.get("audio"))
    if audio:
        await _current(bridge, entry, source, timeout=None)
        await mpv.command("set_property", "file-local-options/aid", audio)
    tracks = _local_tracks(bridge, _by_type(raw, "sub"))
    if any(not o.secondary for o in bridge._overlays.values()):
        return
    saved = row.get("subtitle")
    first = None
    if _local_path(source):
        tracks, first = await _discover(bridge, tracks, row)
    if not tracks:
        return
    secondary = await mpv.get("secondary-sid")
    tracks.pop(secondary, None)
    # The generated snapshot changes on every load. Match the original
    # filename against the saved opaque tag, including after track reordering.
    choices = dict(tracks)
    for i, track in tracks.items():
        if caption := _caption(bridge, track):
            choices[i] = {**track, "external-filename": caption.original}
    # Never infer a second caption from language or reuse a bare track ID.
    # A native selection and even a hidden overlay own the secondary slot.
    second = None
    if not bridge._overlays and (secondary is False or secondary == "no"):
        second = track_preferences.choose(choices, row.get("secondary"), None)
    wanted = track_preferences.choose(choices, saved, defaults.get("subtitle"))
    if first is not None and first == second:
        first = next((i for i in tracks if i != second and i in bridge._caption_files), None)
    selected = wanted or await mpv.get("sid") or first
    if type(selected) is int and selected in tracks:
        if saved and saved["tag"] != track_preferences.tag(choices[selected]):
            saved = None
        path = _sidecar(bridge, tracks[selected])
        if path:
            selected = await _load_caption(bridge, tracks, path, saved["encoding"] if saved else "auto",
                                           secondary, check_timeout=None)
        elif wanted or selected == first:
            await _current(bridge, entry, source, timeout=None)
            await mpv.command("set_property", "file-local-options/sid", selected)
        if saved and await mpv.get("sid") == selected:
            await _current(bridge, entry, source, timeout=None)
            await mpv.command("set_property", "file-local-options/sub-delay", saved["delay"])
            await mpv.command("set_property", "file-local-options/sub-visibility", saved["visible"])
    if second and second != selected and await mpv.get("secondary-sid") == secondary:
        await _secondary(bridge, second, tracks, entry, source, check_timeout=None)


async def _audio_tracks(mpv):
    raw = await mpv.command("get_property", "track-list")
    if not isinstance(raw, list):
        raise BridgeError("AUDIO_FAILED", "未能读取音轨，请重试")
    return _by_type(raw, "audio")


def _external_audio(tracks, filename):
    return next((i for i, t in tracks.items() if isinstance(t.get("external-filename"), str)
                 and same_target(t["external-filename"], filename)), None)


async def _audio(bridge, kind, payload, entry, path, local_names):
    mpv = bridge.mpv
    try:
        filename = None
        if kind == "control.audio_file":
            from .local_inputs import checked_file
            if set(payload) - {"entry"} != {"path"}:
                raise BridgeError("BAD_REQUEST", "请选择本机音频文件")
            filename = await asyncio.get_running_loop().run_in_executor(
                None, checked_file, payload["path"], AUDIO_EXTENSIONS)
        elif kind == "control.audio_tracks" and payload:
            raise BridgeError("BAD_REQUEST", "读取音轨无需参数")
        tracks = await _audio_tracks(mpv)
        track = None
        if filename:
            track = _external_audio(tracks, filename)
            if track is None:
                await _current(bridge, entry, path)
                # Add without changing playback until mpv confirms a matching
                # audio track and the same movie is still current.
                await mpv.command("audio-add", filename, "auto", "本地音轨")
                tracks = await _audio_tracks(mpv)
                track = _external_audio(tracks, filename)
                if track is None:
                    raise BridgeError("AUDIO_FAILED", "未找到可播放的音轨，请检查音频格式")
        elif kind == "control.audio_track":
            track = payload.get("id")
            if set(payload) != {"entry", "id"} or type(track) is not int or track not in tracks:
                raise BridgeError("BAD_REQUEST", "无效的音轨")
        if track is not None:
            await _current(bridge, entry, path)
            await mpv.command("set_property", "file-local-options/aid", track)
        selected = await mpv.get("aid")
        if type(selected) is not int:
            selected = None
        await _current(bridge, entry, path)
        if track is not None and selected != track:
            raise BridgeError("AUDIO_FAILED", "播放器未确认音轨切换")
        if (kind == "control.audio_track" and getattr(bridge, "engine", "mpv") == "mpv"
                and not tracks[track].get("external") and not tracks[track].get("external-filename")):
            await track_preferences.remember(bridge, "audio", tracks[track])
        ids = list(tracks)[:128]
        if selected in tracks and selected not in ids:
            ids[-1] = selected  # keep the current selection even in a very long list
        rows = [{"id": i, "selected": i == selected, "language": _metadata(tracks[i].get("lang")),
                 "codec": _metadata(tracks[i].get("codec"))} for i in ids]
        if local_names:
            _local_labels(bridge, rows, tracks)
        return {"entry": entry, "tracks": rows}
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


async def control(bridge, kind, payload, *, local_names=False):
    # Bound the complete operation, including optional property reads whose
    # default IPC timeout would otherwise stall the shared serial queue.
    try:
        labels = local_names and bridge.engine == "mpv"
        return await asyncio.wait_for(_control(bridge, kind, payload, labels), 2.)
    except asyncio.TimeoutError:
        audio = kind in ("control.audio_tracks", "control.audio_track", "control.audio_file")
        raise BridgeError("AUDIO_FAILED" if audio else "SUBTITLE_FAILED", "读取或切换轨道超时，请重试") from None


async def _select(bridge, kind, payload, tracks, secondary):
    keys = set(payload) - {"entry", "encoding"}
    if kind == "control.subtitle_file":
        path = payload.get("path")
        if keys != {"path"} or not isinstance(path, str) or not os.path.isabs(path) or "\0" in path:
            raise BridgeError("INVALID_SUBTITLE", "请选择本机字幕文件")
    else:
        target = payload.get("id")
        if keys != {"id"} or type(target) is not int or target not in tracks:
            raise BridgeError("BAD_REQUEST", "无效的字幕轨")
        _primary_only(target, secondary)
        path = _sidecar(bridge, tracks[target])
        if not path:
            if "encoding" in payload:
                raise BridgeError("BAD_REQUEST", "仅支持调整本机外挂字幕的编码")
            await bridge.mpv.command("set_property", "file-local-options/sid", target)
            return target
    saved = None
    if "yiqikan-desktop-" in str(bridge.mpv.path):
        _, row = await track_preferences.read(bridge)
        saved = row.get("subtitle")
        if saved and saved["tag"] != track_preferences.tag({}, path):
            saved = None
    requested = subtitle_encoding.hint(payload.get("encoding", saved["encoding"] if saved else "auto"))
    target = await _load_caption(bridge, tracks, path, requested, secondary)
    if saved:
        await bridge.mpv.command("set_property", "file-local-options/sub-delay", saved["delay"])
    return target


async def _secondary(bridge, target, tracks, entry, source, *, check_timeout=.5):
    # Hidden danmaku still owns its track. Even an explicit "off" request
    # must not clear it, or change its visibility / ASS rendering settings.
    if bridge._overlays:
        raise BridgeError("SUBTITLE_BUSY", "弹幕正在使用字幕轨，请先停用弹幕再设置第二字幕")
    if target is not None and (type(target) is not int or target not in tracks):
        raise BridgeError("BAD_REQUEST", "无效的第二字幕轨")
    mpv = bridge.mpv
    if target is not None and target == await mpv.command("get_property", "sid"):
        raise BridgeError("SUBTITLE_BUSY", "该轨道已用作主字幕，请为第二字幕选择其他轨道")
    await _current(bridge, entry, source, timeout=check_timeout)
    await mpv.command("set_property", "file-local-options/secondary-sid", target or False)
    selected = await mpv.command("get_property", "secondary-sid")
    if target is None:
        if selected is not False and selected != "no":
            raise BridgeError("SUBTITLE_FAILED", "播放器未确认关闭第二字幕")
    elif type(selected) is not int or selected != target:
        raise BridgeError("SUBTITLE_FAILED", "播放器未确认第二字幕切换")
    elif await mpv.get("secondary-sub-visibility") is False:
        await _current(bridge, entry, source, timeout=check_timeout)
        await mpv.command("set_property", "file-local-options/secondary-sub-visibility", True)
    return target


def _display(bridge, track, selected, secondary):
    i = track["id"]
    caption = _caption(bridge, track)
    return {"id": i, "selected": i == selected, "secondary": i == secondary,
            "language": _metadata(track.get("lang")), "codec": _metadata(track.get("codec")),
            "external": bool(track.get("external")), "can_recode": i != secondary and bool(_sidecar(bridge, track)),
            "encoding": caption.encoding if caption else "", "converted": bool(caption and caption.converted)}


async def _companion(bridge, kind, payload, entry, path):
    """Only built-in tracks. No file, encoding, secondary slot, or metadata forwarding."""
    keys = set(payload) - {"entry"}
    if kind == "control.subtitles":
        if payload:
            raise BridgeError("BAD_REQUEST", "读取字幕无需参数")
    elif kind != "control.subtitle":
        raise BridgeError("PLAYER_UNSUPPORTED", "当前播放器仅支持选择内置字幕")
    elif keys in ({"delay"}, {"step"}, {"reset"}):
        if not bridge.capabilities.get("sub_delay"):
            raise BridgeError("PLAYER_UNSUPPORTED", "此播放器无法确认字幕时间，请在播放器中调整")
    elif not ((keys == {"id"} and type(payload["id"]) is int)
              or (keys == {"visible"} and type(payload["visible"]) is bool)):
        raise BridgeError("BAD_REQUEST", "无效的字幕轨或时间调整")

    async def native(target=None, delay=None, hiding=None):
        await _current(bridge, entry, path)
        raw, selected, visible, value = await bridge.mpv.command(
            "companion_subtitles", entry, target, delay, hiding)
        await _current(bridge, entry, path)
        return _by_type(raw, "sub"), selected, visible, as_number(value)

    tracks, selected, visible, delay = await native()
    if keys:
        if keys == {"id"}:
            if payload["id"] not in tracks:
                raise BridgeError("BAD_REQUEST", "无效的字幕轨")
            tracks, selected, visible, delay = await native(target=payload["id"])
        elif selected not in tracks:
            raise BridgeError("NO_SUBTITLE", "请先选择内置字幕")
        elif keys == {"visible"}:
            if visible != payload["visible"]:
                tracks, selected, visible, delay = await native(
                    target=selected if payload["visible"] else 0, hiding=selected)
        else:
            if not visible or delay is None:
                raise BridgeError("NO_SUBTITLE", "请先显示字幕并确认播放器支持时间调整")
            tracks, selected, visible, delay = await native(delay=_delay(keys, payload, delay))
    return {"entry": entry, "visible": visible, "delay": round(delay or 0, 3),
            "can_delay": visible and delay is not None and bool(bridge.capabilities.get("sub_delay")),
            "secondary_id": None, "secondary_blocked": False, "encoding": "", "converted": False,
            "tracks": [_display(bridge, t, selected, None) for t in tracks.values()]}


async def _control(bridge, kind, payload, local_names):
    mpv, entry, source = bridge.mpv, bridge.entry, bridge.m.get("path")
    if type(entry) is not int or not source or bridge.loading or bridge._short_open:
        raise BridgeError("PLAYER_UNAVAILABLE", "请先打开影片，再选择轨道")
    requires_entry = kind not in ("control.subtitles", "control.audio_tracks") and not (
        kind == "control.audio_file" and "entry" not in payload)
    if requires_entry and (type(payload.get("entry")) is not int or payload["entry"] != entry):
        raise BridgeError("STALE_MEDIA", "已切换影片，请重新选择轨道")
    if kind in ("control.audio_tracks", "control.audio_track", "control.audio_file"):
        return await _audio(bridge, kind, payload, entry, source, local_names)
    if getattr(bridge, "engine", "mpv") != "mpv":
        try:
            return await _companion(bridge, kind, payload, entry, source)
        except MpvError:
            raise BridgeError("SUBTITLE_FAILED", "播放器未确认字幕轨或调整结果，请在播放器中查看") from None
    try:
        primary_overlay = any(not layer.secondary for layer in bridge._overlays.values())
        secondary = await mpv.get("secondary-sid")
        tracks = _local_tracks(bridge, await _tracks(mpv))
        requested = None
        if kind == "control.secondary_subtitle":
            if set(payload) != {"entry", "id"}:
                raise BridgeError("BAD_REQUEST", "无效的第二字幕轨")
            secondary = await _secondary(bridge, payload["id"], tracks, entry, source)
        elif kind != "control.subtitles":
            await _current(bridge, entry, source)
            if primary_overlay:
                raise BridgeError("SUBTITLE_BUSY", "主字幕轨正用于弹幕，请先停用弹幕再调整字幕")
        if kind == "control.subtitle_file" or (kind == "control.subtitle" and "id" in payload):
            requested = await _select(bridge, kind, payload, tracks, secondary)
            tracks = _local_tracks(bridge, await _tracks(mpv))
            await _current(bridge, entry, source)
            await mpv.command("set_property", "file-local-options/sub-visibility", True)
        elif kind == "control.subtitle":
            keys = set(payload) - {"entry"}
            if keys == {"visible"} and type(payload["visible"]) is bool:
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
        if requested is not None and (requested != selected or selected not in tracks):
            raise BridgeError("SUBTITLE_FAILED", "播放器未确认字幕切换")
        can_delay = not primary_overlay and selected in tracks and selected != secondary and delay is not None
        caption = _caption(bridge, tracks[selected]) if selected in tracks else None
        if kind in ("control.subtitle", "control.subtitle_file") and can_delay:
            await track_preferences.remember(bridge, "subtitle", tracks[selected],
                                             original=caption.original if caption else None,
                                             encoding=caption.requested if caption else "auto",
                                             delay=round(delay, 3), visible=visible)
        if type(secondary) is not int or secondary not in tracks:
            secondary = None
        if kind == "control.secondary_subtitle":
            track = tracks.get(secondary)
            other = _caption(bridge, track) if track else None
            await track_preferences.remember(bridge, "secondary", track,
                                             original=other.original if other else None,
                                             encoding=other.requested if other else "auto")
        ids = list(tracks)[:128]
        for active in (selected, secondary):
            if active in tracks and active not in ids:
                # Keep both choices available, even if the other is at the cutoff.
                index = -2 if ids[-1] in (selected, secondary) else -1
                ids[index] = active
        rows = [_display(bridge, tracks[i], selected, secondary) for i in ids]
        if local_names:
            _local_labels(bridge, rows, tracks)
        return {"entry": entry, "visible": visible, "can_delay": can_delay, "delay": round(delay or 0, 3),
                "secondary_id": secondary, "secondary_blocked": bool(bridge._overlays),
                "encoding": caption.encoding if caption else "", "converted": bool(caption and caption.converted),
                "tracks": rows}
    except MpvError:
        raise BridgeError("SUBTITLE_FAILED", "播放器无法应用字幕，请检查字幕格式或重试")
