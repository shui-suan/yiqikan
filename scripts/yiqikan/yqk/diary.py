"""Private viewing tickets. Only the playback coordinator can write ticket contents.

Untrusted text (including titles and nicknames) is checked on the way in.
The desktop receives summaries and may open one complete ticket at a time.
Only opaque match digests and a local poster flag are retained, never a path or URL.
"""
from __future__ import annotations

from collections import Counter, deque
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import stat
import time
import unicodedata

from . import diary_posters, queue_store, replay_format
from .common import BridgeError, MAX_LINE, MAX_NAME, MAX_ROOM, as_pos, bare_filename, encode, fmt_time
from .local_video import VIDEO_EXTENSIONS
from .market import schema
from .social import MOODS


FILENAME = "diary.json"
MAX_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 500
MAX_DETAIL = 48 * 1024
_ID = re.compile(r"d_[a-f0-9]{24}")
_KINDS = ("url", "file", "live", "library")
_HIDDEN = "影片已隐藏"
_NIGHT_CUTOFF = timedelta(hours=5)
_PRIVATE = re.compile(r"@|<|>|加入码|口令|[a-z0-9_-]{22,}|(?:[a-f0-9]{0,4}:){2,}", re.I)
_ARCHIVE_ERROR = "票夹格式不兼容或内容损坏，已保留原文件"
_DETAILS = ("afterglow", "relay", "metro", "moments", "film_s", "media_key")


def _text(value, limit, default=""):
    # Reuse the replay export policy, including invisible characters,
    # NFKC folding, invitation codes and URL/path checks. Never save a prefix
    # cut from unsafe text, even if the private part is past the length limit.
    try:
        clean = replay_format._text(value, limit)
    except replay_format.ReplayError:
        return default
    check = re.sub("[\u200d\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", unicodedata.normalize("NFKC", clean))
    return default if _PRIVATE.search(check) else clean


def _names(values, cap):
    return list(dict.fromkeys(name for v in _list(values, cap) if (name := _text(v, MAX_NAME))))


def _title(value, kind):
    # The general text filter treats .mkv like a domain. Only exempt a
    # recognised suffix on a native, local basename. Markdown hides it all.
    if kind == "file" and bare_filename(value):
        stem, suffix = os.path.splitext(value)
        if suffix.lower() in VIDEO_EXTENSIONS and _text(stem, 120) == stem and stem:
            return value
    return _text(value, 120, _HIDDEN)


def _list(raw, cap):
    return raw[:cap] if isinstance(raw, list) else []


def _details(row):
    cards, path, moments = [], [], []
    for card in _list(row.get("afterglow"), 50):
        if isinstance(card, dict) and isinstance(card.get("mood"), str) and card["mood"] in MOODS:
            note = _text(card.get("text"), 80)
            if note:
                cards.append(dict(by=_text(card.get("by"), MAX_NAME, "朋友"), mood=card["mood"], text=note))
    for step in _list(row.get("relay"), 50):
        if isinstance(step, dict):
            path.append(dict(by=_text(step.get("by"), MAX_NAME, "朋友"),
                             title=_text(step.get("title"), 120, _HIDDEN)))
    route = row.get("metro")
    route = route if isinstance(route, dict) else {}
    metro = {k: [_text(s, 120, _HIDDEN) for s in _list(route.get(k), 16)] for k in ("rode", "missed")}
    for event in _list(row.get("moments"), 60):
        if not isinstance(event, dict) or as_pos(event.get("pos")) is None:
            continue
        point = dict(pos=round(event["pos"], 3))
        if event.get("kind") == "resonance":
            moments.append(dict(point, kind="resonance", peers=_names(event.get("peers"), 8)))
        elif event.get("kind") == "high":
            moments.append(dict(point, kind="high", note=_text(event.get("note"), 80)))
    return dict(afterglow=cards, relay=path, metro=metro, moments=moments)


def _ticket(row, *, stored=False):
    key = row.get("id")
    stamp = row.get("ended_at")
    if (not isinstance(key, str) or not _ID.fullmatch(key) or row.get("kind") not in _KINDS
            or type(stamp) not in (float, int) or not 0 < stamp < 4102444800
            or as_pos(row.get("duration_s")) is None):
        raise ValueError()
    if stored:
        # Backups can cross time zones. New tickets use local wall time minus
        # five hours (UTC−12 through UTC+14); legacy dates had no subtraction.
        local_day = date.fromisoformat(row["date"])
        utc = datetime.fromtimestamp(stamp, timezone.utc)
        if not ((utc - timedelta(hours=12) - _NIGHT_CUTOFF).date() <= local_day
                <= (utc + timedelta(hours=14)).date()):
            raise ValueError()
        when = local_day.isoformat()
    else:
        # Shift after converting to local civil time, even on a DST change.
        when = (datetime.fromtimestamp(stamp) - _NIGHT_CUTOFF).date().isoformat()
    entry = dict(id=key, ended_at=stamp, date=when, kind=row["kind"],
                 title=_title(row.get("title"), row["kind"]), room=_text(row.get("room"), MAX_ROOM),
                 duration_s=round(row["duration_s"], 3), film_s=as_pos(row.get("film_s")) or 0,
                 peers=_names(row.get("peers"), 49), **_details(row))
    if "poster" in row:
        if row["poster"] is not True:
            raise ValueError()
        entry["poster"] = True
    if "media_key" in row:
        token = row["media_key"]
        if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{64}", token):
            raise ValueError()
        entry["media_key"] = token
    # Worst case is a full room, with long Unicode text in every field.
    # Drop complete tail entries only. Never split a string or emit half a card.
    remaining = len(encode(entry))
    groups = (entry["moments"], entry["relay"], entry["afterglow"])
    while remaining > MAX_DETAIL:
        group = max(groups, key=len)
        if stored or len(group) <= 1:
            raise ValueError()
        remaining -= len(encode(group.pop()))  # including the list separator
    return entry


def validate(obj):
    """Same strict closed schema for local reads, offline backup and doctor."""
    if (not isinstance(obj, dict) or obj.keys() != {"v", "rev", "enabled", "items"}
            or type(obj["v"]) is not int or obj["v"] != 1
            or type(obj["rev"]) is not int or not 0 <= obj["rev"] < 2**53
            or type(obj["enabled"]) is not bool or not isinstance(obj["items"], list)
            or len(obj["items"]) > MAX_ITEMS):
        raise ValueError()
    seen = set()
    for row in obj["items"]:
        if (not isinstance(row, dict) or _ticket(row, stored=True) != row
                or as_pos(row["film_s"]) is None or row["id"] in seen):
            raise ValueError()
        seen.add(row["id"])
    if not _fits(obj):
        raise ValueError()
    return {"items": len(seen), "enabled": obj["enabled"]}


def _face(row):
    moments = row["moments"]
    marks = dict(said=len(row["afterglow"]), relay=len(row["relay"]), stops=len(row["metro"]["rode"]),
                 resonance=_beats(row),
                 high=sum(m["kind"] == "high" for m in moments))
    return {k: v for k, v in row.items() if k not in _DETAILS} | dict(
        peers=list(row["peers"]), marks=marks, poster=row.get("poster", False))


def _beats(row):
    return sum(m["kind"] == "resonance" for m in row["moments"])


def _stats(rows):
    seconds = round(sum(row["duration_s"] for row in rows), 3)
    beats = sum(map(_beats, rows))
    return dict(sessions=len(rows), hours=round(seconds / 3600, 3), resonance_count=beats,
                films=len(rows), seconds=seconds, resonance=beats, nights=len({row["date"] for row in rows}))


def _page(data, args):
    month = args.get("month")
    query = args.get("query", "")
    limit, offset = args.get("limit", 60), args.get("offset", 0)
    if (args.keys() - {"month", "query", "limit", "offset"}
            or month is not None and (not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", month))
            or not isinstance(query, str) or len(query) > 60 or type(limit) is not int or not 1 <= limit <= 100
            or type(offset) is not int or not 0 <= offset <= MAX_ITEMS):
        raise BridgeError("BAD_REQUEST", "请检查票夹月份、关键词或分页范围")
    query = query.strip().casefold()
    all_rows = data["items"]
    calendar = {}
    for row in all_rows:
        calendar.setdefault(row["date"][:7], set()).add(row["date"])
    if not month and not query:
        month = max(calendar, default=None)
    rows = [row for row in all_rows if (not month or row["date"].startswith(month))
            and (not query or any(query in word.casefold() for word in [row["title"], *row["peers"]]))]
    result = dict(enabled=data["enabled"], month=month,
                  months=[dict(month=k, nights=len(v)) for k, v in sorted(calendar.items())],
                  stats=_stats(rows), items=[], has_more=False)
    budget = MAX_LINE // 2 - len(encode(result))
    for row in rows[offset:offset+limit]:
        item = _face(row)
        budget -= len(encode(item))
        if budget < 0:
            break
        result["items"].append(item)
    result["has_more"] = offset + len(result["items"]) < len(rows)
    return result


def _aliases(row):
    names = {row["room"], *row["peers"]}
    names.update(x["by"] for x in row["afterglow"] + row["relay"])
    for m in row["moments"]:
        names.update(m.get("peers", ()))
    return names


def _markdown(row):
    """Visible text only. Do not attribute cards or expose private file titles."""
    names = _aliases(row)
    names = sorted((re.escape(n) for n in names if n), key=len, reverse=True)
    aliases = re.compile("|".join(names), re.I) if names else None

    def plain(s):
        # A card may also address a person by name in the text.
        if aliases:
            s = aliases.sub("•", s)
        return re.sub(r"([\\*_\[\]()!#~|$@^&]|\x60)", r"\\\1", s)

    title = _HIDDEN if row["kind"] in ("file", "library") else plain(row["title"])
    lines = ["# " + title, "", f"{row['date']} · 一起看了 {fmt_time(row['duration_s'])}"]
    for label, bullets in (
        ("散场短评", [MOODS[c["mood"]] + " · " + plain(c["text"]) for c in row["afterglow"]]),
        ("观影接龙", [plain(x["title"]) for x in row["relay"]]),
        ("今晚专线", [plain(s) for s in row["metro"]["rode"]]),
        ("错过的站", [plain(s) for s in row["metro"]["missed"]]),
        ("同频和高能", [fmt_time(m["pos"]) + (" 同频" if m["kind"] == "resonance" else " 高能")
                      for m in row["moments"]]),
    ):
        if bullets:
            lines.extend(["", "## " + label, ""])
            lines.extend("- " + s for s in bullets)
    return "\n".join(lines) + "\n"


def _recap(data, args, local_names):
    period = args.get("period", "month")
    size = 7 if period == "month" else 4
    value = args.get("value", (datetime.now() - _NIGHT_CUTOFF).date().isoformat()[:size])
    if (args.keys() - {"period", "value"} or period not in ("month", "year")
            or not isinstance(value, str) or len(value) != size or value.startswith("0000")
            or not re.fullmatch(r"[0-9]{4}(?:-(?:0[1-9]|1[0-2]))?", value)):
        raise BridgeError("BAD_REQUEST", "请选择回顾月份 YYYY-MM 或年份 YYYY")
    rows = [r for r in data["items"] if r["date"].startswith(value)]
    stats = _stats(rows)
    shared = [r for r in rows if r["peers"]]
    watched = round(sum(r["duration_s"] for r in shared), 3)
    stats.update(shared_sessions=len(shared), shared_seconds=watched, shared_hours=round(watched / 3600, 3))
    # Use the recorded calendar day, even if the local time zone has changed.
    # The original schema knows the end time, not how a session spans hours.
    slots = Counter()
    weekend = 0
    totals, newest = Counter(), {}
    for row in rows:
        hour = datetime.fromtimestamp(row["ended_at"]).hour
        slot = "夜猫子" if hour < 6 or hour >= 22 else "早场" if hour < 12 else (
            "午后场" if hour < 18 else "晚场")
        slots[slot] += 1
        weekend += date.fromisoformat(row["date"]).weekday() >= 5
        beats = _beats(row)
        if beats:
            # A generic privacy placeholder has no reliable identity.
            title = row["title"]
            key = (row["kind"], row["id"] if title in (
                _HIDDEN, "本机影片", "本机替代片源", "私有片库", "在线视频", "直播") else title)
            totals[key] += beats
            newest.setdefault(key, row)
    labels = []
    if rows:
        labels.append(slots.most_common(1)[0][0])
        if weekend * 2 > len(rows):
            labels.append("周末档")
    lines = [f"# {value} 观影回顾", "",
             f"- 看了 {stats['sessions']} 场，共 {fmt_time(stats['seconds'])}",
             f"- 和朋友一起看了 {len(shared)} 场，共 {fmt_time(watched)}",
             f"- 同频 {stats['resonance_count']} 次"]
    if labels:
        lines.append("- 常看时段 · " + " · ".join(labels))
    top = None
    if totals:
        key, count = totals.most_common(1)[0]
        row = newest[key]
        title = row["title"]
        private = row["kind"] in ("file", "library")
        top = dict(id=row["id"], title=_HIDDEN if private and not local_names else title,
                   resonance_count=count)
        # Recheck the complete public title, including aliases from other tickets.
        # Never place user-authored notes, URLs, filenames or IDs in a recap export.
        text = _fold(title)
        if (private or not all(c.isalnum() or c in " 《》、,。!?·" for c in text)
                or any(_fold(n) in text for item in rows for n in _aliases(item) if n)):
            title = _HIDDEN
        lines.append(f"- 最多同频 · 《{title}》 · {count} 次")
    return dict(enabled=data["enabled"], period=period, value=value, stats=stats, labels=labels,
                top=top, markdown="\n".join(lines) + "\n")


def _fold(s):
    return re.sub("[\u200d\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", unicodedata.normalize("NFKC", s)).casefold()


def _safe_file(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise BridgeError("STORAGE_ERROR", "票夹文件类型异常，已保留原文件")


def _fits(obj):
    # Reserve room for the largest possible revision and a later preference toggle.
    raw = json.dumps(dict(obj, rev=2**53 - 1, enabled=False), ensure_ascii=False, indent=1,
                     allow_nan=False).encode("utf-8")
    # Keep every generated file within profile_backup's JSON structure budget.
    return len(raw) <= MAX_BYTES and sum(raw.count(c) for c in (b",", b"{", b"[")) <= 150000


class Diary:
    def __init__(self, data_dir, *, lock_timeout=3.0):
        self.folder = data_dir
        self.path = os.path.join(data_dir, FILENAME)
        self.lock = os.path.join(data_dir, "diary.lock")
        self.timeout = lock_timeout
        self.revision = 0
        self.enabled = True
        self._cache = None
        # IDs belong to one local playback session only. No trace of a torn
        # ticket needs to survive this process or be included in backups.
        self._removed = deque(maxlen=MAX_ITEMS)
        try:
            self._read()
        except BridgeError:
            self.enabled = False  # damaged optional data must never block playback

    def _read(self):
        try:
            _safe_file(self.path)
            raw = queue_store.read_personal(self.path, MAX_BYTES)
            if self._cache and self._cache[0] == raw:
                data = self._cache[1]
            elif raw is None:
                data = dict(v=1, rev=0, enabled=True, items=[])
            else:
                if sum(raw.count(c) for c in (b",", b"{", b"[")) > 150000:
                    raise ValueError()
                data = schema.loads(raw, MAX_BYTES)
                validate(data)
                data["items"].sort(key=lambda r: r["ended_at"], reverse=True)
        except (ValueError, TypeError, OSError, KeyError, OverflowError, RecursionError, BridgeError):
            raise BridgeError("STORAGE_ERROR", _ARCHIVE_ERROR) from None
        if self._cache and self._cache[0] != raw:
            # Another instance may have deleted a ticket before a late reveal.
            present = {row["id"] for row in data["items"]}
            self._removed.extend(row["id"] for row in self._cache[1]["items"] if row["id"] not in present)
        self.revision, self.enabled = data["rev"], data["enabled"]
        self._cache = (raw, data)
        return data

    def _change(self, edit, *, installing=None):
        try:
            _safe_file(self.lock)
            with queue_store.file_lock(self.lock, timeout=self.timeout):
                # Rows are replaced wholesale. Don't mutate a cached snapshot
                # until the atomic replacement succeeds.
                old = self._read()
                data = dict(old, items=list(old["items"]))
                if not edit(data):
                    return False
                data["rev"] = (data["rev"] + 1) % 2**53
                try:
                    _safe_file(self.path)
                    raw = queue_store.write_json(self.path, data)
                except Exception:
                    if installing:
                        diary_posters.discard(self.folder, installing)
                    raise
                remaining = {r["id"] for r in data["items"]}
                for r in old["items"]:
                    if r.get("poster") and r["id"] not in remaining:
                        diary_posters.discard(self.folder, r["id"])
                self._cache = (raw, data)
                self.revision, self.enabled = data["rev"], data["enabled"]
                return True
        except OSError:
            raise BridgeError("STORAGE_ERROR", "写入票夹失败，已保留原文件") from None

    def install_poster(self, key, image):
        """Late decoder result. Recheck under the same lock as deletion and restore."""
        def edit(data):
            if not data["enabled"]:
                return False
            for index, row in enumerate(data["items"]):
                if row["id"] == key and not row.get("poster"):
                    entry = data["items"][index] = dict(row, poster=True)
                    return (len(encode(entry)) <= MAX_DETAIL and _fits(data)
                            and diary_posters.write(self.folder, key, image))
            return False
        return self._change(edit, installing=key)

    def moment_key(self, args):
        """Private bridge lookup. Only an exact, already recorded point is playable."""
        if (not isinstance(args, dict) or set(args) - {"id", "pos", "kind", "confirm"}
                or not isinstance(args.get("id"), str) or not _ID.fullmatch(args["id"])
                or args.get("kind") not in ("resonance", "high")
                or as_pos(args.get("pos")) is None or type(args.get("confirm", False)) is not bool):
            raise BridgeError("BAD_REQUEST", "请从电影票选择一个时刻")
        for row in self._read()["items"]:
            if (row["id"] == args["id"] and row["kind"] in ("file", "url") and row.get("media_key")
                    and (not row["film_s"] or args["pos"] < row["film_s"])
                    and any(m["kind"] == args["kind"] and m["pos"] == args["pos"] for m in row["moments"])):
                return row["kind"], row["media_key"]
        return None

    def archive(self, row):
        """Local coordinator only. Update one session in place, including late reveals."""
        def edit(data):
            if not data["enabled"] or row.get("id") in self._removed:
                return False
            rows = data["items"]
            previous = next((x for x in rows if x["id"] == row.get("id")), {})
            incoming = dict(previous, **row)
            incoming.setdefault("ended_at", int(time.time()))
            entry = _ticket(incoming)
            if previous and previous["ended_at"] == entry["ended_at"]:
                # A late card or bookmark must not re-date an existing ticket.
                entry["date"] = previous["date"]
            if previous == entry:
                return False
            if previous:
                rows.remove(previous)
            rows.insert(0, entry)
            rows.sort(key=lambda r: r["ended_at"], reverse=True)
            del rows[MAX_ITEMS:]
            while rows and not _fits(data):
                rows.pop()
            return entry in rows

        try:
            return self._change(edit)
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
            raise BridgeError("BAD_REQUEST", "票夹记录格式有误") from None

    def request(self, kind, payload, *, local_names=False):
        if not isinstance(payload, dict):
            raise BridgeError("BAD_REQUEST", "请检查票夹参数")
        if kind == "diary.list":
            return _page(self._read(), payload)
        if kind == "diary.recap":
            return _recap(self._read(), payload, local_names)
        if kind == "diary.prefs":
            if payload.keys() != {"enabled"} or type(payload["enabled"]) is not bool:
                raise BridgeError("BAD_REQUEST", "请明确选择是否记录")

            def toggle(data):
                if payload["enabled"] == data["enabled"]:
                    return False
                data["enabled"] = payload["enabled"]
                return True

            self._change(toggle)
            return {"enabled": self.enabled}
        key = payload.get("id")
        if (kind not in ("diary.get", "diary.delete", "diary.export", "diary.poster")
                or payload.keys() != {"id"} or not isinstance(key, str) or not _ID.fullmatch(key)):
            raise BridgeError("BAD_REQUEST", "请检查票夹操作和编号")

        def find(data):
            for row in data["items"]:
                if row["id"] == key:
                    return row
            raise BridgeError("NOT_FOUND", "这张票已经不在了")

        if kind == "diary.delete":
            def remove(data):
                data["items"].remove(find(data))
                return True

            self._change(remove)
            self._removed.append(key)
            return {"id": key, "deleted": True}
        row = find(self._read())
        if kind == "diary.export":
            return {"markdown": _markdown(row)}
        if kind == "diary.poster":
            image = diary_posters.image(self.folder, key) if row.get("poster") else ""
            return {"id": key, "image": image}
        # Never give callers a mutable reference to the cached nested data.
        reply = row | _face(row)
        reply.pop("media_key", None)
        return json.loads(encode(reply))
