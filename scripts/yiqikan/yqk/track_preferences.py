"""Local language defaults and bounded, opaque per-movie track choices."""
from __future__ import annotations

import asyncio
import logging
import os
import re

from . import preferences
from .common import BridgeError, as_number
from .history import item_for, key_of, media_id
from .media import is_url
from .subtitle_encoding import HINTS

LIMIT = 100
FILENAME = "track-preferences.json"
_LANG = re.compile(r"[a-z]{2,3}(?:-[a-z]{2,4})?")
_ALIASES = {"zho": "zh", "chi": "zh", "cmn": "zh", "chs": "zh-hans", "cht": "zh-hant",
            "jpn": "ja", "eng": "en", "kor": "ko", "fra": "fr", "fre": "fr",
            "ger": "de", "deu": "de", "spa": "es", "ita": "it", "rus": "ru", "por": "pt",
            "hin": "hi", "ara": "ar", "tha": "th", "vie": "vi", "ind": "id"}
log = logging.getLogger("yiqikan.tracks")


def _language(value):
    if isinstance(value, str):
        code = value.lower().replace("_", "-")
        if _LANG.fullmatch(code):
            return code
    return ""


def _canonical(code):
    lang, sep, region = code.partition("-")
    return _ALIASES.get(lang, lang) + sep + region


def _digest(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def _choice(row, kind):
    if not isinstance(row, dict) or type(row.get("id")) is not int or not 0 < row["id"] < 2**31:
        return False
    if not _digest(row.get("tag")):
        return False
    if kind == "audio":
        return set(row) == {"id", "tag"}
    if not isinstance(row.get("encoding"), str) or row["encoding"] not in HINTS:
        return False
    if kind == "secondary":
        return set(row) == {"id", "tag", "encoding"}
    delay = as_number(row.get("delay"))
    return (set(row) == {"id", "tag", "delay", "visible", "encoding"} and delay is not None
            and abs(delay) <= 30 and type(row["visible"]) is bool)


def _valid_row(row):
    if not isinstance(row, dict) or not _digest(row.get("key")) or len(row) < 2:
        return False
    delay = as_number(row.get("audio_delay", 0))
    return (delay is not None and abs(delay) <= 10
            and set(row) <= {"key", "audio", "subtitle", "secondary", "audio_delay"}
            and all(k not in row or _choice(row[k], k) for k in ("audio", "subtitle", "secondary")))


def valid_settings(obj):
    """Shared with profile import. Reject unexpected fields, paths and duplicate identities."""
    if (not isinstance(obj, dict) or set(obj) - {"v", "audio", "subtitle", "items"}
            or type(obj.get("v")) is not int or obj["v"] != 1):
        return False
    items = obj.get("items", [])
    return (all(obj[k] == _language(obj[k]) for k in ("audio", "subtitle") if k in obj)
            and isinstance(items, list) and len(items) <= LIMIT and all(_valid_row(row) for row in items)
            and len({row["key"] for row in items}) == len(items))


def _defaults(obj):
    return {k: _language(obj.get(k)) for k in ("audio", "subtitle")}


def _validate(obj):
    if obj and not valid_settings(obj):
        raise BridgeError("STORAGE_ERROR", "本机轨道设置格式不兼容，已保留原文件")
    return {"v": 1}


async def command(bridge, payload):
    path = os.path.join(bridge.store.dir, FILENAME)
    loop = asyncio.get_running_loop()
    if not payload:
        return _defaults(await loop.run_in_executor(None, preferences.load, path))
    if set(payload) == {"clear"} and payload["clear"] is True:
        changes = {"items": []}
    else:
        if (set(payload) - {"audio", "subtitle"} or
                any(value != "" and not _language(value) for value in payload.values())):
            raise BridgeError("BAD_REQUEST", "请使用语言代码，留空表示跟随播放器")
        changes = {k: _language(v) for k, v in payload.items()}
    return _defaults(await loop.run_in_executor(None, preferences.update, path, changes, _validate))


def _key(bridge):
    if not bridge.history.enabled or bridge.live_window.live or bridge.is_substitute():
        return None
    try:
        source = bridge.share_source(bridge.entry)
        if source and (os.path.isabs(source) or is_url(source)):
            return media_id(key_of(item_for(source)))
    except (BridgeError, OSError, ValueError):
        pass
    return None


async def read(bridge):
    path = os.path.join(bridge.store.dir, FILENAME)
    data = await asyncio.get_running_loop().run_in_executor(None, preferences.load, path)
    if not valid_settings(data):
        return {}, {}
    key = _key(bridge)
    return _defaults(data), next((r for r in data.get("items", ()) if r["key"] == key), {})


def tag(track, original=None):
    """The generated UTF-8 filename changes each load. Identify its original instead."""
    external = original or track.get("external-filename")
    if isinstance(external, str) and external:
        return media_id("external:" + key_of(item_for(external)))
    fields = ("type", "codec", "lang", "title", "ff-index")
    return media_id("embedded:" + repr(tuple(track.get(field) for field in fields)))


def choose(tracks, saved, preferred):
    if saved:
        matches = [i for i, t in tracks.items() if tag(t) == saved["tag"]]
        if saved["id"] in matches:
            return saved["id"]
        if len(matches) == 1:
            return matches[0]
    if preferred:
        wanted = _canonical(preferred)
        languages = {i: _canonical(_language(t.get("lang"))) for i, t in tracks.items()}
        for i, lang in languages.items():
            if lang == wanted:
                return i
        for i, lang in languages.items():
            if lang.partition("-")[0] == wanted.partition("-")[0]:
                return i
    return None


async def remember(bridge, kind, track, *, original=None, **settings):
    try:
        choice = None if track is None else dict(settings, id=track["id"], tag=tag(track, original))
    except (BridgeError, ValueError, OSError):
        log.warning("could not identify local track")
        return
    await _save(bridge, kind, choice)


async def remember_delay(bridge, seconds):
    # Independent of aid. Adjusting sync must not pin the current audio track.
    if as_number(seconds) is not None:
        await _save(bridge, "audio_delay", None if seconds == 0 else seconds)


async def _save(bridge, kind, choice):
    # Applying a local change already succeeded. A read-only settings directory
    # must not turn it into an IPC error or block the next playback event.
    if (not hasattr(bridge, "store") or bridge.engine != "mpv"
            or "yiqikan-desktop-" not in str(bridge.mpv.path)):
        return
    key = _key(bridge)
    if not key or (choice is not None and not _valid_row({"key": key, kind: choice})):
        return
    try:
        def merge(data):
            _validate(data)
            items = {row["key"]: row for row in data.get("items", ())}
            row = items.pop(key, {"key": key})
            if choice is None:
                row.pop(kind, None)
            else:
                row[kind] = choice
            rows = [row] if len(row) > 1 else []
            return {"v": 1, "items": (rows + list(items.values()))[:LIMIT]}

        path = os.path.join(bridge.store.dir, FILENAME)
        await asyncio.get_running_loop().run_in_executor(None, preferences.update, path, {}, merge)
    except (BridgeError, ValueError, OSError):
        log.warning("could not save local track choice")
