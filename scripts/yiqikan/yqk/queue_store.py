# -*- coding: utf-8 -*-
"""Personal queue: one JSON file on this computer, shared by every process
that needs it (bridge instances and the browser's native host).

It belongs to the user alone. Rooms have their own list inside the sync
plugin; nothing in here is ever sent to other people unless the user shares
an item explicitly.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import secrets
import tempfile
import threading
import time
import unicodedata

from .common import (MAX_FILENAME, MAX_TITLE, MAX_URI, BridgeError, as_int, as_pos, bare_filename, clean_text,
                     item_label, validate_item, web_label, without_paths)
from .media import desktop_label, host_of, is_url, normalize_url, privacy_name
from .local_video import local_path_key

log = logging.getLogger("yiqikan.queue")

MAX_ITEMS = 1000
TRASH_LIMIT = MAX_ITEMS        # even a full queue can be cleared in one go
TRASH_AGE = 30 * 24 * 60 * 60
TRASH_REQUESTS = ("queue.trash.list", "queue.trash.restore", "queue.trash.purge", "queue.trash.clear")
PAGE_ITEMS = 50                # most items in one message ...
PAGE_BYTES = 40 * 1024         # ... and most bytes: one frame has to stay below 64 KB
MAX_QUEUE_BYTES = 224 * 1024 * 1024   # 2000 entries, including long Windows paths
CACHE_BYTES = 1024 * 1024
_ID = re.compile(r"[a-zA-Z0-9_.-]{1,128}")
_PUBLIC = frozenset(("id", "kind", "title", "size", "start_pos", "target_driver", "client_item_id",
                     "added_by", "added_at", "dur"))


def default_data_dir():
    """Run-time files (queue, instance list). YQK_RUNTIME_DIR overrides it."""
    custom = os.environ.get("YQK_RUNTIME_DIR")
    if custom:
        return custom
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "yiqikan")
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "yiqikan")


@contextlib.contextmanager
def file_lock(path, timeout=3.0):
    """Exclusive lock between processes, held for a few milliseconds."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BridgeError("STORAGE_BUSY", "其他程序正在保存本机数据，请稍后重试")
                time.sleep(min(.01, remaining))
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_json(path, data):
    """Write to a temporary file, then swap it in: readers never see half a file."""
    blob = json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False).encode("utf-8")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", delete=False,
                                         dir=os.path.dirname(os.path.abspath(path)),
                                         prefix="." + os.path.basename(path) + ".", suffix=".tmp") as f:
            tmp = f.name
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                tmp = None
                return blob
            except PermissionError:          # somebody is reading it right now (Windows)
                if attempt == 19:
                    raise
                time.sleep(0.01)
    finally:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def read_personal(path, max_bytes):
    """Missing, inaccessible and malformed personal files require different actions."""
    for attempt in range(4):
        try:
            with open(path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                if size > max_bytes:
                    raise BridgeError("STORAGE_ERROR", "本机存档超出大小限制，已保留原文件")
                data = f.read(size + 1)
                if len(data) != size:
                    raise OSError("file changed during read")
                return data
        except FileNotFoundError:
            return None
        except OSError:
            if attempt == 3:
                raise BridgeError("STORAGE_ERROR", "本机存档暂时无法读取，已保留原文件") from None
            time.sleep(0.01)


def personal_json(raw):
    """Return v1 content (also legacy unversioned v1), or None for a broken root."""
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(obj, dict):
        return None
    if "v" in obj and (type(obj["v"]) is not int or obj["v"] != 1):
        raise BridgeError("STORAGE_ERROR", "本机存档版本不兼容，已保留原文件")
    return obj if isinstance(obj.get("items"), list) else None


def preserve_damaged(path, raw):
    """Called only before a write and under the writer lock. Never move live data."""
    digest = hashlib.sha256(raw).hexdigest()[:20]
    keep = os.path.splitext(path)[0] + ".broken-" + digest + ".json"
    try:
        fd = os.open(keep, os.O_CREAT | os.O_WRONLY | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        # Another save may have created the backup but failed to replace the
        # original. Reuse it only after comparing all bytes.
        if read_personal(keep, len(raw)) != raw:
            raise BridgeError("STORAGE_ERROR", "无法确认本机备份，已保留原文件") from None
    else:
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(keep)
            raise
        log.warning("%s had unreadable data. Original backed up in the data directory.", os.path.basename(path))


def make_item(raw, allow_path=True):
    """Build a queue item from what an entry sent:
    {"input": url or path, "title", "start_pos", "driver"}."""
    if not isinstance(raw, dict):
        raise BridgeError("BAD_REQUEST", "格式不对")
    text = raw.get("input")
    text = text.strip().strip('"') if isinstance(text, str) else ""
    if not text:
        raise BridgeError("INVALID_MEDIA", "没有网址，也没有文件")
    if is_url(text):
        uri = normalize_url(text)
        if len(text) > MAX_URI or len(uri) > MAX_URI:
            raise BridgeError("INVALID_MEDIA", "网址太长了（最多 %d 个字符）" % MAX_URI)
        item = validate_item({"kind": "url", "uri": uri, "dur": raw.get("dur")})
        if item is None:
            raise BridgeError("INVALID_MEDIA", "看不懂这个网址")
        if text != uri:
            # Canonicalization can discard userinfo and private query strings.
            # Never retain the original URL just to protect a future export.
            from .public_list import allow_original
            if not allow_original(text, uri):
                item["local_no_export"] = True
    elif allow_path:
        path = os.path.abspath(text)
        if not os.path.isfile(path):
            raise BridgeError("FILE_NOT_FOUND", "找不到文件", local="找不到文件：%s" % os.path.basename(path))
        item = {"kind": "file", "name": os.path.basename(path), "local_path": path}
        try:
            item["size"] = os.path.getsize(path)
        except OSError:
            pass
    else:
        raise BridgeError("INVALID_MEDIA", "只支持 http / https 网址")
    title = clean_text(raw.get("title"), MAX_TITLE)
    if title and title != text:
        item["title"] = title
    start = as_pos(raw.get("start_pos"))
    item["start_pos"] = round(start, 3) if start else 0.0
    driver = raw.get("driver")
    item["target_driver"] = driver if driver in ("mpv", "browser") else "auto"
    client_id = clean_text(raw.get("client_item_id"), 64)
    if client_id:
        item["client_item_id"] = client_id
    item["id"] = "it_" + secrets.token_hex(5)
    item["added_by"] = "local"
    item["added_at"] = int(time.time())
    return item


def _media_key(item):
    """Source identity, independent of a row's title, labels and start time."""
    kind = item.get("kind")
    return kind, item.get("uri") if kind == "url" else local_path_key(item.get("local_path") or "")


def same_media(a, b):
    return _media_key(a) == _media_key(b)


def target_of(item):
    return item.get("uri") if item.get("kind") == "url" else item.get("local_path")


def public_item(item, privacy="raw"):
    """What may leave the bridge: never the path on this computer, and the name
    of a file only if the user does not hide it (filename_privacy)."""
    out = {k: v for k, v in item.items() if k in _PUBLIC}
    if item.get("kind") == "url":
        out["uri"] = item.get("uri", "")
    out["played"] = item.get("played") is True
    if out.get("kind") == "url" and out.get("title"):
        out["title"] = web_label(out.get("uri", ""), out["title"])
    # A title or an opaque client token can also contain a pasted file path.
    for key in ("title", "client_item_id"):
        value = out.get(key)
        if isinstance(value, str) and (without_paths(value) != value or os.path.isabs(value)):
            del out[key]
    if item.get("kind") == "file":
        name = item.get("name") or ""
        out["name"] = privacy_name(name, privacy)
        if out["name"] != name:
            out.pop("title", None)       # says what the name was supposed to hide
            if name and name.casefold() in str(out.get("client_item_id", "")).casefold():
                del out["client_item_id"]
    return out


def public_label(item, privacy="raw"):
    return item_label(public_item(item, privacy))


def local_filename(path):
    """Only a basename of a local target. Never trust a supplied title or media tag."""
    if not isinstance(path, str) or not os.path.isabs(path) or path.startswith(("//", "\\\\")):
        return ""
    name = os.path.basename(path)
    return name if bare_filename(name) else ""


def display_row(item, privacy, local_names):
    row = public_item(item, privacy)
    if "_dav_key" in item:
        # Do not expose a DAV key as a queue ID, path, thumbnail or share token.
        name = item["_dav_name"]
        row["temporary"] = True
        row["title"] = name if local_names and bare_filename(name) else "私有片库"
        return row
    if local_names and item["kind"] == "file":
        title = local_filename(item.get("local_path"))
        if title:
            row["title"] = title
    return row


def waiting_hint(page, items):
    """A paged view needs at most three IDs to know if two remain after excluding the current film."""
    if len(page["items"]) < len(items):
        sample = []
        for row in items:
            if not row.get("played"):
                sample.append(str(row["id"]))
                if len(sample) == 3:
                    break
        page["waiting_sample"] = sample
    return page


def roll_offset(items, roll):
    """Choose locally from a single snapshot. Return only the normal display row via page()."""
    if (not isinstance(roll, dict) or set(roll) != {"current", "previous"}
            or any(x is not None and (not isinstance(x, str) or not _ID.fullmatch(x)) for x in roll.values())):
        raise BridgeError("BAD_REQUEST", "请重新打开片单抽取影片")
    current, previous = roll["current"], roll["previous"]
    at, waiting, indices = -1, 0, []
    for i, item in enumerate(items):
        if str(item["id"]) == current:
            at = i
        elif not item.get("played"):
            waiting += 1
            if str(item["id"]) != previous:
                indices.append(i)
    if waiting < 2 or not indices:
        raise BridgeError("STALE_QUEUE", "待看影片不足两部")
    offset = secrets.choice(indices)
    return offset, {"count": waiting, "next": offset == at + 1}


def _fold(value):
    return unicodedata.normalize("NFKC", value).casefold()


def _label(value, group=False):
    if not isinstance(value, str) or len(value) > (32 if group else 16):
        raise BridgeError("BAD_REQUEST", "组名最多 32 字，每个标签最多 16 字")
    if group and not value:
        return ""
    folded = _fold(value)
    if (not re.sub("[\u200d\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", folded).strip()
            or any(ch in folded for ch in "/\\<>")
            or any(unicodedata.category(c) in ("Cc", "Cs", "Cf", "Zl", "Zp")
                   and c != "\u200d" for c in value)):
        raise BridgeError("BAD_REQUEST", "请用单行文字填写组名或标签，不含路径或标记")
    return value.strip()


def _tags(tags):
    if not isinstance(tags, (list, tuple)) or len(tags) > 8:
        raise BridgeError("BAD_REQUEST", "每项最多 8 个标签")
    unique = {}
    for tag in tags:
        value = _label(tag)
        unique.setdefault(_fold(value), value)
    return list(unique.values())


def _labels(item):
    # v1 readers preserve unknown scalar item fields (even in trash) but
    # reject nested lists. A newline cannot appear inside a validated tag.
    encoded = item.get("local_tags", "")
    if not isinstance(encoded, str) or len(encoded) > 8 * 17 - 1:
        raise BridgeError("BAD_REQUEST", "标签格式不正确")
    return dict(group=_label(item.get("local_group", ""), group=True),
                tags=_tags(encoded.split("\n") if encoded else []))


def _repair_labels(item):
    if isinstance(item, dict) and ("local_tags" in item or "local_group" in item):
        try:
            _labels(item)
        except BridgeError:
            # Preserve the media row itself. _edit backs up the damaged bytes.
            item.pop("local_tags", None)
            item.pop("local_group", None)
            return True
    return False


def _group_pages(items, trash):
    """Immutable, unfiltered summaries, bounded even for 1,000 distinct emoji names."""
    unique = {}
    for record in items:
        item = record["item"] if trash else record
        if item.get("local_group"):
            name = _label(item["local_group"], group=True)
            unique.setdefault(_fold(name), name)
    pages, names, size = [], [], 0
    for name in unique.values():
        cost = len(json.dumps(name, ensure_ascii=False).encode("utf-8")) + 1
        if size + cost > PAGE_BYTES // 2:
            pages.append((tuple(names), size))
            names, size = [], 0
        names.append(name)
        size += cost
    pages.append((tuple(names), size))
    return tuple(pages)


def _set_labels(item, fields):
    for name, value in fields.items():
        key = "local_" + name
        if value:
            item[key] = "\n".join(value) if name == "tags" else value
        else:
            item.pop(key, None)


def checked_ids(ids, maximum):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= maximum
            or any(not isinstance(key, str) or not _ID.fullmatch(key) for key in ids)
            or len(set(ids)) != len(ids)):
        raise BridgeError("BAD_REQUEST", "请选 1 至 %d 个不同的片单条目" % maximum)
    return ids


def _valid_item(item):
    """Validate data read from disk without looking up any files or URLs."""
    if not isinstance(item, dict) or "_dav_key" in item or "_dav_name" in item:
        return False
    ident = item.get("id")
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        return False
    for value in item.values():
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeError:
                return False
            if "\0" in value:
                return False
        elif type(value) is float and not math.isfinite(value):
            return False
        elif value is not None and type(value) not in (int, float, bool):
            return False
    if item.get("kind") == "url":
        if not is_url(item.get("uri")) or len(item["uri"]) > MAX_URI:
            return False
    elif item.get("kind") == "file":
        path, name = item.get("local_path"), item.get("name")
        if (not isinstance(path, str) or not path or not isinstance(name, str)
                or not name or "/" in name or "\\" in name):
            return False
    else:
        return False
    return (isinstance(item.get("title", ""), str) and isinstance(item.get("client_item_id", ""), str)
            and as_pos(item.get("start_pos", 0)) is not None and as_int(item.get("added_at", 0)) is not None)


def _valid_record(record):
    if not isinstance(record, dict):
        return False
    item = record.get("item")
    slot = as_int(record.get("slot"))
    if not isinstance(item, dict) or slot is None or slot < 0 or as_int(record.get("deleted_at")) is None:
        return False
    return _valid_item(item)


def _trim(data, purge=None):
    """Drop old records, closing the gaps left by permanently forgotten items."""
    if not data["trash"]:
        return False
    cutoff = int(time.time()) - TRASH_AGE
    kept, gaps, seen = [], [], set()
    counts = [0, 0]  # Session-only removals must not evict durable trash.
    for record in data["trash"]:
        item_id = record["item"]["id"]
        group = "_dav_key" in record["item"]
        if record["deleted_at"] <= cutoff or item_id == purge or item_id in seen or counts[group] >= TRASH_LIMIT:
            gaps.append(record["slot"])
        else:
            kept.append(record)
            seen.add(item_id)
            counts[group] += 1
    if gaps:
        gaps.sort()
        for record in kept:
            record["slot"] -= bisect_left(gaps, record["slot"])
    changed = len(kept) != len(data["trash"])
    data["trash"] = kept
    return changed


def _recycle(data, indices):
    """A slot counts both live and deleted items, so even after a clear the
    user can restore entries in any order. Only the queue file is touched."""
    trash = data["trash"]
    taken = {r["slot"] for r in trash}
    slots = [i for i in range(len(data["items"]) + len(trash)) if i not in taken]
    now = int(time.time())
    trash[:0] = [{"item": data["items"][i], "slot": slots[i], "deleted_at": now} for i in indices]
    _trim(data)


def _tidy_plan(data, current):
    """Single pass over the whole list, including items outside the visible page."""
    items = data["items"]
    if len(items) > MAX_ITEMS:
        raise BridgeError("QUEUE_FULL", "片单超过容量，请先手动整理后再试")
    if data.get("warning"):
        raise BridgeError("STORAGE_ERROR", data["warning"])
    sources, played = {}, []
    for i, row in enumerate(items):
        # DAV rows have distinct connection-only handles and add_private already
        # coalesces them. Never compare them by their placeholder title or path.
        if "_dav_key" not in row:
            sources.setdefault(_media_key(row), []).append(i)
        if row["id"] != current and row.get("played") is True:
            played.append(i)
    groups, duplicates = 0, []
    for group in sources.values():
        if len(group) > 1:
            groups += 1
            keep = next((i for i in group if items[i]["id"] == current), group[0])
            duplicates.extend(i for i in group if i != keep)
    return groups, {"played": played, "duplicates": sorted(duplicates)}


def _evictions(data, indices):
    # Keep the two trash quotas independent, as in _trim().
    counts = [0, 0]
    for record in data["trash"]:
        counts["_dav_key" in record["item"]] += 1
    for i in indices:
        counts["_dav_key" in data["items"][i]] += 1
    return sum(max(0, n - TRASH_LIMIT) for n in counts)


def _empty():
    return {"v": 1, "rev": 0, "current_id": None, "items": [], "trash": []}


def _copy(data):
    # Queue entries only contain scalar values. Give each reader independent
    # rows and trash slots, including readers in the library worker pool.
    return dict(data, items=[i.copy() for i in data["items"]],
                trash=[dict(r, item=r["item"].copy()) for r in data["trash"]])


@dataclass
class _PrivateRows:
    live: list
    trash: list
    current: str | None
    gaps: list
    # Owned by this connection only, replaced with every edit. Never attach
    # private display names to the on-disk queue's shared search memo.
    projection: tuple | None = None


def _split_private(data):
    """Project the mixed list onto disk without retaining any DAV metadata.

    Live positions are relative to the visible queue. Deleted positions refer
    to the combined live + trash list, to keep ordinary undo working.
    """
    live = [(i, it.copy()) for i, it in enumerate(data["items"]) if "_dav_key" in it]
    trash = [(i, dict(r, item=r["item"].copy())) for i, r in enumerate(data["trash"])
             if "_dav_key" in r["item"]]
    if not live and not trash:
        return data, None
    taken = {r["slot"] for r in data["trash"]}
    slots = [i for i in range(len(data["items"]) + len(taken)) if i not in taken]
    gaps = sorted([slots[i] for i, _ in live] + [r["slot"] for _, r in trash])
    current = data["current_id"] if any(it["id"] == data["current_id"] for _, it in live) else None
    disk = dict(data, items=[it for it in data["items"] if "_dav_key" not in it],
                current_id=None if current else data["current_id"],
                trash=[dict(r, slot=r["slot"] - bisect_left(gaps, r["slot"]))
                       for r in data["trash"] if "_dav_key" not in r["item"]])
    return disk, _PrivateRows(live, trash, current, gaps)


def _with_session(data, session):
    """Merge connection-local rows into a fresh snapshot, never into the byte cache."""
    if not session:
        return data
    live, trash, current, gaps = session.live, session.trash, session.current, session.gaps
    items = data["items"].copy()
    for index, row in live:
        items.insert(index, row.copy())
    # Another process can remove ordinary rows while the connection stays open.
    # Compact private gaps if the durable list has become shorter.
    total = len(items) + len(data["trash"]) + len(trash)
    positions = [min(slot, total - len(gaps) + i) for i, slot in enumerate(gaps)]
    set_gaps = set(positions)
    free = [i for i in range(total) if i not in set_gaps]
    records = [dict(r, slot=free[r["slot"]]) for r in data["trash"]]
    for index, row in trash:
        records.insert(index, dict(row, item=row["item"].copy(),
                                   slot=positions[bisect_left(gaps, row["slot"])]))
    return dict(data, items=items, trash=records, current_id=current or data["current_id"])


class QueueStore:
    def __init__(self, data_dir=None, privacy="raw", *, lock_timeout=3.0):
        self.dir = data_dir or default_data_dir()
        self.lock_timeout = lock_timeout
        self.privacy = privacy          # how pages for the entries show file names
        self.path = os.path.join(self.dir, "queue.json")
        self.lock = os.path.join(self.dir, "queue.lock")
        self._cache = None
        self._session = None
        self._session_lock = threading.Lock()
        self.session_epoch = 0
        self._tidy_secret = secrets.token_bytes(32)

    def forget_private(self):
        with self._session_lock:
            self.session_epoch += 1
            if self._session is None:
                return False
            self._session = None
            self._cache = None
            return True

    # ------------------------------------------------------------- reading
    def _read(self, *, share=False):
        data, rejected = self._read_disk(share=share)
        session, cache = self._session, self._cache
        if share and session and cache and data["items"] is cache[1]["items"]:
            # Identity here implies the same byte-verified disk snapshot.
            # A second instance can change it without ending our DAV session.
            view = session.projection
            if view is None or view[0] is not data["items"]:
                view = session.projection = (data["items"], _with_session(data, session), {})
            return dict(view[1], trash=[r.copy() for r in view[1]["trash"]], _private_memo=view[2]), rejected
        return _with_session(data, session), rejected

    def _read_disk(self, *, share=False):
        raw = read_personal(self.path, MAX_QUEUE_BYTES)
        if raw is None:
            self._cache = None
            return _empty(), None
        cached = self._cache
        if cached and cached[0] == raw:
            if share:
                # Only search() borrows immutable rows. _trim may edit trash
                # slots but never touches the media inside them.
                return dict(cached[1], trash=[r.copy() for r in cached[1]["trash"]]), None
            return _copy(cached[1]), None
        original = personal_json(raw)
        if not original:
            return _empty(), raw
        seen, items, trash = set(), [], []
        repaired = False
        for it in original["items"]:
            repaired |= _repair_labels(it)
            if _valid_item(it) and it["id"] not in seen:
                seen.add(it["id"])
                items.append(it)
        previous = original.get("trash", [])
        if isinstance(previous, list):
            for record in previous:
                if isinstance(record, dict):
                    repaired |= _repair_labels(record.get("item"))
                if _valid_record(record):
                    trash.append({k: record[k] for k in ("slot", "deleted_at", "item")})
        if trash:
            # Missing items or damaged v1 records may leave holes or duplicate slots.
            # Preserve the entries, but never let a bad index address a session row.
            seen_slots = set()
            free = (i for i in range(len(items) + len(trash)) if i not in seen_slots)
            for r in trash:
                slot = r["slot"]
                if type(slot) is not int or slot >= len(items) + len(trash) or slot in seen_slots:
                    repaired = True
                    slot = r["slot"] = next(free)
                seen_slots.add(slot)
        current = original.get("current_id")
        rev = as_int(original.get("rev", 0))
        rejected = (repaired or len(items) != len(original["items"]) or not isinstance(previous, list)
                    or len(trash) != len(previous) or rev is None)
        data = dict(v=1, items=items, trash=trash, rev=rev or 0,
                    current_id=current if isinstance(current, str) and current in seen else None)
        if not rejected:
            self._remember(raw, data)
        return data, raw if rejected else None

    def _remember(self, raw, data):
        self._cache = (raw, _copy(data), time.monotonic(), {}) if raw and len(raw) <= CACHE_BYTES else None

    def _snapshot(self, *, share=False):
        try:
            data, rejected = self._read(share=share)
        except BridgeError as exc:
            return dict(_empty(), warning=exc.message)
        if _trim(data) and rejected is None:
            # Re-read under the lock before committing expiry. A second process
            # may have added items since our first read.
            try:
                with self._edit(wait=False) as fresh:
                    return fresh
            except (BridgeError, OSError):
                # Never lose the readable playlist over an opportunistic
                # cleanup. _trim already removed expired rows in memory.
                data["warning"] = "回收站已隐藏过期记录，磁盘清理将在下次读写时重试。"
        if rejected is not None:
            data["warning"] = "已跳过损坏的片单记录。下次保存前会在数据目录备份原文件。"
        return data

    def load(self):
        data = self._snapshot()
        del data["trash"]
        return data

    def stamp(self):
        """Changes whenever any process wrote the file."""
        cached = self._cache
        if cached and time.monotonic() - cached[2] > 45:
            self._cache = None
            session = self._session
            if session:
                session.projection = None
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            return None

    def get(self, item_id):
        return next((it for it in self.load()["items"] if it["id"] == item_id), None)

    def page(self, offset=0, limit=PAGE_ITEMS, data=None, trash=False, *, local_names=False, roll=None):
        """Part of the list, small enough for one message."""
        data = data or self._snapshot()
        items = data["trash" if trash else "items"]
        if roll is not None:
            if trash:
                raise BridgeError("BAD_REQUEST", "只能从片单抽取影片")
            picked, info = roll_offset(items, roll)
            return dict(self.page(picked, 1, data, local_names=local_names), roll=info)
        offset = min(max(0, as_int(offset) or 0), len(items))
        limit = min(max(1, as_int(limit) or PAGE_ITEMS), PAGE_ITEMS)
        out, size = [], 0
        for it in items[offset:offset + limit]:
            if trash:
                it = dict(display_row(it["item"], self.privacy, local_names), deleted_at=it["deleted_at"])
            else:
                it = display_row(it, self.privacy, local_names)
            size += len(json.dumps(it, ensure_ascii=False).encode("utf-8"))
            if out and size > PAGE_BYTES:
                break
            out.append(it)
        result = {"rev": data["rev"], "total": len(items), "offset": offset, "limit": limit,
                  "has_more": offset + len(out) < len(items), "items": out}
        if data.get("warning"):
            result["warning"] = data["warning"]
        return result if trash else waiting_hint(result, items)

    def search(self, payload, *, local_names=False):
        """Desktop-only, read-only view. Search only strings visible to the user.

        Never infer a match from a private filename, local path, signed URL,
        client token, or credentials. Filter the whole snapshot before paging.
        """
        show_labels = payload.get("labels", False)
        group_page = payload.get("groups_page", 0)
        group = _fold(_label(payload["group"], group=True)) if "group" in payload else None
        tag = _fold(_label(payload["tag"])) if "tag" in payload else None
        query, trash = payload.get("query", ""), payload.get("trash", False)
        kind, status = payload.get("kind", "all"), payload.get("status", "all")
        order = payload.get("sort", "manual")
        if (not isinstance(query, str) or len(query) > 128 or type(trash) is not bool or type(show_labels) is not bool
                or type(group_page) is not int or not 0 <= group_page <= MAX_ITEMS
                or kind not in ("all", "url", "file")
                or status not in ("all", "played", "unplayed")
                or order not in ("manual", "newest", "oldest", "title")):
            raise BridgeError("BAD_REQUEST", "请检查搜索词或筛选条件")

        privacy = self.privacy

        def label(item):
            public = display_row(item, privacy, local_names)
            site = host_of(public["uri"]) if item["kind"] == "url" else ""
            limit = MAX_FILENAME if local_names and item["kind"] == "file" else MAX_TITLE
            title = clean_text(public.get("title"), limit)
            if not title or is_url(title):
                title = (site or "在线视频") if item["kind"] == "url" else (
                    item_label({"kind": "file", "name": public.get("name") or ""}) or "本地影片")
            if item["kind"] == "url":
                title = desktop_label(public, title)
            return title, site

        terms = _fold(query).split()
        need_label = bool(terms) or order == "title"
        data = self._snapshot(share=True)
        section = "trash" if trash else "items"
        items = data[section]
        # A search worker may race another instance's edits. Share only
        # immutable projections of matching, fully validated snapshots.
        # The memo dies with the byte cache (expiry, eviction or replacement).
        cache = self._cache
        memo = None
        if (need_label or show_labels) and cache and not data.get("warning"):
            memo = data.get("_private_memo")
            if memo is None and items == cache[1][section]:
                memo = cache[3]
        summary, size = {}, 0
        if show_labels:
            key = ("groups", section)
            pages = memo.get(key) if memo is not None else None
            if pages is None:
                pages = _group_pages(items, trash)
                if memo is not None:
                    memo[key] = pages
            names, size = pages[group_page] if group_page < len(pages) else ((), 0)
            summary["groups"] = list(names)
            if group_page + 1 < len(pages):
                summary["groups_next"] = group_page + 1

        # For the initial drawer and ordinary paging the total and original
        # indices are already known. Never allocate a row per offscreen item.
        plain = (not need_label and kind == status == "all" and order == "manual"
                 and group is None and tag is None)
        offset = min(max(0, as_int(payload.get("offset")) or 0), len(items))
        limit = min(max(1, as_int(payload.get("limit")) or PAGE_ITEMS), PAGE_ITEMS)
        records = items[offset:offset + limit] if plain else items
        rows = []
        for i, record in enumerate(records, offset if plain else 0):
            item = record["item"] if trash else record
            source = item.get("kind")
            if kind != "all" and source != kind:
                continue
            played = item.get("played") is True
            if status != "all" and (status == "played") != played:
                continue
            if source not in ("url", "file") or not isinstance(item.get("id"), str):
                continue
            if need_label:
                key = (section, privacy, local_names, i)
                view = memo.get(key) if memo is not None else None
                if view is None:
                    title, site = label(item)
                    fields = _labels(item)
                    view = title, site, fields["group"], tuple(fields["tags"]), _fold(title + " " + site)
                    if memo is not None:
                        memo[key] = view
                title, site, group_name, tags, text = view
            else:
                # Browsing without a text filter or title order only formats
                # the visible page, even when the user filters by status.
                title = site = None
                if show_labels or group is not None or tag is not None:
                    fields = _labels(item)
                    group_name, tags = fields["group"], fields["tags"]
            if group is not None and group != _fold(group_name):
                continue
            if tag is not None and tag not in map(_fold, tags):
                continue
            if terms:
                if show_labels:
                    text += " " + _fold(" ".join([group_name, *tags]))
                if not all(word in text for word in terms):
                    continue
            when = record["deleted_at"] if trash else item.get("added_at")
            rows.append({"id": item["id"], "kind": source, "title": title, "host": site,
                         "played": played, "time": as_int(when) or 0, "index": i})
            if show_labels:
                rows[-1].update(group=group_name, tags=list(tags))

        if order == "title":
            rows.sort(key=lambda r: _fold(r["title"]))
        elif order != "manual":
            rows.sort(key=lambda r: r["time"], reverse=order == "newest")
        total = len(items) if plain else len(rows)
        offset = min(offset, total)
        page = []
        for row in (rows if plain else rows[offset:offset + limit]):
            if not need_label:
                record = items[row["index"]]
                row["title"], row["host"] = label(record["item"] if trash else record)
            size += len(json.dumps(row, ensure_ascii=False).encode("utf-8")) + 2
            if size > PAGE_BYTES:
                break
            page.append(row)
        result = {"rev": data["rev"], "total": total, "count": len(items), "offset": offset,
                  "items": page, "has_more": offset + len(page) < total, **summary}
        if data.get("warning"):
            result["warning"] = data["warning"]
        return result

    # ------------------------------------------------------------- writing
    @contextlib.contextmanager
    def _edit(self, wait=True, *, strict=False):
        with file_lock(self.lock, self.lock_timeout if wait else 0):
            epoch = self.session_epoch
            data, rejected = self._read()
            if strict and rejected is not None:
                raise BridgeError("STORAGE_ERROR", "片单中有损坏记录，请先检查个人资料")
            # Edits replace fields on live rows and slots on trash records.
            # Nested values (including recycled media) are immutable here.
            # Keep the before-image without serialising the entire queue twice.
            before = dict(data, items=[it.copy() for it in data["items"]],
                          trash=[r.copy() if isinstance(r, dict) else r for r in data["trash"]])
            _trim(data)
            yield data
            if data != before:
                if rejected is not None:
                    preserve_damaged(self.path, rejected)
                data["rev"] += 1
                disk, session = _split_private(data)
                raw = write_json(self.path, disk)
                with self._session_lock:
                    if epoch == self.session_epoch:
                        self._session = session
                self._remember(raw, disk)

    def add_private(self, videos):
        """Only called after the native session validates the directory snapshot."""
        with self._batch_edit() as data:
            known = {it["_dav_key"]: it["id"] for it in data["items"] if "_dav_key" in it}
            ids, added = [], 0
            for video in videos:
                key = video["id"]
                if key not in known:
                    if len(data["items"]) >= MAX_ITEMS:
                        raise BridgeError("QUEUE_FULL", "个人片单空间不足，请少选几部")
                    uid = known[key] = "it_" + secrets.token_hex(8)
                    data["items"].append(dict(id=uid, kind="file", name="私有片库.mkv",
                                              local_path=":dav:" + uid, local_no_export=True,
                                              _dav_key=key, _dav_name=video["name"],
                                              added_by="local", added_at=int(time.time())))
                    added += 1
                ids.append(known[key])
        return dict(added=added, ids=ids, rev=data["rev"])

    def add(self, new_items, insert_next=False, to=None):
        """Returns {"ids", "deduped", "total", "rev"}.

        Sending the same entry again (same client_item_id, e.g. a retry after a
        lost answer) changes nothing. The same video may be in the list several
        times: two entries can have different start positions."""
        ids, deduped = [], []
        with self._edit() as data:
            items = data["items"]
            known = {it["client_item_id"]: it["id"] for it in items if it.get("client_item_id")}
            # Explicit repeats (including different start times) are supported.
            # Coalesce only a Windows alias and the other spelling of that path.
            aliases = None

            def local_alias(it):
                nonlocal aliases
                path = it.get("local_path")
                if os.name != "nt" or not path or "_dav_key" in it:
                    return None
                if aliases is None:
                    aliases = {(local_path_key(row["local_path"]), row.get("start_pos", 0)): row
                               for row in items if row.get("local_path") and "_dav_key" not in row}
                key = local_path_key(path), it.get("start_pos", 0)
                old = aliases.setdefault(key, it)
                if os.path.normcase(old["local_path"]) != os.path.normcase(path):
                    return old["id"]
                return None

            at = len(items)
            if to is not None:
                at = max(0, min(to, len(items)))
            elif insert_next:
                at = next((i + 1 for i, it in enumerate(items) if it["id"] == data["current_id"]), len(items))
            for new in new_items:
                cid = new.get("client_item_id")
                existing = (cid and known.get(cid)) or local_alias(new)
                if existing:
                    ids.append(existing)
                    deduped.append(existing)
                    continue
                if len(items) >= MAX_ITEMS:
                    raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个" % MAX_ITEMS)
                items.insert(at, new)
                at += 1
                ids.append(new["id"])
                if cid:
                    known[cid] = new["id"]
        return {"ids": ids, "deduped": deduped, "total": len(data["items"]), "rev": data["rev"]}

    @contextlib.contextmanager
    def _batch_edit(self, *, strict=False):
        try:
            with self._edit(strict=strict) as data:
                yield data
        except OSError:
            raise BridgeError("STORAGE_ERROR", "无法写入片单，请检查本机存储空间和权限") from None

    def labels(self, payload):
        """Desktop only. Omitted fields are untouched, including on batch edits."""
        if not isinstance(payload, dict) or payload.keys() - {"ids", "group", "tags", "rev"}:
            raise BridgeError("BAD_REQUEST", "请检查分组或标签参数")
        ids = checked_ids(payload.get("ids"), PAGE_ITEMS)
        fields = {}
        if "group" in payload:
            fields["group"] = _label(payload["group"], group=True)
        if "tags" in payload:
            fields["tags"] = _tags(payload["tags"])
        with self._batch_edit() if fields else contextlib.nullcontext(self._snapshot()) as data:
            if data.get("warning"):
                raise BridgeError("STORAGE_ERROR", data["warning"])
            if "rev" in payload and as_int(payload["rev"]) != data["rev"]:
                raise BridgeError("STALE_QUEUE", "片单已变更，请刷新后再试")
            index = {row["id"]: row for row in data["items"]}
            if any(key not in index for key in ids):
                raise BridgeError("STALE_QUEUE", "片单中已没有所选条目，请刷新后再试")
            rows = []
            for key in ids:
                item = index[key]
                _set_labels(item, fields)
                rows.append(dict(id=key, **_labels(item)))
        return dict(rev=data["rev"], items=rows)

    def add_folder(self, prepared):
        """Append one scanned season atomically. Reimporting a folder keeps existing items."""
        with self._batch_edit() as data:
            items = data["items"]
            known = {local_path_key(it["local_path"]) for it in items if it["kind"] == "file"}
            added = 0
            for item in prepared:
                key = local_path_key(item["local_path"])
                if key in known:
                    continue
                if len(items) >= MAX_ITEMS:
                    raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个，本次未添加" % MAX_ITEMS)
                known.add(key)
                items.append(item)
                added += 1
        return dict(added=added, duplicates=len(prepared) - added, total=len(items), rev=data["rev"])

    def add_batch(self, rows, *, group="", tags=(), shared_links=False):
        """Append selected public videos once, atomically, without changing playback."""
        from .public_list import MAX_ITEMS as BATCH_LIMIT, public_url, safe_title
        if shared_links:
            from .share_text import batch_url
            check_url = batch_url
        else:
            check_url = public_url
        fields = dict(group=_label(group, group=True), tags=_tags(tags))
        if not isinstance(rows, list) or not 1 <= len(rows) <= BATCH_LIMIT:
            raise BridgeError("BAD_REQUEST", "请选择 1 至 %d 集" % BATCH_LIMIT)
        prepared = []
        for row in rows:
            url = check_url(row.get("url")) if isinstance(row, dict) else None
            if not url:
                raise BridgeError("INVALID_LIST", "片单中有不支持的公开网址")
            item = make_item(dict(input=url, title=safe_title(row.get("title"), None),
                                  dur=row.get("duration"), start_pos=row.get("start_pos") if shared_links else 0),
                             allow_path=False)
            _set_labels(item, fields)
            prepared.append(item)
        ids, deduped = [], []
        with self._batch_edit() as data:
            items = data["items"]
            known = {}
            for old in items:
                if old.get("kind") == "url":
                    known.setdefault(check_url(old["uri"]), old["id"])
            for item in prepared:
                key = item["uri"]
                if key in known:
                    deduped.append(known[key])
                else:
                    if len(items) >= MAX_ITEMS:
                        raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个" % MAX_ITEMS)
                    items.append(item)
                    known[key] = item["id"]
                ids.append(known[key])
        return dict(ids=ids, deduped=deduped, added=len(ids) - len(deduped),
                    total=len(items), rev=data["rev"])

    def add_playing(self, item, selected=None):
        """A video that has just been opened becomes the current entry. It goes
        after the previous current one, so the rest of the list still follows.
        Opening something that is already listed reuses that entry. An explicit
        queue selection is bound to the exact row, even if the URL was resolved
        while loading. Never revive a removed selection or pick a duplicate."""
        with self._edit() as data:
            items = data["items"]
            old = next((it for it in items if it["id"] == item["id"]), None)
            if selected is not None and (old is None or target_of(old) != selected):
                return None
            if old is None:
                old = next((it for it in items if same_media(it, item)), None)
            if old is None:
                if len(items) >= MAX_ITEMS:
                    raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个" % MAX_ITEMS)
                at = next((i + 1 for i, it in enumerate(items) if it["id"] == data["current_id"]), len(items))
                items.insert(at, item)
                old = item
            elif old["kind"] == "url" and not old.get("title") and item.get("title"):
                old["title"] = item["title"]
            data["current_id"] = old["id"]
            return old["id"]

    def fill_title(self, item_id, title, *, expected_uri=None):
        """A late mpv title must not overwrite edits or resurrect removed rows."""
        with self._edit() as data:
            for it in data["items"]:
                if it["id"] == item_id and it["kind"] == "url" and not it.get("title"):
                    if expected_uri is not None and (it.get("uri") != expected_uri or it.get("local_no_export")):
                        return False
                    it["title"] = title
                    return True
        return False

    def set_current(self, item_id):
        with self._edit() as data:
            data["current_id"] = item_id

    def mark_played(self, item_id):
        """Mark only the exact personal entry. Never revive a removed item."""
        with self._edit() as data:
            for item in data["items"]:
                if item["id"] == item_id and not item.get("played"):
                    item["played"] = True
                    return True
        return False

    def update(self, item_id, **fields):
        with self._edit() as data:
            for it in data["items"]:
                if it["id"] == item_id:
                    it.update(fields)

    def remove(self, item_id):
        with self._edit() as data:
            index = next((i for i, it in enumerate(data["items"]) if it["id"] == item_id), None)
            if index is None:
                return False
            _recycle(data, [index])
            del data["items"][index]
            if data["current_id"] == item_id:
                data["current_id"] = None
        return True

    def move(self, item_id, to):
        with self._edit() as data:
            items = data["items"]
            it = next((x for x in items if x["id"] == item_id), None)
            if it is None:
                return False
            items.remove(it)
            items.insert(max(0, min(int(to), len(items))), it)
        return True

    def play_next(self, payload, current):
        """Resolve both positions under the writer lock. Never select or load a film."""
        if (not isinstance(payload, dict) or payload.keys() != {"id", "current_id"}
                or not isinstance(payload["id"], str) or not _ID.fullmatch(payload["id"])):
            raise BridgeError("BAD_REQUEST", "请选择要排到下一部的影片")
        if payload["current_id"] != current:
            raise BridgeError("STALE_QUEUE", "正在播放的影片已更换，请重新选择")
        if payload["id"] == current:
            raise BridgeError("BAD_REQUEST", "这部影片正在播放")
        with self._batch_edit(strict=True) as data:
            items = data["items"]
            positions = {row["id"]: i for i, row in enumerate(items)}
            if payload["id"] not in positions or (current is not None and current not in positions):
                raise BridgeError("STALE_QUEUE", "片单已变更，请重新选择")
            source = positions[payload["id"]]
            at = 0 if current is None else positions[current] + 1
            if source == at:
                raise BridgeError("BAD_REQUEST", "已经排在下一部了" if current else "已经排在第一部了")
            if source < at:
                at -= 1
            items.insert(at, items.pop(source))
        return dict(rev=data["rev"], moved=True, to=at)

    def _tidy_token(self, header, records):
        # Process-local snapshot handle. Never put paths, private media keys or
        # a reusable list of removed IDs on the wire or in a second disk file.
        digest = hashlib.blake2s(key=self._tidy_secret, digest_size=16)
        digest.update(json.dumps([self.session_epoch, header]).encode())
        for record in records:
            digest.update(json.dumps(record, sort_keys=True, ensure_ascii=False).encode())
        return digest.hexdigest()

    def _tidy_preview(self, data, current):
        groups, batches = _tidy_plan(data, current)
        # Include both projections. Comparing the revision alone misses an
        # external restore of a different list with the same revision.
        token = self._tidy_token(("preview", data["rev"], current, batches, TRASH_LIMIT),
                                 data["items"] + data["trash"])
        result = dict(token=token, groups=groups, clear_evict=_evictions(data, range(len(data["items"]))))
        for mode, indices in batches.items():
            result[mode] = len(indices)
            result[mode + "_evict"] = _evictions(data, indices)
        return result, batches

    def tidy(self, payload, current):
        """Return a public response and, privately, IDs of pending loads to cancel."""
        op = payload.get("op") if isinstance(payload, dict) else None
        if op == "preview" and payload.keys() == {"op"}:
            return self._tidy_preview(self._snapshot(), current)[0], None
        if op == "undo" and payload.keys() == {"op", "undo"}:
            return self._undo_tidy(payload["undo"]), None
        if (op != "apply" or payload.keys() != {"op", "mode", "token"}
                or payload["mode"] not in ("played", "duplicates")
                or not isinstance(payload["token"], str)):
            raise BridgeError("BAD_REQUEST", "请先预览要整理的片单")
        with self._batch_edit(strict=True) as data:
            preview, batches = self._tidy_preview(data, current)
            if payload["token"] != preview["token"]:
                raise BridgeError("STALE_QUEUE", "片单或当前播放已变更，请重新预览")
            indices = batches[payload["mode"]]
            if not indices:
                raise BridgeError("BAD_REQUEST", "没有需要清理的影片")
            items = data["items"]
            removed = frozenset(items[i]["id"] for i in indices)
            _recycle(data, indices)
            batch = data["trash"][:len(indices)]
            if {r["item"]["id"] for r in batch} != removed:
                raise BridgeError("QUEUE_FULL", "回收站放不下这一批，片单未改动")
            data["items"] = [it for it in items if it["id"] not in removed]
            if data["current_id"] in removed:
                data["current_id"] = None
            undo = f"{len(batch):04x}" + self._tidy_token("undo", batch)
        return dict(rev=data["rev"], count=len(batch), undo=undo), removed

    def _undo_tidy(self, token):
        if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{36}", token):
            raise BridgeError("BAD_REQUEST", "请选择要撤销的整理操作")
        count = int(token[:4], 16)
        with self._batch_edit(strict=True) as data:
            # Preserve concurrent changes to surviving live rows (played flag,
            # late titles, tags). Never overwrite a post-cleanup edit or replay
            # a token after a permanent deletion or private library disconnect.
            batch = data["trash"][:count]
            if not count or len(batch) != count or token[4:] != self._tidy_token("undo", batch):
                raise BridgeError("STALE_QUEUE", "回收站已变更，可在回收站中逐条恢复")
            self._restore(data, batch)
        return dict(rev=data["rev"], count=count)

    def clear(self):
        with self._edit() as data:
            _recycle(data, range(len(data["items"])))
            data["items"] = []
            data["current_id"] = None

    def trash(self, kind, payload, *, local_names=False):
        if kind == "queue.trash.list":
            data = self._snapshot()
        else:
            with self._edit() as data:
                self._edit_trash(data, kind, payload.get("id"))
        page = self.page(payload.get("offset"), payload.get("limit"), data, trash=True, local_names=local_names)
        if payload.get("paged") is True:
            return page
        return {"items": page["items"], "total": page["total"]}

    def _edit_trash(self, data, kind, item_id):
        if kind == "queue.trash.clear":
            data["trash"].clear()
            return
        record = next((r for r in data["trash"] if r["item"]["id"] == item_id), None)
        if record is None:
            raise BridgeError("BAD_REQUEST", "回收站里没有这一项")
        if kind == "queue.trash.purge":
            _trim(data, purge=item_id)
            return
        if kind != "queue.trash.restore":
            raise BridgeError("BAD_REQUEST", "不认识的回收站请求")

        self._restore(data, [record])

    @staticmethod
    def _restore(data, batch):
        # Slot numbers count both live rows and all gaps. Merge all restored
        # rows in one pass even if there were older entries in the trash.
        items, trash = data["items"], data["trash"]
        if len(items) + len(batch) > MAX_ITEMS:
            raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个" % MAX_ITEMS)
        ids = {it["id"] for it in items}
        clients = {it["client_item_id"] for it in items if it.get("client_item_id")}
        for record in batch:
            it = record["item"]
            cid = it.get("client_item_id")
            if it["id"] in ids or (cid and cid in clients):
                raise BridgeError("BAD_REQUEST", "待播列表里已有这一项")
            ids.add(it["id"])
            if cid:
                clients.add(cid)
        restored = {r["slot"]: r["item"] for r in batch}
        other = [r for r in trash if r["slot"] not in restored]
        gaps = {r["slot"] for r in other}
        live = iter(items)
        data["items"] = [restored[i] if i in restored else next(live)
                         for i in range(len(items) + len(trash)) if i not in gaps]
        data["trash"] = other


def handle(store, kind, payload):
    """The queue.* requests that work with or without a running player."""
    if kind == "queue.list":
        return store.page(payload.get("offset"), payload.get("limit"))
    if kind in TRASH_REQUESTS:
        return store.trash(kind, payload)
    if kind == "queue.add":
        to = as_int(payload.get("to"))
        if "to" in payload and to is None:
            raise BridgeError("BAD_REQUEST", "插入位置必须是整数")
        raw = payload.get("items")
        if not isinstance(raw, list) or not raw or len(raw) > PAGE_ITEMS:
            raise BridgeError("BAD_REQUEST", "一次可以加入 1 到 %d 项" % PAGE_ITEMS)
        items = []
        for i, r in enumerate(raw):
            try:
                items.append(make_item(r))
            except BridgeError as e:
                e.extra["index"] = i        # nothing is added; tell which one is wrong
                raise
        return store.add(items, insert_next=bool(payload.get("insert_next")), to=to)
    if kind == "queue.remove":
        if not store.remove(payload.get("id")):
            raise BridgeError("BAD_REQUEST", "待播列表里没有这一项")
    elif kind == "queue.move":
        to = as_int(payload.get("to"))
        if to is None or not store.move(payload.get("id"), to):
            raise BridgeError("BAD_REQUEST", "待播列表里没有这一项")
    elif kind == "queue.clear":
        store.clear()
    else:
        raise BridgeError("BAD_REQUEST", "不认识的请求：%s" % kind)
    return {"rev": store.load()["rev"]}
