# -*- coding: utf-8 -*-
"""Watch history: where the user stopped in what, on this computer only.

It lives next to the personal list (history.json) and never goes to a room.
What leaves the bridge has no path and no address in it: the desktop page gets
a title (hidden the same way the list hides file names), the site of an online
video and the times. See docs/TEST10_HOST_API.md.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time

from .common import MAX_TITLE, BridgeError, as_number, as_pos, clean_text, without_paths
from .media import host_of, is_url, normalize_url
from .queue_store import file_lock, personal_json, preserve_damaged, public_label, read_personal, write_json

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
    return "f:" + os.path.normcase(os.path.abspath(item["local_path"]))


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
        self.session = None    # the file playing now: {"key", "item", "title", "saved", "at", "dropped"}

    # ------------------------------------------------------------- storage
    def _read(self):
        raw = read_personal(self.path, 16 * 1024 * 1024)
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
        return _order(items) != before

    # ---------------------------------------------------------- for the page
    def public(self, e):
        out = {"id": e["id"], "kind": e["kind"], "pos": round(float(e["pos"]), 1),
               "dur": round(float(e["dur"]), 1), "updated": int(e["updated"]), "done": bool(e.get("done"))}
        if e["kind"] == "url":
            host = host_of(e["uri"])
            host = host[4:] if host.startswith("www.") else host
            title = e.get("title") or ""
            out["host"] = host
            out["title"] = (title if title and without_paths(title) == title and "://" not in title else host)[:200]
        else:
            out["title"] = public_label({"kind": "file", "name": e.get("name") or "", "title": e.get("title")},
                                        self.privacy)[:200]
        return out

    def page(self, limit=PAGE):
        if not self.enabled:
            return {"enabled": False, "items": []}
        try:
            limit = max(1, min(LIMIT, int(limit)))
        except (TypeError, ValueError, OverflowError):
            limit = PAGE
        try:
            items, rejected = self._read()
        except BridgeError as exc:
            return {"enabled": True, "items": [], "warning": exc.message}
        out = {"enabled": True, "items": [self.public(e) for e in items[:limit]]}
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
        if self.session and self.session["key"] == e["key"]:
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
        self.learn_title(title or item.get("title"))

    def learn_title(self, title):
        s = self.session
        if s is None or s["title"] or s["item"]["kind"] != "url":
            return
        title = clean_text(title, MAX_TITLE) if isinstance(title, str) else ""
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
