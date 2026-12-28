"""Gentle metadata lookup for explicit local adds. Never crawl a received list."""
from __future__ import annotations

import asyncio
from collections import OrderedDict

from . import public_titles
from .common import now, room_title
from .media import desktop_label, normalize_url

LIMIT = 200
DEFER = .2
INTERVAL = .75


class QueueTitles:
    """One worker across both lists. Only canonical public video IDs leave the bridge."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.expected = OrderedDict()
        self.pending = OrderedDict()
        self.cache = OrderedDict()
        self.task = None
        self.not_before = 0
        self.closed = False

    def close(self):
        self.closed = True
        if self.task:
            self.task.cancel()
        self.pending.clear()
        self.expected.clear()
        self.cache.clear()

    def _key(self, source):
        if self.closed or not isinstance(source, str):
            return ""
        key = public_titles.public_key(source)
        return key if key and self.bridge.trusted(source) and self.bridge.trusted(key) else ""

    def personal(self, ids, rows):
        for item_id, row in zip(ids, rows):
            if not row.get("title"):
                key = self._key(row.get("input") or row.get("url"))
                if key:
                    self._schedule(key, (None, item_id))

    def room_request(self, room, method, args):
        if method == "add":
            if not args.get("title"):
                self.submitted(room, args.get("input"))
        elif item_id := args.get("item_id") or args.get("id"):
            # Only an explicit share of an eligible personal row, never a
            # path or URL taken from the player or a remote playlist.
            try:
                row = self.bridge.store.get(item_id)
            except Exception:
                return
            if row and row.get("kind") == "url" and not row.get("title") and not row.get("local_no_export"):
                self.submitted(room, row["uri"])

    def submitted(self, room, source):
        # pl_add does not carry client-generated IDs. Bind our request to its
        # session until the server assigns one, never to someone else's add.
        key = self._key(source)
        if key and room._room_session:
            # The room preserves the exact VOD host, scheme and trailing slash.
            # Keep the wire identity separate from the single HTTPS lookup key.
            token = (room._room_session, normalize_url(source))
            self.expected[token] = (now() + 30, key)
            self.expected.move_to_end(token)
            if len(self.expected) > LIMIT:
                self.expected.popitem(last=False)

    def accepted(self, room):
        if not self.expected:
            return
        for item in room.items:
            if item.get("by") != room.my_name or item.get("kind") != "url":
                continue
            # Match exactly what our client published. A legacy ?p=1 row
            # must not consume the acknowledgement for a new canonical URL.
            uri = item.get("uri")
            if not isinstance(uri, str):
                continue
            until, key = self.expected.pop((room._room_session, uri), (0, ""))
            if until > now() and not item.get("title"):
                self._schedule(key, (room._room_session, item["id"]))

    def _schedule(self, key, target):
        if sum(map(len, self.pending.values())) >= LIMIT:
            return
        self.pending.setdefault(key, set()).add(target)
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._run())

    def _resolve(self, key, target):
        session, item_id = target
        room = None
        if session is None:
            item = self.bridge.store.get(item_id)
        else:
            room = self.bridge.plugins.get("sync")
            if not room or session != room._room_session or not room._in_room():
                return None
            item = next((i for i in room.items if i.get("id") == item_id and i.get("by") == room.my_name), None)
        if (item and item.get("kind") == "url" and not item.get("title")
                and not item.get("local_no_export") and self._key(item.get("uri")) == key):
            return room, item

    async def _commit(self, key, targets, value):
        # Back on the serialized bridge queue. IDs can have been removed,
        # reused, manually titled or populated by mpv while HTTPS was pending.
        for target in targets:
            try:
                result = self._resolve(key, target)
                if not result:
                    continue
                room, row = result
                title = room_title(value, row["uri"])
                if not title:
                    continue
                if room:
                    room.net.send({"t": "pl_title", "id": row["id"], "title": title})
                elif self.bridge.store.fill_title(row["id"], title, expected_uri=row["uri"]):
                    self.bridge._queue_changed({"id": row["id"], "title": desktop_label(row, title)})
            except Exception:
                # Optional metadata must never turn into a playback error.
                continue

    async def _run(self):
        await asyncio.sleep(DEFER)
        while self.pending:
            key = next(iter(self.pending))
            try:
                expires, title = self.cache.get(key, (0, ""))
                if expires <= now():
                    await asyncio.sleep(max(0, self.not_before - now()))
                    if not any(self._resolve(key, target) for target in self.pending[key]):
                        continue
                    # Don't launch another thread while a stalled DNS call
                    # still owns this one. Discard its late result.
                    started = now()
                    title = await asyncio.to_thread(public_titles.fetch_title, key)
                    if now() - started > 5:
                        title = ""
                    self.not_before = now() + INTERVAL
                    self.cache[key] = (now() + (1800 if title else 90), title)
                    self.cache.move_to_end(key)
                    if len(self.cache) > LIMIT:
                        self.cache.popitem(last=False)
                if title and not self.closed:
                    self.bridge.post(self._commit, key, self.pending[key], title)
            except Exception:
                self.not_before = now() + INTERVAL
            finally:
                self.pending.pop(key, None)
