# -*- coding: utf-8 -*-
"""Watch history: where the user stopped in what, on this computer only.

It lives next to the personal list (history.json) and never goes to a room.
What leaves the bridge has no path and no address in it: the desktop page gets
a title (hidden the same way the list hides file names), the site of an online
video and the times. See docs/TEST10_HOST_API.md.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import hashlib
import logging
import os
import re
import secrets
import time
import unicodedata

from .common import BridgeError, as_number, as_pos, clean_text, room_title
from .local_video import local_path_key
from .media import host_of, is_url, normalize_url
from .queue_store import file_lock, local_filename, personal_json, preserve_damaged, public_label, read_personal, write_json

log = logging.getLogger("yiqikan.history")

LIMIT = 50
MIN_LENGTH = 60.0        # shorter clips are not worth remembering
MIN_WATCHED = 10.0       # opened and closed again at once: not remembered either
PAGE = 20


def finished(pos, dur):
    """Seen 95 %, or less than min(60 s, 10 %) left: a 90 s clip stopped at 35 s
    can still be resumed."""
    return pos >= dur * 0.95 or dur - pos <= min(60.0, dur * 0.1)


def item_for(path):
    """What mpv is playing, as a list item (only what is needed to open it again)."""
    if is_url(path):
        return {"kind": "url", "uri": normalize_url(path)}
    full = os.path.abspath(path)
    return {"kind": "file", "name": os.path.basename(full), "local_path": full}


def key_of(item):
    if item.get("kind") == "url":
        return "u:" + normalize_url(item["uri"])
    return "f:" + local_path_key(os.path.abspath(item["local_path"]))


def id_of(key):
    return "h_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _valid(e):
    if not isinstance(e, dict) or as_pos(e.get("pos")) is None or not as_pos(e.get("dur")):
        return False
    at = as_number(e.get("updated"))
    if at is None or not 0 <= at < 2**53 or not isinstance(e.get("done", False), bool):
        return False
    if not isinstance(e.get("key"), str) or not isinstance(e.get("id"), str):
        return False
    for field in ("name", "title", "local_path", "uri", "id", "key"):
        value = e.get(field, "")
        if not isinstance(value, str) or "\0" in value:
            return False
        try:
            value.encode("utf-8")
        except UnicodeError:
            return False
    if e["id"] != id_of(e["key"]):
        return False
    if e.get("kind") == "url":
        return is_url(e.get("uri")) and bool(host_of(e["uri"]))
    return (e.get("kind") == "file" and bool(e.get("local_path")) and
            not any(c in e.get("name", "") for c in ("/", "\\")))


def _order(items):
    return [(e["id"], bool(e.get("done"))) for e in items]


class History:
    SAVE_EVERY = 15.0     # seconds of playing between two saves (tests make it shorter)

    def __init__(self, data_dir, privacy="raw", enabled=True, *, lock_timeout=3.0):
        self.dir = data_dir
        self.lock_timeout = lock_timeout
        self.path = os.path.join(data_dir, "history.json")
        self.lock = os.path.join(data_dir, "history.lock")
        self.privacy = privacy
        self.enabled = enabled
        self._last_page = None
        self.session = None    # the file playing now: {"key", "item", "title", "saved", "at", "dropped"}

    # ------------------------------------------------------------- storage
    def _read(self):
        return self._parse(read_personal(self.path, 16 * 1024 * 1024))

    @staticmethod
    def _parse(raw):
        if raw is None:
            return [], None
        data = personal_json(raw)
        if data is None:
            return [], raw
        items = data["items"]
        valid = [e for e in items if _valid(e)]
        return valid, raw if len(valid) != len(items) else None

    def load(self):
        try:
            return self._read()[0]
        except BridgeError as e:
            log.warning("history unavailable: %s", e.code)
            return []

    def _edit(self, change, clearing=False):
        """Read, change, write under the lock. True if the list as the page shows
        it (which entries, in which order, which are done) is different now."""
        with file_lock(self.lock, self.lock_timeout):
            items, rejected = self._read()
            before = _order(items)
            if change(items) is False:
                return False
            items.sort(key=lambda e: e["updated"], reverse=True)
            del items[LIMIT:]
            if rejected is not None and not clearing:
                preserve_damaged(self.path, rejected)
            write_json(self.path, {"v": 1, "items": items})
            self._last_page = None
        return _order(items) != before

    # ---------------------------------------------------------- for the page
    def public(self, e, *, local_names=False):
        out = {"id": e["id"], "kind": e["kind"], "pos": round(float(e["pos"]), 1),
               "dur": round(float(e["dur"]), 1), "updated": int(e["updated"]), "done": bool(e.get("done"))}
        if e["kind"] == "url":
            host = host_of(e["uri"])
            host = host[4:] if host.startswith("www.") else host
            if len(host.encode("utf-8")) > 253 or "\\" in host or '"' in host or any(ord(c) < 32 for c in host):
                host = "在线视频"
            out["host"] = host
            out["title"] = room_title(e.get("title"), e["uri"]) or host[:200]
        elif local_names and (name := local_filename(e.get("local_path"))):
            out["title"] = name
        else:
            label = public_label({"kind": "file", "name": e.get("name") or "", "title": e.get("title")},
                                 self.privacy)
            out["title"] = clean_text(label, 200)
        return out

    def page(self, limit=PAGE, *, local_names=False):
        if not self.enabled:
            self._last_page = None
            return {"enabled": False, "items": []}
        try:
            limit = max(1, min(LIMIT, int(limit)))
        except (TypeError, ValueError, OverflowError):
            limit = PAGE
        try:
            raw = read_personal(self.path, 16 * 1024 * 1024)
        except BridgeError as exc:
            return {"enabled": True, "items": [], "warning": exc.message}
        # Recheck actual bytes even for a restore with identical timestamps.
        # Only the display rows are cached. Never reuse desktop names when
        # servicing a request from another audience or with a new privacy mode.
        key = (self.privacy, local_names, hashlib.sha256(raw).digest()) if raw else None
        cached = self._last_page
        if cached and key == cached[0]:
            return {"enabled": True, "items": [row.copy() for row in cached[1][:limit]]}
        items, rejected = self._parse(raw)
        rows = [self.public(e, local_names=local_names) for e in items[:LIMIT]]
        self._last_page = (key, rows) if key and rejected is None else None
        out = {"enabled": True, "items": [row.copy() for row in rows[:limit]]}
        if rejected is not None:
            out["warning"] = "已跳过损坏的观看记录。下次保存前会在数据目录备份原文件。"
        return out

    def get(self, hid):
        e = next((x for x in self.load() if x["id"] == hid), None) if isinstance(hid, str) else None
        if e is None:
            raise BridgeError("BAD_REQUEST", "观看历史里没有这一项")
        return e

    def to_item(self, e):
        """The entry as something play() can open, from where the user stopped."""
        item = {"kind": e["kind"]}
        if e["kind"] == "url":
            item["uri"] = e["uri"]
            if e.get("title"):
                item["title"] = e["title"]
        else:
            item["name"] = e.get("name") or os.path.basename(e["local_path"])
            item["local_path"] = e["local_path"]
        item["start_pos"] = 0.0 if e.get("done") else max(0.0, round(float(e["pos"]) - 2.0, 3))
        return item

    def remove(self, hid):
        e = self.get(hid)

        def change(items):
            items[:] = [x for x in items if x["id"] != hid]
        self._edit(change)
        if self.session and (self.session["key"] == e["key"] or
                             e["kind"] == "file" and self.session["key"] == key_of(e)):
            self.session["dropped"] = True       # the next save must not bring it back
        return self.page()

    def clear(self):
        self._edit(lambda items: items.clear(), clearing=True)
        if self.session:
            self.session["dropped"] = True
        return self.page()

    # ------------------------------------------------------ what is playing
    def begin(self, item, title=None):
        """A file has been loaded. Nothing is written before it has played a bit."""
        if not item or item.get("kind") not in ("file", "url"):
            self.session = None
            return
        kept = {k: item[k] for k in ("kind", "uri", "name", "local_path") if item.get(k)}
        try:
            key = key_of(kept)
        except (KeyError, TypeError, ValueError):
            self.session = None
            return
        self.session = {"key": key, "item": kept, "title": None, "saved": False, "at": 0.0, "dropped": False,
                        "pos": None, "dur": None}
        self.learn_title(title)
        self.learn_title(item.get("title"))

    def learn_title(self, title):
        s = self.session
        if s is None or s["title"] or s["item"]["kind"] != "url":
            return
        title = room_title(title, s["item"]["uri"])
        if title and title not in s["item"]["uri"]:
            s["title"] = title

    def track(self, pos, dur):
        """Latest position, kept in memory: when the file ends mpv may already have forgotten it."""
        s = self.session
        if s is None:
            return
        pos, dur = as_pos(pos), as_pos(dur)
        if pos is not None:
            s["pos"] = pos
        if dur:
            s["dur"] = dur

    def due(self):
        s = self.session
        return (self.enabled and s is not None and not s["dropped"]
                and time.monotonic() - s["at"] >= (2 if s.get("busy") else self.SAVE_EVERY))

    def retry_due(self):
        return self.due() and self.session.get("busy", False)

    def note(self, ended=False):
        """Remember where the playing file is. True if the page should be told."""
        s = self.session
        if not self.enabled or s is None or s["dropped"]:
            return False
        pos, dur = s["pos"], s["dur"]
        if dur is None or dur < MIN_LENGTH or pos is None:
            return False
        pos = max(0.0, min(pos, dur))
        if not s["saved"] and pos < MIN_WATCHED and not ended:
            return False
        done = ended or finished(pos, dur)
        progress = round(pos, 1), round(dur, 1), done, s["title"]
        if s.get("last") == progress:
            s.pop("busy", None)
            s.pop("failures", None)
            s["at"] = time.monotonic()
            return False

        def change(items):
            e = next((x for x in items if x["key"] == s["key"]), None)
            # A pre-upgrade short key may coexist with a newer long key. Merge
            # only on playback of that file, never probe media while browsing.
            if os.name == "nt" and s["item"]["kind"] == "file":
                aliases = [x for x in items if x is not e and x["kind"] == "file"
                           and "~" in x["local_path"] and key_of(x) == s["key"]]
                if aliases:
                    items[:] = [x for x in items if x not in aliases]
                    if e is None:
                        e = dict(s["item"], key=s["key"], id=id_of(s["key"]))
                        items.insert(0, e)
            if e is None:
                if s["saved"]:
                    # Another player cleared this session while we were open.
                    s["dropped"] = True
                    return False
                e = dict(s["item"], key=s["key"], id=id_of(s["key"]))
                items.insert(0, e)
            e.update(pos=round(pos, 1), dur=round(dur, 1), updated=time.time(), done=done)
            if s["title"]:
                e["title"] = s["title"]

        try:
            changed = self._edit(change)
        except (BridgeError, OSError) as err:
            s["failures"] = s.get("failures", 0) + 1
            if s["failures"] == 1:
                log.warning("history not saved: %s", getattr(err, "code", type(err).__name__))
            # Keep the newest position only for this session. Never schedule
            # a late write that might undo a deletion or overwrite another play.
            s["busy"] = getattr(err, "code", None) == "STORAGE_BUSY"
            s["at"] = time.monotonic()
            return False
        s.pop("busy", None)
        s.pop("failures", None)
        s["saved"] = True
        s["last"] = progress
        s["at"] = time.monotonic()
        return changed

    def end(self, ended=False):
        changed = self.note(ended)
        self.session = None
        return changed


# Explicit bookmarks are independent of automatic history, even when the latter
# is disabled. Keep only a media digest, never the filename or playback URL.
BOOKMARKS_PER_MEDIA = 80
BOOKMARK_LIMIT = 2000
BOOKMARK_BYTES = 2 * 1024 * 1024
_MEDIA_HASH = re.compile("[0-9a-f]{64}")
_BOOKMARK_ID = re.compile("b_[0-9a-f]{24}")


def media_id(key):
    """Only the digest of the bridge's canonical identity belongs on disk."""
    if not isinstance(key, str) or not key or re.search(r"[\ud800-\udfff]", key):
        raise BridgeError("BAD_REQUEST", "无法识别当前影片")
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _check_media(media):
    if not isinstance(media, str) or not _MEDIA_HASH.fullmatch(media):
        raise BridgeError("BAD_REQUEST", "无法识别当前影片")


def _valid_note(value):
    return (isinstance(value, str) and len(value) <= 80
            and all(unicodedata.category(c) not in ("Cc", "Cs", "Zl", "Zp", "Cf")
                    or c == "\u200d" for c in value)
            and len(value.encode("utf-8")) <= 240)


def _valid_bookmark(item):
    return (isinstance(item, dict) and item.keys() - {"highlight", "end_ms"} == {"id", "media", "ms", "note"}
            and type(item.get("highlight", False)) is bool
            and isinstance(item["id"], str) and _BOOKMARK_ID.fullmatch(item["id"])
            and isinstance(item["media"], str) and _MEDIA_HASH.fullmatch(item["media"])
            and type(item["ms"]) is int and 0 <= item["ms"] <= 10_000_000_000
            and ("end_ms" not in item or
                 (type(item["end_ms"]) is int and item["ms"] + 100 <= item["end_ms"] <= 10_000_000_000))
            and _valid_note(item["note"]))


def _public_bookmark(item):
    return {"id": item["id"], "pos": item["ms"] / 1000, "note": item["note"],
            "highlight": item.get("highlight", False),
            **({"end_pos": item["end_ms"] / 1000} if "end_ms" in item else {})}


def _for_media(items, media):
    return sorted((i for i in items if i["media"] == media), key=lambda i: i["ms"])


def _find_mark(items, media, bid):
    if not isinstance(bid, str) or not _BOOKMARK_ID.fullmatch(bid):
        raise BridgeError("BAD_REQUEST", "无效的书签编号")
    for item in items:
        if item["media"] == media and item["id"] == bid:
            return item
    raise BridgeError("BOOKMARK_NOT_FOUND", "当前影片没有这条书签，请刷新后重试")


def _ticket_title(value):
    # Never truncate suspicious metadata to a seemingly safe prefix. Restrict
    # the whole normalized label, including Markdown punctuation and URL tokens.
    fallback = "本机影片"
    if not isinstance(value, str) or not 1 <= len(value) <= 120:
        return fallback
    value = unicodedata.normalize("NFKC", value).strip(" ")
    value = re.sub(r"\.(?:mkv|mp4|webm|avi|mov|flv|m4v|ts|wmv)\Z", "", value, flags=re.I)
    if (not value or len(value) > 120 or "yqk4-" in value.lower()
            or re.search(r"[A-Za-z0-9_-]{32,}", value)
            or not all(c.isalnum() or c in " ·—–-、,《》「」()!?'’" for c in value)):
        return fallback
    return value


def _ticket_stamp(ms):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:03d}"


_SENSITIVE_NOTE = re.compile(
    r"\\|(?<!<)/|[\u2044\u2215]|%[0-9a-f]{2}"              # local paths and encoded URLs
    r"|\w[.。][a-z]|[a-z][.。]\w|\d+[.。]\d+[.。]\d+"     # domains and network addresses
    r"|yqk\d+[-:]|[a-z0-9_-]{32,}|[a-z_-]+[=:]\S"       # invitations and URL schemes
    r"|(?:token|auth(?:orization)?|pass(?:word)?|pwd|secret|cookie|key|code)\s*[:=]"
    r"|bearer\s+\S|邀请码|连接码|密码", re.I)


def _ticket_note(note):
    """Keep deliberate annotations as inline text, never export a suspect fragment."""
    from html import escape

    normalized = unicodedata.normalize("NFKC", note).replace("\u200d", "")
    # Check before escaping. A path, URL, endpoint or invitation can include
    # spaces, so suppress the complete note rather than a token-sized match.
    if _SENSITIVE_NOTE.search(normalized):
        return "（已隐藏可能的私密信息）"
    return escape(re.sub(r"([\\*_\[\]()!#~|$@^]|\x60)", r"\\\1", note))


class Bookmarks:
    def __init__(self, data_dir, *, lock_timeout=3.0):
        self.path = os.path.join(data_dir, "bookmarks.json")
        self.lock = os.path.join(data_dir, "bookmarks.lock")
        self.lock_timeout = lock_timeout
        self._last_page = None

    def _read(self):
        return self._parse(read_personal(self.path, BOOKMARK_BYTES))

    @staticmethod
    def _parse(raw):
        if raw is None:
            return [], None
        data = personal_json(raw)
        if data is None:
            return [], raw
        valid, seen, counts = [], set(), Counter()
        for item in data["items"]:
            if not _valid_bookmark(item) or item["id"] in seen:
                continue
            counts[item["media"]] += 1
            if len(valid) >= BOOKMARK_LIMIT or counts[item["media"]] > BOOKMARKS_PER_MEDIA:
                raise BridgeError("STORAGE_ERROR", "书签数量超限，已保留原文件")
            seen.add(item["id"])
            valid.append(item)
        return valid, raw if len(valid) != len(data["items"]) else None

    @contextmanager
    def _edit(self):
        try:
            with file_lock(self.lock, self.lock_timeout):
                items, rejected = self._read()
                yield items
                if rejected is not None:
                    preserve_damaged(self.path, rejected)
                write_json(self.path, {"v": 1, "items": items})
                self._last_page = None
        except OSError:
            raise BridgeError("STORAGE_ERROR", "无法保存书签，请检查本机存储空间和写入权限") from None

    @staticmethod
    def _page(items, media):
        return {"items": [_public_bookmark(i) for i in _for_media(items, media)], "limit": BOOKMARKS_PER_MEDIA}

    def page(self, media):
        _check_media(media)
        # Both windows request the same list. Recheck the actual bytes every
        # time, including after a restore with identical size and timestamps.
        # Keep at most one movie's public rows; edits and exports revalidate.
        raw = read_personal(self.path, BOOKMARK_BYTES)
        key = (media, hashlib.sha256(raw).digest()) if raw else None
        cached = self._last_page
        if cached and key == cached[0]:
            return {"items": [i.copy() for i in cached[1]], "limit": BOOKMARKS_PER_MEDIA}
        items, rejected = self._parse(raw)
        page = self._page(items, media)
        self._last_page = None
        if rejected is not None:
            page["warning"] = "已跳过损坏的书签，下次保存前会备份原文件。"
        elif key:
            self._last_page = (key, [i.copy() for i in page["items"]])
        return page

    def replay_rows(self, media, duration, max_seconds):
        """Keep one point per millisecond, preferring a highlight, then a note.

        Do not include bookmark IDs or metadata from the rest of the store.
        The replay writer screens the chosen note after explicit opt-in.
        """
        page = self.page(media)
        points, counts = {}, {}
        if page.get("warning"):
            if not page["items"]:
                raise BridgeError("STORAGE_ERROR", "没有可用书签，请先检查本机书签文件")
            counts["damaged"] = True
        for mark in page["items"]:
            pos = mark["pos"]
            if pos >= duration or pos > max_seconds:
                counts["skipped"] = counts.get("skipped", 0) + 1
                continue
            ms = round(pos * 1000)
            rank = mark["highlight"], bool(mark["note"])
            if ms in points:
                counts["merged"] = counts.get("merged", 0) + 1
                if rank <= points[ms][0]:
                    continue
            points[ms] = rank, dict(pos=pos, highlight=mark["highlight"], note=mark["note"])
        return [row for _, row in points.values()], counts

    def get(self, media, bid):
        _check_media(media)
        return _public_bookmark(_find_mark(self._read()[0], media, bid))

    def add(self, media, pos, note="", highlight=False, end_pos=None):
        _check_media(media)
        pos = as_pos(pos)
        if pos is None:
            raise BridgeError("BAD_REQUEST", "无效的书签时间")
        if end_pos is not None:
            end_pos = as_pos(end_pos)
            if (end_pos is None or end_pos + 1e-9 < pos + .1
                    or round(end_pos * 1000) < round(pos * 1000) + 100):
                raise BridgeError("BAD_REQUEST", "片段终点至少要比起点晚 0.1 秒")
        if type(highlight) is not bool:
            raise BridgeError("BAD_REQUEST", "高能标记须为开关值")
        if not _valid_note(note):
            raise BridgeError("BAD_REQUEST", "备注请用单行文字，最多 80 个字符且不超过 240 字节")
        with self._edit() as items:
            if len(items) >= BOOKMARK_LIMIT:
                raise BridgeError("BOOKMARK_FULL", "本机书签已满，请先删除不需要的书签")
            if sum(i["media"] == media for i in items) >= BOOKMARKS_PER_MEDIA:
                raise BridgeError("BOOKMARK_FULL", "当前影片书签已满，请先删除不需要的书签")
            item = {"id": "b_" + secrets.token_hex(12), "media": media,
                    "ms": round(pos * 1000), "note": note.strip(), "highlight": highlight}
            if end_pos is not None:
                item["end_ms"] = round(end_pos * 1000)
            items.append(item)
        return _public_bookmark(item)

    def remove(self, media, bid):
        _check_media(media)
        with self._edit() as items:
            items.remove(_find_mark(items, media, bid))
        return self._page(items, media)

    def ticket(self, media, title, *, include_notes=False):
        """Only an explicit opt-in can include screened notes in the ticket."""
        _check_media(media)
        if type(include_notes) is not bool:
            raise BridgeError("BAD_REQUEST", "导出备注须为开关值")
        items, rejected = self._read()
        if rejected is not None:
            raise BridgeError("STORAGE_ERROR", "有书签损坏，请先检查本机书签再导出票根")
        marks = _for_media(items, media)
        lines = ["# 一起看 · 观影票根", "", f"**影片** {_ticket_title(title)}", "", f"## 书签（{len(marks)}）", ""]
        for n, item in enumerate(marks, 1):
            label = "高能" if item.get("highlight") else "书签"
            note = " · " + _ticket_note(item["note"]) if include_notes and item["note"] else ""
            stamp = _ticket_stamp(item["ms"])
            if "end_ms" in item:
                stamp += "–" + _ticket_stamp(item["end_ms"])
                if not item.get("highlight"):
                    label = "片段"
            lines.append(f"- {stamp} · {label} {n:02d}{note}")
        if not marks:
            lines.append("暂未添加书签。")
        return "\n".join(lines) + "\n"
