# -*- coding: utf-8 -*-
"""yiqikan room server (pure standard library, asyncio).

Runs inside the companion ("/server start" in mpv) or standalone through
yiqikan_server.py on a VPS.

Model (mirrors how Syncplay behaves):
  * a room holds one shared playlist, the current item and one play state
    (paused, position, timestamp, revision);
  * clients send intents (pause / play / seek / playlist changes), the server
    applies them, bumps the revision and broadcasts the new state;
  * while playing, the room position follows the slowest member that is in
    sync, so faster members slow down or rewind to it.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import secrets

from .common import (APP_VERSION, DEFAULT_PORT, MAX_CHAT, MAX_LINE, MAX_NAME,
                     MAX_ROOM, MAX_TITLE, PROTO_VERSION, as_int, as_pos,
                     auth_digest, clean_text, decode, encode, item_key, now,
                     validate_item)

MAX_ROOMS = 200
MAX_MEMBERS = 50
MAX_ITEMS = 1000
HELLO_TIMEOUT = 15
IDLE_TIMEOUT = 60
REPORT_FRESH = 3.5
SEND_QUEUE = 2000

log = logging.getLogger("yiqikan.server")


class Conn:
    """One TCP connection with its own send queue (slow readers get dropped)."""

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.queue = asyncio.Queue(maxsize=SEND_QUEUE)
        self.member = None
        self.closed = False
        self.peer = writer.get_extra_info("peername")
        self.last_seen = now()
        self._tokens = 60.0
        self._token_t = now()

    def send(self, msg):
        if self.closed:
            return
        try:
            self.queue.put_nowait(encode(msg))
        except asyncio.QueueFull:
            log.warning("send queue full, dropping %s", self.peer)
            self.close()

    async def sender(self):
        try:
            while True:
                data = await self.queue.get()
                if data is None:
                    break
                self.writer.write(data)
                await self.writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            self.closed = True
            try:
                self.writer.close()
            except Exception:
                pass

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            try:
                self.writer.close()
            except Exception:
                pass

    def allow(self) -> bool:
        """Token bucket: 30 messages per second, bursts of 60."""
        t = now()
        self._tokens = min(60.0, self._tokens + (t - self._token_t) * 30.0)
        self._token_t = t
        if self._tokens < 1.0:
            return False
        self._tokens -= 1.0
        return True


class Member:
    def __init__(self, conn, name, sid):
        self.conn = conn
        self.name = name
        self.sid = sid
        self.room = None
        self.ready = False
        self.noslow = False
        self.report = None

    def public(self):
        r = self.report or {}
        return {
            "name": self.name,
            "ready": self.ready,
            "item": r.get("item"),
            "loading": r.get("loading"),
            "missing": r.get("missing"),
            "file": r.get("file"),
            "paused": r.get("paused", True),
            "buffering": r.get("buffering", False),
            "synced": r.get("synced", False),
            "noslow": self.noslow,
        }


class Room:
    def __init__(self, name):
        self.name = name
        self.members = {}
        self.items = []
        self.current = None
        self.next_id = 1
        self.plrev = 0
        self.paused = True
        self.pos = 0.0
        self.at = now()
        self.rev = 0
        self.by = None
        self.ref = None
        self.empty_since = None
        self.members_dirty = False

    def pos_now(self, t):
        return self.pos if self.paused else self.pos + (t - self.at)

    def state_msg(self, t, cause):
        return {"t": "state", "rev": self.rev, "paused": self.paused,
                "pos": round(self.pos_now(t), 3), "at": t, "by": self.by,
                "cause": cause, "ref": self.ref}

    def playlist_msg(self, by, cause):
        return {"t": "playlist", "items": self.items, "current": self.current,
                "plrev": self.plrev, "by": by, "cause": cause}

    def members_msg(self, event=None):
        return {"t": "members", "members": [m.public() for m in self.members.values()],
                "event": event}

    def snapshot(self, t):
        return {"t": "room", "room": self.name,
                "members": [m.public() for m in self.members.values()],
                "items": self.items, "current": self.current, "plrev": self.plrev,
                "state": self.state_msg(t, "snapshot")}

    def find(self, item_id):
        for i, it in enumerate(self.items):
            if it["id"] == item_id:
                return i
        return -1


class Server:
    def __init__(self, password="", motd="", empty_room_ttl=1800):
        self.password = password or ""
        self.motd = motd or ""
        self.empty_room_ttl = empty_room_ttl
        self.rooms = {}
        self.conns = set()
        self._srv = None
        self._tick = None
        self._handlers = {
            "ping": self._on_ping, "report": self._on_report, "ready": self._on_ready,
            "ctl": self._on_ctl, "chat": self._on_chat, "join": self._on_join,
            "pl_add": self._on_pl_add, "pl_remove": self._on_pl_remove,
            "pl_move": self._on_pl_move, "pl_select": self._on_pl_select,
            "pl_next": self._on_pl_next, "pl_prev": self._on_pl_prev,
            "pl_clear": self._on_pl_clear, "pl_title": self._on_pl_title,
        }

    # ------------------------------------------------------------------ life
    async def start(self, host=None, port=DEFAULT_PORT, tls=None):
        opts = {"ssl": tls, "ssl_handshake_timeout": 8} if tls is not None else {}
        self._srv = await asyncio.start_server(self._handle, host=host, port=port, limit=MAX_LINE, **opts)
        self._tick = asyncio.ensure_future(self._ticker())
        log.info("listening on %s", ", ".join(str(s.getsockname()) for s in self._srv.sockets))
        return self._srv

    @property
    def port(self):
        if not self._srv or not self._srv.sockets:
            return None
        return self._srv.sockets[0].getsockname()[1]

    def say_goodbye(self, message):
        for conn in list(self.conns):
            if conn.member is not None:
                conn.send({"t": "bye", "text": message})

    async def stop(self):
        if self._tick:
            self._tick.cancel()
        if self._srv:
            self._srv.close()
            for c in list(self.conns):
                c.close()
            try:
                await asyncio.wait_for(self._srv.wait_closed(), 2)
            except (asyncio.TimeoutError, Exception):
                pass
        for c in list(self.conns):
            c.close()
        self.conns.clear()

    # ------------------------------------------------------------ connection
    async def _handle(self, reader, writer):
        conn = Conn(reader, writer)
        self.conns.add(conn)
        sender = asyncio.ensure_future(conn.sender())
        try:
            nonce = secrets.token_hex(16)
            conn.send({"t": "welcome", "v": PROTO_VERSION, "server": "yiqikan-server/" + APP_VERSION,
                       "nonce": nonce, "auth": bool(self.password), "motd": self.motd})
            line = await asyncio.wait_for(reader.readline(), HELLO_TIMEOUT)
            if not line:
                return
            msg = decode(line)
            if msg["t"] != "hello" or not self._accept_hello(conn, msg, nonce):
                return
            while not conn.closed:
                line = await asyncio.wait_for(reader.readline(), IDLE_TIMEOUT)
                if not line:
                    break
                conn.last_seen = now()
                if not conn.allow():
                    continue
                try:
                    msg = decode(line)
                except ValueError:
                    continue
                handler = self._handlers.get(msg["t"])
                if handler and conn.member is not None:
                    try:
                        handler(conn.member, msg)
                    except Exception:
                        log.exception("handler %s failed", msg["t"])
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            pass
        finally:
            self._leave(conn)
            conn.close()
            self.conns.discard(conn)
            try:
                await asyncio.wait_for(sender, 2)
            except (asyncio.TimeoutError, Exception):
                sender.cancel()

    def _error(self, conn, code, text):
        conn.send({"t": "error", "code": code, "text": text})

    def _accept_hello(self, conn, msg, nonce):
        if msg.get("v") != PROTO_VERSION:
            self._error(conn, "version", "协议版本不兼容（服务器 v%d，客户端 v%s），请更新插件" % (PROTO_VERSION, msg.get("v")))
            return False
        if self.password:
            auth = msg.get("auth")
            if not isinstance(auth, str) or not hmac.compare_digest(auth, auth_digest(self.password, nonce)):
                self._error(conn, "bad_password", "服务器密码错误")
                log.info("bad password from %s", conn.peer)
                return False
        name = clean_text(msg.get("name"), MAX_NAME) or "游客"
        room = clean_text(msg.get("room"), MAX_ROOM) or "default"
        sid = clean_text(msg.get("sid"), 64)
        return self._join(conn, name, room, sid)

    def _join(self, conn, name, room_name, sid):
        room = self.rooms.get(room_name)
        if room is None:
            if len(self.rooms) >= MAX_ROOMS:
                self._cleanup_rooms(force=True)
            if len(self.rooms) >= MAX_ROOMS:
                self._error(conn, "too_many_rooms", "服务器房间数已满")
                return False
            room = Room(room_name)
            self.rooms[room_name] = room
        event = {"kind": "join", "name": name}
        old = room.members.get(name)
        if old is not None and sid and old.sid == sid:
            # same companion reconnecting: replace the stale connection quietly
            old.conn.member = None
            old.conn.close()
            del room.members[name]
            event = None
        elif old is not None:
            base, n = name, 2
            while name in room.members:
                name = "%s_%d" % (base[:MAX_NAME - 4], n)
                n += 1
            event = {"kind": "join", "name": name}
        if len(room.members) >= MAX_MEMBERS:
            self._error(conn, "room_full", "房间人数已满")
            return False
        m = Member(conn, name, sid)
        m.room = room
        conn.member = m
        room.members[name] = m
        room.empty_since = None
        t = now()
        conn.send({"t": "joined", "name": name, "room": room.name})
        conn.send(room.snapshot(t))
        self._broadcast(room, room.members_msg(event))
        log.info("%s joined room %s from %s", name, room.name, conn.peer)
        return True

    def _leave(self, conn):
        m = conn.member
        if m is None:
            return
        conn.member = None
        room = m.room
        if room.members.get(m.name) is m:
            del room.members[m.name]
            log.info("%s left room %s", m.name, room.name)
            if room.members:
                self._broadcast(room, room.members_msg({"kind": "leave", "name": m.name}))
            else:
                room.empty_since = now()

    def _broadcast(self, room, msg):
        for m in list(room.members.values()):
            m.conn.send(msg)

    # -------------------------------------------------------------- handlers
    def _on_ping(self, m, msg):
        m.conn.send({"t": "pong", "c": msg.get("c"), "s": now()})

    def _on_report(self, m, msg):
        t = now()
        f = msg.get("file")
        file_info = None
        if isinstance(f, dict):
            fname = clean_text(f.get("name"), 2000)
            if fname:
                file_info = {"name": fname}
                size = as_int(f.get("size"))
                if size is not None and size >= 0:
                    file_info["size"] = size
                dur = as_pos(f.get("dur"))
                if dur is not None:
                    file_info["dur"] = round(dur, 3)
        at = as_pos(msg.get("at"))
        at = t if at is None else min(t, max(t - 5.0, at))
        r = {
            "pos": as_pos(msg.get("pos")),
            "paused": bool(msg.get("paused", True)),
            "buffering": bool(msg.get("buffering", False)),
            "synced": bool(msg.get("synced", False)),
            "rev": as_int(msg.get("rev")),
            "item": as_int(msg.get("item")),
            "loading": as_int(msg.get("loading")),
            "missing": as_int(msg.get("missing")),
            "file": file_info,
            "at": at,
            "recv": t,
        }
        old = m.public()
        m.report = r
        m.noslow = bool(msg.get("noslow", False))
        if m.public() != old:
            m.room.members_dirty = True

    def _on_ready(self, m, msg):
        ready = bool(msg.get("ready"))
        if ready == m.ready:
            return
        m.ready = ready
        self._broadcast(m.room, m.room.members_msg({"kind": "ready", "name": m.name, "ready": ready}))

    def _on_ctl(self, m, msg):
        room = m.room
        # Older clients omit item/rev. A delayed action from the previous
        # film must never seek, play or pause its successor.
        if "item" in msg and as_int(msg["item"]) != room.current:
            return
        op = msg.get("op")
        pos = as_pos(msg.get("pos"))
        if op not in ("pause", "play", "seek") or pos is None:
            return
        t = now()
        if op == "seek" and "delta" in msg:
            # Apply each tap once on the room clock, including overlapping taps
            # from different members. pos is the fallback for older servers.
            delta = msg["delta"]
            if type(delta) not in (int, float) or not -1e7 <= delta <= 1e7:
                return
            pos = min(1e7, max(0.0, room.pos_now(t) + delta))
            duration = as_pos(msg.get("duration"))
            if duration:
                pos = min(duration, pos)
        elif op != "seek" and "rev" in msg and as_int(msg["rev"]) != room.rev:
            # A pause in flight must not undo another member's seek.
            pos = room.pos_now(t)
        if op == "pause":
            room.paused = True
        elif op == "play":
            room.paused = False
            index = room.find(room.current)
            if index >= 0 and not room.items[index].get("played"):
                room.items[index]["played"] = True
                self._publish_playlist(room, m.name, "played", False)
        room.pos = pos
        room.at = t
        room.rev += 1
        room.by = m.name
        room.ref = None
        self._broadcast(room, room.state_msg(t, op))

    def _on_chat(self, m, msg):
        text = clean_text(msg.get("text"), MAX_CHAT)
        if text:
            self._broadcast(m.room, {"t": "chat", "from": m.name, "text": text})

    def _on_join(self, m, msg):
        room_name = clean_text(msg.get("room"), MAX_ROOM)
        if not room_name or room_name == m.room.name:
            return
        conn, name, sid = m.conn, m.name, m.sid
        self._leave(conn)
        if not self._join(conn, name, room_name, sid):
            conn.close()

    # playlist ---------------------------------------------------------------
    def _set_current(self, room, item_id, by):
        t = now()
        room.current = item_id
        room.paused = True
        room.pos = 0.0
        room.at = t
        room.rev += 1
        room.by = by
        room.ref = None
        for mm in room.members.values():
            mm.ready = False
        room.members_dirty = True

    def _publish_playlist(self, room, by, cause, current_changed):
        room.plrev += 1
        # playlist first, then state: clients drop the old file before they
        # see the new play state
        self._broadcast(room, room.playlist_msg(by, cause))
        if current_changed:
            self._broadcast(room, room.state_msg(now(), "load"))

    def _on_pl_add(self, m, msg):
        room = m.room
        raw_items = msg.get("items")
        if not isinstance(raw_items, list):
            return
        ids = []
        for raw in raw_items[:200]:
            it = validate_item(raw)
            if it is None:
                continue
            key = item_key(it)
            existing = next((x for x in room.items if item_key(x) == key), None)
            if existing is not None:
                ids.append(existing["id"])
                continue
            if len(room.items) >= MAX_ITEMS:
                break
            it["id"] = room.next_id
            it["by"] = m.name
            room.next_id += 1
            room.items.append(it)
            ids.append(it["id"])
        if not ids:
            return
        select = None
        if msg.get("select"):
            idx = as_int(msg.get("select_index")) or 0
            select = ids[min(max(idx, 0), len(ids) - 1)]
        elif room.current is None and not msg.get("queue_only"):
            select = ids[0]
        changed = select is not None and select != room.current
        if changed:
            self._set_current(room, select, m.name)
        self._publish_playlist(room, m.name, "add", changed)

    def _on_pl_remove(self, m, msg):
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        if idx < 0:
            return
        removed = room.items.pop(idx)
        changed = False
        if removed["id"] == room.current:
            changed = True
            if room.items:
                self._set_current(room, room.items[min(idx, len(room.items) - 1)]["id"], m.name)
            else:
                self._set_current(room, None, m.name)
        self._publish_playlist(room, m.name, "remove", changed)

    def _on_pl_move(self, m, msg):
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        to = as_int(msg.get("to"))
        if idx < 0 or to is None:
            return
        it = room.items.pop(idx)
        to = min(max(to, 0), len(room.items))
        room.items.insert(to, it)
        self._publish_playlist(room, m.name, "move", False)

    def _on_pl_select(self, m, msg):
        room = m.room
        item_id = as_int(msg.get("id"))
        if room.find(item_id) < 0 or item_id == room.current:
            return
        self._set_current(room, item_id, m.name)
        self._publish_playlist(room, m.name, "select", True)

    def _step(self, m, msg, delta):
        room = m.room
        # only the first client that reaches the end moves the room on
        if as_int(msg.get("from")) != room.current or room.current is None:
            return
        idx = room.find(room.current) + delta
        if idx >= len(room.items) or idx < 0:
            if not msg.get("loop") or not room.items:
                return
            idx %= len(room.items)
        self._set_current(room, room.items[idx]["id"], m.name)
        self._publish_playlist(room, m.name, "next" if delta > 0 else "prev", True)

    def _on_pl_next(self, m, msg):
        self._step(m, msg, 1)

    def _on_pl_prev(self, m, msg):
        self._step(m, msg, -1)

    def _on_pl_clear(self, m, msg):
        room = m.room
        if not room.items:
            return
        room.items = []
        self._set_current(room, None, m.name)
        self._publish_playlist(room, m.name, "clear", True)

    def _on_pl_title(self, m, msg):
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        title = clean_text(msg.get("title"), MAX_TITLE)
        if idx < 0 or not title or room.items[idx].get("title"):
            return
        room.items[idx]["title"] = title
        self._publish_playlist(room, m.name, "title", False)

    # ---------------------------------------------------------------- ticker
    async def _ticker(self):
        n = 0
        while True:
            await asyncio.sleep(0.25)
            n += 1
            t = now()
            try:
                for room in list(self.rooms.values()):
                    if room.members_dirty and room.members:
                        room.members_dirty = False
                        self._broadcast(room, room.members_msg())
                    if n % 4 == 0 and room.members:
                        self._sync_room(room, t)
                if n % 20 == 0:
                    self._cleanup_rooms()
                    for c in list(self.conns):
                        if t - c.last_seen > IDLE_TIMEOUT:
                            c.close()
            except Exception:
                log.exception("ticker failed")

    def _eligible(self, room, m, t):
        r = m.report
        return (r is not None and r["item"] == room.current and r["rev"] == room.rev
                and r["pos"] is not None and not r["paused"] and not r["buffering"]
                and t - r["recv"] <= REPORT_FRESH)

    def _sync_room(self, room, t):
        lags = {}
        if room.current is not None and not room.paused:
            best = None
            exts = {}
            for m in room.members.values():
                if not self._eligible(room, m, t):
                    continue
                r = m.report
                ext = r["pos"] + max(0.0, t - r["at"])
                exts[m.name] = ext
                if r["synced"] and not m.noslow and (best is None or ext < best[0]):
                    best = (ext, m.name)
            if best is not None:
                room.pos, room.at, room.ref = best[0], t, best[1]
            ref_pos = room.pos_now(t)
            lags = {name: round(ext - ref_pos, 2) for name, ext in exts.items()}
        msg = room.state_msg(t, "sync")
        msg["t"] = "sync"
        msg["lags"] = lags
        self._broadcast(room, msg)

    def _cleanup_rooms(self, force=False):
        t = now()
        ttl = 0 if force else self.empty_room_ttl
        for name, room in list(self.rooms.items()):
            if not room.members and room.empty_since is not None and t - room.empty_since >= ttl:
                del self.rooms[name]


async def serve_forever(host, port, password="", motd=""):
    srv = Server(password=password, motd=motd)
    await srv.start(host=host, port=port)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await srv.stop()
