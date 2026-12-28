# -*- coding: utf-8 -*-
"""Personal queue: one JSON file on this computer, shared by every process
that needs it (bridge instances and the browser's native host).

It belongs to the user alone. Rooms have their own list inside the sync
plugin; nothing in here is ever sent to other people unless the user shares
an item explicitly.
"""
from __future__ import annotations

from bisect import bisect_left
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import secrets
import tempfile
import time
import unicodedata

from .common import (MAX_FILENAME, MAX_TITLE, MAX_URI, BridgeError, as_int, as_pos, bare_filename, clean_text,
                     item_label, validate_item, web_label, without_paths)
from .media import desktop_label, host_of, is_url, normalize_url, privacy_name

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


def same_media(a, b):
    if a.get("kind") != b.get("kind"):
        return False
    if a.get("kind") == "url":
        return a.get("uri") == b.get("uri")
    return os.path.normcase(a.get("local_path") or "") == os.path.normcase(b.get("local_path") or "")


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


def _row(item, privacy, local_names):
    row = public_item(item, privacy)
    if local_names and item["kind"] == "file":
        title = local_filename(item.get("local_path"))
        if title:
            row["title"] = title
    return row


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
    if not isinstance(item, dict):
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
    for record in data["trash"]:
        item_id = record["item"]["id"]
        if record["deleted_at"] <= cutoff or item_id == purge or item_id in seen or len(kept) >= TRASH_LIMIT:
            gaps.append(record["slot"])
        else:
            kept.append(record)
            seen.add(item_id)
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


def _empty():
    return {"v": 1, "rev": 0, "current_id": None, "items": [], "trash": []}


def _copy(data):
    # Queue entries only contain scalar values. Give each reader independent
    # rows and trash slots, including readers in the library worker pool.
    return dict(data, items=[i.copy() for i in data["items"]],
                trash=[dict(r, item=r["item"].copy()) for r in data["trash"]])


class QueueStore:
    def __init__(self, data_dir=None, privacy="raw", *, lock_timeout=3.0):
        self.dir = data_dir or default_data_dir()
        self.lock_timeout = lock_timeout
        self.privacy = privacy          # how pages for the entries show file names
        self.path = os.path.join(self.dir, "queue.json")
        self.lock = os.path.join(self.dir, "queue.lock")
        self._cache = None

    # ------------------------------------------------------------- reading
    def _read(self):
        raw = read_personal(self.path, MAX_QUEUE_BYTES)
        if raw is None:
            self._cache = None
            return _empty(), None
        cached = self._cache
        if cached and cached[0] == raw:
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

    def _snapshot(self):
        try:
            data, rejected = self._read()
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
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            return None

    def get(self, item_id):
        return next((it for it in self.load()["items"] if it["id"] == item_id), None)

    def page(self, offset=0, limit=PAGE_ITEMS, data=None, trash=False, *, local_names=False):
        """Part of the list, small enough for one message."""
        data = data or self._snapshot()
        items = data["trash" if trash else "items"]
        offset = min(max(0, as_int(offset) or 0), len(items))
        limit = min(max(1, as_int(limit) or PAGE_ITEMS), PAGE_ITEMS)
        out, size = [], 0
        for it in items[offset:offset + limit]:
            if trash:
                it = dict(_row(it["item"], self.privacy, local_names), deleted_at=it["deleted_at"])
            else:
                it = _row(it, self.privacy, local_names)
            size += len(json.dumps(it, ensure_ascii=False).encode("utf-8"))
            if out and size > PAGE_BYTES:
                break
            out.append(it)
        result = {"rev": data["rev"], "total": len(items), "offset": offset, "limit": limit,
                  "has_more": offset + len(out) < len(items), "items": out}
        if data.get("warning"):
            result["warning"] = data["warning"]
        return result

    def search(self, payload, *, local_names=False):
        """Desktop-only, read-only view. Search only strings visible to the user.

        Never infer a match from a private filename, local path, signed URL,
        client token, or credentials. Filter the whole snapshot before paging.
        """
        show_labels = payload.get("labels", False)
        group = _fold(_label(payload["group"], group=True)) if "group" in payload else None
        tag = _fold(_label(payload["tag"])) if "tag" in payload else None
        query, trash = payload.get("query", ""), payload.get("trash", False)
        kind, status = payload.get("kind", "all"), payload.get("status", "all")
        order = payload.get("sort", "manual")
        if (not isinstance(query, str) or len(query) > 128 or type(trash) is not bool or type(show_labels) is not bool
                or kind not in ("all", "url", "file")
                or status not in ("all", "played", "unplayed")
                or order not in ("manual", "newest", "oldest", "title")):
            raise BridgeError("BAD_REQUEST", "请检查搜索词或筛选条件")

        privacy = self.privacy

        def label(item):
            public = _row(item, privacy, local_names)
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
        data = self._snapshot()
        section = "trash" if trash else "items"
        items = data[section]
        # A search worker may race another instance's edits. Share only
        # immutable projections of matching, fully validated snapshots.
        # The memo dies with the byte cache (expiry, eviction or replacement).
        cache = self._cache
        memo = (cache[3] if need_label and cache and not data.get("warning")
                and items == cache[1][section] else None)
        rows = []
        for i, record in enumerate(items):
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
        offset = min(max(0, as_int(payload.get("offset")) or 0), len(rows))
        limit = min(max(1, as_int(payload.get("limit")) or PAGE_ITEMS), PAGE_ITEMS)
        page, size = [], 0
        for row in rows[offset:offset + limit]:
            if not need_label:
                record = items[row["index"]]
                row["title"], row["host"] = label(record["item"] if trash else record)
            size += len(json.dumps(row, ensure_ascii=False).encode("utf-8")) + 2
            if size > PAGE_BYTES:
                break
            page.append(row)
        result = {"rev": data["rev"], "total": len(rows), "count": len(items), "offset": offset,
                  "items": page, "has_more": offset + len(page) < len(rows)}
        if data.get("warning"):
            result["warning"] = data["warning"]
        return result

    # ------------------------------------------------------------- writing
    @contextlib.contextmanager
    def _edit(self, wait=True):
        with file_lock(self.lock, self.lock_timeout if wait else 0):
            data, rejected = self._read()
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
                raw = write_json(self.path, data)
                self._remember(raw, data)

    def add(self, new_items, insert_next=False, to=None):
        """Returns {"ids", "deduped", "total", "rev"}.

        Sending the same entry again (same client_item_id, e.g. a retry after a
        lost answer) changes nothing. The same video may be in the list several
        times: two entries can have different start positions."""
        ids, deduped = [], []
        with self._edit() as data:
            items = data["items"]
            known = {it["client_item_id"]: it["id"] for it in items if it.get("client_item_id")}
            at = len(items)
            if to is not None:
                at = max(0, min(to, len(items)))
            elif insert_next:
                at = next((i + 1 for i, it in enumerate(items) if it["id"] == data["current_id"]), len(items))
            for new in new_items:
                cid = new.get("client_item_id")
                if cid and cid in known:
                    ids.append(known[cid])
                    deduped.append(known[cid])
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
    def _batch_edit(self):
        try:
            with self._edit() as data:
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
            known = {os.path.normcase(it["local_path"]) for it in items if it["kind"] == "file"}
            added = 0
            for item in prepared:
                key = os.path.normcase(item["local_path"])
                if key in known:
                    continue
                if len(items) >= MAX_ITEMS:
                    raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个，本次未添加" % MAX_ITEMS)
                known.add(key)
                items.append(item)
                added += 1
        return dict(added=added, duplicates=len(prepared) - added, total=len(items), rev=data["rev"])

    def add_batch(self, rows, *, group="", tags=()):
        """Append selected public videos once, atomically, without changing playback."""
        from .public_list import MAX_ITEMS as BATCH_LIMIT, public_url, safe_title
        fields = dict(group=_label(group, group=True), tags=_tags(tags))
        if not isinstance(rows, list) or not 1 <= len(rows) <= BATCH_LIMIT:
            raise BridgeError("BAD_REQUEST", "请选择 1 至 %d 集" % BATCH_LIMIT)
        prepared = []
        for row in rows:
            url = public_url(row.get("url")) if isinstance(row, dict) else None
            if not url:
                raise BridgeError("INVALID_LIST", "片单中有不支持的公开网址")
            item = make_item(dict(input=url, title=safe_title(row.get("title"), None),
                                  dur=row.get("duration")), allow_path=False)
            _set_labels(item, fields)
            prepared.append(item)
        ids, deduped = [], []
        with self._batch_edit() as data:
            items = data["items"]
            known = {}
            for old in items:
                if old.get("kind") == "url":
                    known.setdefault(public_url(old["uri"]), old["id"])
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

        # Restore the exact entry, never merging different starts of one video.
        item, items = record["item"], data["items"]
        cid = item.get("client_item_id")
        if any(it["id"] == item["id"] or (cid and it.get("client_item_id") == cid) for it in items):
            raise BridgeError("BAD_REQUEST", "待播列表里已有这一项")
        if len(items) >= MAX_ITEMS:
            raise BridgeError("BAD_REQUEST", "待播列表最多放 %d 个" % MAX_ITEMS)
        data["trash"].remove(record)
        slot = record["slot"]
        at = slot - sum(r["slot"] < slot for r in data["trash"])
        items.insert(max(0, min(at, len(items))), item)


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
