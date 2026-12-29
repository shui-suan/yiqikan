"""Suggest one local episode to returning viewers. Never request or publish a room item."""
import asyncio
import os
import re
from typing import NamedTuple

from . import diary, episode_match, history, queue_store
from .common import BridgeError
from .local_video import local_video
from .spire_map import _public_label


def _episode(kind, title):
    # Unlike sibling matching we have no folder on the ticket. A bare EP02,
    # season number or year cannot identify the same show across directories.
    pair = episode_match._number(title if kind == "file" else title + ".mp4")
    if not pair:
        return None
    prefix, number = pair
    stem = re.sub(r"(?:s\d{1,3}\s*)?(?:episode|ep|e|第)$", "", prefix).strip(" .-_[【(")
    if not any(c.isalpha() for c in stem):
        return None
    return prefix, number


def _last(rows, names, local_names):
    # Only the most recent shared ticket per nickname qualifies. Do not
    # reach back to a different season after a newer, unrecognised title.
    unseen, expected = set(names), {}
    for row in rows:
        friends = [n for n in row["peers"] if n in unseen]
        if not friends:
            continue
        unseen.difference_update(friends)
        kind = row["kind"]
        if kind == "url" or kind == "file" and local_names:
            pair = _episode(kind, row["title"])
            if pair:
                expected.setdefault((kind, pair[0], pair[1] + 1),
                                    dict(by=friends[0], date=row["date"], title=row["title"]))
        if not unseen:
            break
    return expected


def _stamp(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def _find(folder, use_history, expected):
    # Work on fresh read-only snapshots, never the live store or its DAV overlay.
    # load() on the live store may also purge expired recycle bin entries.
    queue = queue_store.QueueStore(folder)
    recent = history.History(folder)
    paths = [queue.path, recent.path] if use_history else [queue.path]
    before = list(map(_stamp, paths))
    diary._safe_file(queue.path)
    data, broken = queue._read_disk()
    if broken is not None or len(data["items"]) > queue_store.MAX_ITEMS:
        return None
    items = []
    if use_history:
        diary._safe_file(recent.path)
        items, broken = recent._read()
        if broken is not None or len(items) > history.LIMIT:
            return None
    choices = {key: {} for key in expected}
    kinds = {key[0] for key in expected}
    done = set()
    for source, records in (("queue", data["items"]), ("history", items)):
        for item in records:
            kind = item["kind"]
            if kind not in kinds or item.get("local_no_export"):
                continue
            if kind == "file":
                path = item["local_path"]
                name = queue_store.local_filename(path)
                if not name or diary._title(name, kind) != name:
                    continue
                identity = os.path.normcase(path)
            else:
                name = _public_label(item)
                if not name or diary._text(name, 120) != name:
                    continue
                identity = item["uri"]
            pair = _episode(kind, name)
            if not pair or (kind, *pair) not in choices:
                continue
            key = (kind, *pair)
            if item.get("done") or item.get("played"):
                done.add(key)
                continue
            if source == "history":
                if history.key_of(item) != item["key"]:
                    return None
            elif not re.fullmatch(r"it_[a-f0-9]{10,16}", item["id"]):
                continue
            if key in done or len(choices[key]) > 1 or (kind == "file" and not local_video(path)):
                continue
            # Prefer the saved progress of an unfinished history item.
            choices[key][identity] = dict(source=source, id=item["id"], next_title=name, episode=pair[1])
    if before != list(map(_stamp, paths)):
        return None
    for key, candidates in choices.items():
        if key not in done and len(candidates) == 1:
            return expected[key] | next(iter(candidates.values()))
    return None


class _Room(NamedTuple):
    session: str
    names: frozenset
    current: int | None
    local_names: bool
    use_history: bool


class Reunion:
    """One optional history event per visit. Explicit reads never consume the hint."""

    def __init__(self, journal):
        self.journal = journal
        self.sent = False
        self._notice = None
        self._read = None
        self._pending_join = False

    def clear(self):
        if self._notice:
            self._notice.cancel()
            self._notice = None
        self._pending_join = False
        self.sent = False

    def _state(self):
        b = self.journal.b
        sync = b.plugins.get("sync")
        if not sync or not sync._in_room():
            return None
        names = frozenset(name for name in sync.members if name != sync.my_name)
        return _Room(sync._room_session, names, sync.current, b._local_names, b.history.enabled)

    def arrived(self):
        if self.sent or not self.journal.store.enabled:
            return
        state = self._state()
        if state and state.names and state.current is None:
            self._pending_join = True
            if not self._notice or self._notice.done():
                self._notice = asyncio.create_task(self._announce())

    async def _announce(self):
        # Coalesce a burst of joins. Leave, opt-out and link changes invalidate
        # the result before it can be delivered to a desktop window.
        while self._pending_join and not self.sent:
            await asyncio.sleep(.5)
            self._pending_join = False
            state = self._state()
            if not state:
                return
            result = await self.request({"room_session": state.session})
            if isinstance(result, dict) and result["candidate"] and state == self._state():
                self.sent = True
                self.journal.b.emit_entry("diary.reunion", result)

    def _forget(self, task):
        if self._read and self._read[1] is task:
            self._read = None
        if not task.cancelled():
            task.exception()  # the last waiter may have left the room

    async def request(self, args):
        if not isinstance(args, dict) or args.keys() - {"room_session"}:
            return BridgeError("BAD_REQUEST", "请用当前房间查询")
        state = self._state()
        session = state.session if state else None
        if "room_session" in args and (not session or args["room_session"] != session):
            return BridgeError("STALE_ROOM", "已离开或更换房间")
        empty = dict(room_session=session, candidate=None)
        if not state or not state.names or state.current is not None:
            return empty
        try:
            data = self.journal.store._read()
            previous = _last(data["items"], state.names, state.local_names) if data["enabled"] else None
            if not previous:
                return empty
            key = (state, id(data), data["rev"])
            if not self._read or self._read[1].done():
                job = asyncio.to_thread(_find, self.journal.b.store.dir, state.use_history, previous)
                self._read = (key, asyncio.create_task(job))
                self._read[1].add_done_callback(self._forget)
            if self._read[0] != key:
                return empty
            match = await asyncio.shield(self._read[1])
            if not match or state != self._state() or data is not self.journal.store._read():
                return empty
            return dict(room_session=session, candidate=match.copy())
        except BridgeError as error:
            return error
        except (OSError, ValueError, TypeError, OverflowError, RecursionError, KeyError):
            return BridgeError("STORAGE_ERROR", "无法读取本机续看记录")
