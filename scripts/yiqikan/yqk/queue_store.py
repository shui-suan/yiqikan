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

from .common import (MAX_TITLE, MAX_URI, BridgeError, as_int, as_pos, clean_text, item_label, validate_item,
                     web_label, without_paths)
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
        for it in original["items"]:
            if _valid_item(it) and it["id"] not in seen:
                seen.add(it["id"])
                items.append(it)
        previous = original.get("trash", [])
        if isinstance(previous, list):
            for record in previous:
                if _valid_record(record):
                    trash.append({k: record[k] for k in ("slot", "deleted_at", "item")})
        current = original.get("current_id")
        rev = as_int(original.get("rev", 0))
        rejected = (len(items) != len(original["items"]) or not isinstance(previous, list)
                    or len(trash) != len(previous) or rev is None)
        data = dict(v=1, items=items, trash=trash, rev=rev or 0,
                    current_id=current if isinstance(current, str) and current in seen else None)
        if not rejected:
            self._remember(raw, data)
        return data, raw if rejected else None

    def _remember(self, raw, data):
        self._cache = (raw, _copy(data), time.monotonic()) if raw and len(raw) <= CACHE_BYTES else None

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

    def page(self, offset=0, limit=PAGE_ITEMS, data=None, trash=False):
        """Part of the list, small enough for one message."""
        data = data or self._snapshot()
        items = data["trash" if trash else "items"]
        offset = min(max(0, as_int(offset) or 0), len(items))
        limit = min(max(1, as_int(limit) or PAGE_ITEMS), PAGE_ITEMS)
        out, size = [], 0
        for it in items[offset:offset + limit]:
            if trash:
                it = dict(public_item(it["item"], self.privacy), deleted_at=it["deleted_at"])
            else:
                it = public_item(it, self.privacy)
            size += len(json.dumps(it, ensure_ascii=False).encode("utf-8"))
            if out and size > PAGE_BYTES:
                break
            out.append(it)
        result = {"rev": data["rev"], "total": len(items), "offset": offset, "limit": limit,
                  "has_more": offset + len(out) < len(items), "items": out}
        if data.get("warning"):
            result["warning"] = data["warning"]
        return result

    def search(self, payload):
        """Desktop-only, read-only view. Search only strings visible to the user.

        Never infer a match from a private filename, local path, signed URL,
        client token, or credentials. Filter the whole snapshot before paging.
        """
        import unicodedata

        query, trash = payload.get("query", ""), payload.get("trash", False)
        kind, status = payload.get("kind", "all"), payload.get("status", "all")
        order = payload.get("sort", "manual")
        if (not isinstance(query, str) or len(query) > 128 or type(trash) is not bool
                or kind not in ("all", "url", "file")
                or status not in ("all", "played", "unplayed")
                or order not in ("manual", "newest", "oldest", "title")):
            raise BridgeError("BAD_REQUEST", "请检查搜索词或筛选条件")

        def fold(value):
            return unicodedata.normalize("NFKC", value).casefold()

        def label(item):
            public = public_item(item, self.privacy)
            site = host_of(public["uri"]) if item["kind"] == "url" else ""
            title = clean_text(public.get("title"), MAX_TITLE)
            if not title or is_url(title):
                title = (site or "在线视频") if item["kind"] == "url" else (
                    item_label({"kind": "file", "name": public.get("name") or ""}) or "本地影片")
            if item["kind"] == "url":
                title = desktop_label(public, title)
            return title, site

        terms = fold(query).split()
        need_label = bool(terms) or order == "title"
        data = self._snapshot()
        items = data["trash" if trash else "items"]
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
            # Browsing, status filters and date sorts do not need the text
            # of off-page items. Keep the same privacy filter for every path.
            title, site = label(item) if need_label else (None, None)
            if terms:
                text = fold(title + " " + site)
                if not all(word in text for word in terms):
                    continue
            when = record["deleted_at"] if trash else item.get("added_at")
            rows.append({"id": item["id"], "kind": source, "title": title, "host": site,
                         "played": played, "time": as_int(when) or 0, "index": i})

        if order == "title":
            rows.sort(key=lambda r: fold(r["title"]))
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

    def fill_title(self, item_id, title):
        """A late mpv title must not overwrite edits or resurrect removed rows."""
        with self._edit() as data:
            for it in data["items"]:
                if it["id"] == item_id and it["kind"] == "url" and not it.get("title"):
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

    def trash(self, kind, payload):
        if kind == "queue.trash.list":
            data = self._snapshot()
        else:
            with self._edit() as data:
                self._edit_trash(data, kind, payload.get("id"))
        page = self.page(payload.get("offset"), payload.get("limit"), data, trash=True)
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
