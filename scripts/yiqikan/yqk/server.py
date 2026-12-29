# -*- coding: utf-8 -*-
"""yiqikan room server (pure standard library, asyncio).

Runs inside the companion ("/server start" in mpv) or standalone through
yiqikan_server.py on a VPS.

Model (mirrors how Syncplay behaves):
  * a room holds one shared playlist, the current item and one play state
    (paused, position, timestamp, revision);
  * clients send intents (pause / play / seek / playlist changes), the server
    applies them, bumps the revision and broadcasts the new state;
  * one server clock is authoritative. Reports measure lag and confirm EOF.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
from bisect import bisect_left
from collections import defaultdict
from itertools import chain

from . import avatar
from .ballot import Ballot
from .social import Afterglow, Chain
from .spire_map import Spire
from . import coop_map, map_signals, party, room_interactions, spoiler, spotlight
from .common import (APP_VERSION, BridgeError, DEFAULT_PORT, MAX_CHAT, MAX_FILENAME, MAX_LINE, MAX_NAME,
                     MAX_ROOM, PROTO_VERSION, RateLimit, as_int, as_number, as_pos,
                     auth_digest, clean_text, decode, encode, hall_act, hall_look, item_key, item_label, now,
                     live_page, report_label, room_title, same_item, validate_item)

MAX_ROOMS = 200
MAX_MEMBERS = 50
MAX_ITEMS = 1000
HELLO_TIMEOUT = 15
IDLE_TIMEOUT = 60
REPORT_FRESH = 3.5
PULSE_WINDOW = 2.5       # pair two distinct, unconsumed key presses
PULSE_GAP = 0.30
SEEK_TOGETHER = 0.15     # two keyboards can race a local round trip
SEEK_HISTORY = 2.0       # retain per-member progress for delayed packets
SEND_QUEUE = 2000
# Legacy room clients accept a 1 MiB snapshot. Reserve 128 KiB for 50
# member reports and playback metadata, and space for every "played" flag.
PLAYLIST_BYTES = 14 * MAX_LINE
SEND_BYTES = 4 * 1024 * 1024

log = logging.getLogger("yiqikan.server")


class Conn:
    """One TCP connection with its own send queue (slow readers get dropped)."""

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.queue = asyncio.Queue(maxsize=SEND_QUEUE)
        self.queued_bytes = 0
        self.member = None
        self.resume_key = None
        self.closed = False
        self.peer = writer.get_extra_info("peername")
        self.last_seen = now()
        self.hall = False
        self.live = False
        self.nitro = False
        self.ballot = False
        self.spire = False
        self.coop = False
        self.spotlight = False
        self.interactions = self.presence = self.pulse = self.episode_match = self.shield = False
        self.spoiler = self.party = self.countdown = False
        self.afterglow = self.chain = False
        self.art = False
        self._limit = RateLimit(30, 60)

    def send(self, msg):
        if self.closed:
            return
        data = msg if isinstance(msg, bytes) else encode(msg)
        if self.queue.full() or self.queued_bytes + len(data) > SEND_BYTES:
            log.warning("send queue full, dropping %s", self.peer)
            self.close()
            self.writer.close()
            return
        self.queue.put_nowait(data)
        self.queued_bytes += len(data)

    async def sender(self):
        try:
            while True:
                data = await self.queue.get()
                if data is None:
                    break
                self.queued_bytes -= len(data)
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
        return self._limit.allow(now())


class _ReservedOwner:
    """Keep a frozen activity seat without pinning sockets, writers or queued frames."""

    closed = True
    hall = art = nitro = False

    def __init__(self, member):
        self.member = member
        self.resume_key = member.conn.resume_key
        for key in ("ballot", "spire", "coop", "spotlight", "afterglow", "chain", "live"):
            setattr(self, key, getattr(member.conn, key, False))

    def send(self, msg):
        pass

    def close(self):
        pass


class Member:
    def __init__(self, conn, name, sid):
        self.conn = conn
        self.name = name
        self.sid = sid
        self.look = self.png = None
        self.wardrobe_rev = 0
        self.changes = RateLimit(4, 5)
        self.reads = RateLimit(12, 50)  # even a full room can join at once
        self.gestures = RateLimit(2, 3)
        self.pointers = RateLimit(16, 4)
        self.pointing = False
        self.holds = RateLimit(4, 3)
        self.ballots = RateLimit(2, 6)
        self.spires = RateLimit(4, 16)
        self.social = RateLimit(3, 10)
        self.focus = RateLimit(3, 8)
        self.last_pulse = self.last_dub = None
        self.spoilers = RateLimit(1, 3)
        self.party_starts = RateLimit(.3, 2)
        self.party_marks = RateLimit(4, 7)
        self.laser = RateLimit(20, 6)
        self.drawing = False
        self.wait_controls = RateLimit(2, 4)
        # Do not echo the sender's local series identifier or let another
        # contributor reuse the public one to extend their series.
        self.series_key = secrets.token_bytes(32) if getattr(conn, "episode_match", False) is True else None
        self.popcorn = None  # (expiry, passes), belongs to this seat only
        self.last_seek = None  # one public position, bound to this connection and revision
        self.room = None
        self.ready = False
        self.noslow = False
        self.report = None

    def clear_playback(self):
        self.drawing = False
        # Retire just the old movie's telemetry. Keep the member's preferences
        # and independent lobby/away state across switches and silent periods.
        r = self.report
        if r and (r["item"] or r["loading"] or r["missing"] or r.get("activity")):
            r.update(item=None, loading=None, missing=None, pos=None, file=None,
                     buffering=False, synced=False, paused=True)
            r.pop("activity", None)
            r.pop("lag_s", None)
            r.pop("shield", None)
            self.room.members_dirty = True

    def can_pulse(self):
        r = self.report or {}
        return (getattr(self.conn, "pulse", False) is True and not self.conn.closed
                and not r.get("view") and not r.get("missing"))

    def public(self):
        r = self.report or {}
        out = {
            "name": self.name, "look": self.look,
            "ready": self.ready,
            "item": r.get("item"),
            "loading": r.get("loading"),
            "missing": r.get("missing"),
            "file": r.get("file"),
            "paused": r.get("paused", True),
            "buffering": r.get("buffering", False),
            "synced": r.get("synced", False),
            "noslow": self.noslow, "view": r.get("view"),
        }
        if r.get("activity"):
            out["activity"] = r["activity"]
            if r.get("shield") is True:
                out["shield"] = True
            if "lag_s" in r:
                out["lag_s"] = r["lag_s"]
        return out


class Countdown:
    """One cancellable, server-owned launch for exactly one playback revision."""
    def __init__(self, member, t):
        self.member = member
        self.item, self.rev = member.room.current, member.room.rev
        self.id = secrets.token_hex(8)
        self.until = t + 3
        self.handle = None

    def message(self, clear=False):
        left = 0 if clear else max(0, min(3000, round((self.until - now()) * 1000)))
        return dict(t="countdown", item=self.item, rev=self.rev, id=self.id,
                    by=self.member.name, until=self.until, remaining_ms=left)

    def publish(self, clear=False):
        packet = encode(self.message(clear))
        for peer in self.member.room.members.values():
            if getattr(peer.conn, "countdown", False) is True and not peer.conn.closed:
                peer.conn.send(packet)


class SeekBurst:
    """Count the longest run of matching taps from a shared starting point."""

    def __init__(self, rev, delta, t):
        self.first = self.anchor = rev
        self.delta = delta
        self.at = self.last = t
        self.targets = {}

    def advances(self, member, seen, current, t):
        # Fresh actions after a pause start another 150 ms group, but preserve
        # per-member intent from before the pause for delayed packets.
        seen = min(current, max(seen, self.first))
        if t - self.at > SEEK_TOGETHER:
            self.at, self.anchor = t, current
        self.last = t
        target = max(self.targets.get(member, self.first), min(seen, self.anchor)) + 1
        self.targets[member] = target
        return target > current


class Nitro:
    """Temporary, unanimous rate overlay. Never write the owner's chosen rate."""
    LEASE = 1.8
    STEPS = 4

    def __init__(self):
        self.votes = {}
        self.turn = self.step = 0
        self.next_at = 0.0

    def clear(self):
        # Delayed heartbeats from a released key may not restart a new round.
        self.turn += 1
        self.votes.clear()
        self.step = 0

    @staticmethod
    def supported(room):
        return len(room.members) >= 2 and all(getattr(m.conn, "nitro", False) is True
                                              for m in room.members.values())

    @staticmethod
    def watching(room, member, t):
        r = member.report
        return (r and r["item"] == room.current and r["rev"] == room.rev
                and r["pos"] is not None and r["synced"] and not r["paused"] and not r["buffering"]
                and t - r["at"] <= REPORT_FRESH)

    def public(self, room):
        if not self.supported(room):
            return None
        return {"round": self.turn, "count": len(self.votes), "needed": len(room.members),
                "active": self.step > 0, "base": room.rate}

    def check(self, room, t):
        return all(exp > t and self.watching(room, member, t)
                   for member, exp in self.votes.items())


class Room:
    def __init__(self, name):
        self.name = name
        self.members = {}
        self.items = []
        self._last_index = 0
        self.current = None
        self.live = False
        self.legacy_offset = 0.0
        self.selected_by = None
        self.owner = None
        self.owner_until = 0.0
        self.control_mode = "free"
        self.rate = 1.0
        self.nitro = Nitro()
        self.ballot = Ballot()
        self.spire = Spire()
        self.coop = coop_map.CoopMap()
        self.spotlight = spotlight.Spotlight()
        self.afterglow = Afterglow()
        self.chain = Chain()
        self.ended = False
        self.burst = None
        self.trash = []
        self.next_id = 1
        self.plrev = 0
        self.paused = True
        self.pos = 0.0
        self.at = now()
        self.rev = 0
        self.selection_rev = 0
        self.by = None
        self.ref = None
        self.empty_since = None
        # Bound fan-out even when many people use the laser simultaneously.
        self.gestures = RateLimit(24, 50)
        self.pointers = RateLimit(60, 16)
        self.pulses = RateLimit(24, 50)
        self.lasers = RateLimit(72, 32)
        self.dubs = RateLimit(2, 3)
        self.spoilers = spoiler.Gate()
        self.party = party.Party()
        self.countdown = None
        self.countdown_starts = RateLimit(0.5, 3)
        self.auto_wait = room_interactions.AutoWait()
        self.pending_pulse = None
        self.streak = 0
        self.members_dirty = False

    def effective_rate(self):
        return self.rate + (2.0 - self.rate) * self.nitro.step / Nitro.STEPS

    def pos_now(self, t):
        if self.live:
            return 0.0  # different playback windows have different PTS origins
        return self.pos if self.paused else self.pos + (t - self.at) * self.effective_rate()

    def state_msg(self, t, cause):
        return {"t": "state", "rev": self.rev, "paused": self.paused,
                "ended": self.ended, "pos": round(self.pos_now(t), 3), "at": t, "by": self.by,
                "cause": cause, "ref": self.ref, "rate": 1.0 if self.live else self.effective_rate(),
                "live": self.live, "nitro": self.nitro.public(self)}

    def playlist_msg(self, by, cause):
        return {"t": "playlist", "items": self.items, "current": self.current,
                "plrev": self.plrev, "by": by, "cause": cause}

    @staticmethod
    def fits(items):
        # Small playlists are already bounded by the per-field limits.
        return len(items) <= 64 or len(encode(items)) + 14 * len(items) <= PLAYLIST_BYTES

    def recycle(self, indices):
        # A slot includes hidden items. Even if several people undo deletes
        # in different orders, each entry returns to its own place.
        hidden = {i for i, _ in self.trash}
        slots = [i for i in range(len(self.items) + len(hidden)) if i not in hidden]
        self.trash[:0] = [(slots[i], self.items[i]) for i in indices]
        if len(self.trash) > MAX_ITEMS:
            self.forget(self.trash[MAX_ITEMS:])

    def forget(self, entries):
        gaps = sorted(i for i, _ in entries)
        removed = set(gaps)
        self.trash = [(i - bisect_left(gaps, i), it) for i, it in self.trash if i not in removed]

    def trash_msg(self):
        # Retain the media source only on the server, never rebroadcast deleted links.
        items = []
        for _, original in self.trash:
            label = original.get("title") or ("在线视频" if original["kind"] == "url" else item_label(original))
            items.append({"id": original["id"], "kind": original["kind"], "label": label[:80]})
        return {"t": "trash", "items": items}

    def policy(self):
        policy = {"owner": self.owner.name if self.owner else None, "control_mode": self.control_mode}
        if self.owner_until:
            policy["owner_reconnecting"] = True
        return policy

    def members_msg(self, event=None):
        return {"t": "members", "members": [m.public() for m in self.members.values()],
                "event": event, "nitro": self.nitro.public(self), **self.policy()}

    def snapshot(self, t):
        return {"t": "room", "room": self.name, "hall": True, "art": True, **self.policy(),
                "members": [m.public() for m in self.members.values()],
                "items": self.items, "current": self.current, "plrev": self.plrev,
                "state": self.state_msg(t, "snapshot")}

    def find(self, item_id):
        # Reports from all viewers usually name the same film. A move, undo
        # or removal can invalidate the hint, so always verify the ID.
        i = self._last_index
        if i < len(self.items) and self.items[i]["id"] == item_id:
            return i
        for i, it in enumerate(self.items):
            if it["id"] == item_id:
                self._last_index = i
                return i
        return -1


class Server:
    def __init__(self, password="", motd="", empty_room_ttl=1800, *, max_rooms=MAX_ROOMS):
        if type(max_rooms) is not int or max_rooms < 1:
            raise ValueError("invalid room limit")
        self.max_rooms = max_rooms
        self.owner_grace = 0  # Only the standalone TLS listener opts in.
        self.password = password or ""
        self.motd = motd or ""
        self.empty_room_ttl = empty_room_ttl
        self.rooms = {}
        self.conns = set()
        self._srv = None
        self._tick = None
        self._costumes = set()
        self._verifiers = asyncio.Semaphore(2)
        self._handlers = {
            "ping": self._on_ping, "report": self._on_report, "ready": self._on_ready,
            "ballot": self._on_ballot, "spire": self._on_spire,
            "coop": self._on_coop,
            "spotlight": self._on_spotlight,
            "pulse": self._on_pulse,
            "laser": self._on_interaction,
            "dub": self._on_interaction,
            "spoiler": self._on_spoiler,
            "countdown": self._on_countdown,
            "intermission": self._on_party,
            "bingo": self._on_party,
            "auto_wait": self._on_auto_wait,
            "afterglow": self._on_social, "chain": self._on_social,
            "nitro": self._on_nitro, "policy": self._on_policy, "trash": self._on_trash,
            "act": self._on_act, "look": self._on_look,
            "hall_sub": self._on_hall_sub, "art_get": self._on_art_get,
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
        for room in list(self.rooms.values()):
            self._cancel_countdown(room)
            if room.owner_until:
                self._leave(room.owner.conn)
        for task in tuple(self._costumes):
            task.cancel()
        if self._costumes:
            await asyncio.gather(*self._costumes, return_exceptions=True)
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
            continuity = {"owner_grace": self.owner_grace} if self.owner_grace else {}
            conn.send({"t": "welcome", "v": PROTO_VERSION, **continuity, "ballot": True, "spire": True, "nitro": True,
                       "afterglow": True, "chain": True, "coop": True, "spotlight": True,
                       "presence": True, "pulse": True, "episode_match": True, "interactions": True, "shield": True,
                       "spoiler": True, "party": True, "countdown": True,
                       "hall": True, "art": True, "live": True, "server": "yiqikan-server/" + APP_VERSION,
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
                if not conn.allow() and not (conn.resume_key and line == b'{"t":"leave"}\n'):
                    continue
                try:
                    msg = decode(line)
                except ValueError:
                    continue
                if msg["t"] == "leave" and conn.resume_key:
                    self._leave(conn)
                    break
                handler = self._handlers.get(msg["t"])
                if msg["t"] == "coop" and len(line) > (1536 if msg.get("op") in map_signals.OPS else 8192):
                    continue
                if msg["t"] == "spotlight" and len(line) > 1536:
                    continue
                if msg["t"] in ("pulse", "auto_wait", "countdown") and len(line) > 256:
                    continue
                if msg["t"] in ("dub", "laser", "spoiler") and len(line) > (512 if msg["t"] == "dub" else 1024):
                    continue
                if msg["t"] in ("intermission", "bingo") and len(line) > 2048:
                    continue
                if handler and conn.member is not None:
                    try:
                        handler(conn.member, msg)
                    except Exception:
                        log.exception("handler %s failed", msg["t"])
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            pass
        finally:
            self._connection_lost(conn)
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
        key = msg.get("resume_key")
        if self.owner_grace and sid and isinstance(key, str) and len(key) == 64 and all(
                c in "0123456789abcdef" for c in key):
            conn.resume_key = key
        conn.hall = msg.get("hall") is True
        conn.live = msg.get("live") is True
        conn.nitro = msg.get("nitro") is True
        conn.ballot = msg.get("ballot") is True and bool(sid)
        conn.spire = msg.get("spire") is True and bool(sid)
        conn.coop = msg.get("coop") is True and bool(sid)
        conn.spotlight = msg.get("spotlight") is True and bool(sid)
        conn.presence = msg.get("presence") is True and bool(sid)
        conn.shield = conn.presence and msg.get("shield") is True
        conn.pulse = msg.get("pulse") is True and bool(sid)
        conn.spoiler = msg.get("spoiler") is True and bool(sid)
        conn.party = msg.get("party") is True and bool(sid)
        conn.countdown = msg.get("countdown") is True and bool(sid)
        conn.interactions = msg.get("interactions") is True and bool(sid)
        conn.episode_match = msg.get("episode_match") is True and bool(sid)
        conn.afterglow = msg.get("afterglow") is True and bool(sid)
        conn.chain = msg.get("chain") is True and bool(sid)
        conn.art = msg.get("art") is True
        return self._join(conn, name, room, sid)

    def _room_available(self):
        if len(self.rooms) >= self.max_rooms:
            self._cleanup_rooms(force=True)
        return len(self.rooms) < self.max_rooms

    def _join(self, conn, name, room_name, sid):
        room = self.rooms.get(room_name)
        if room is None:
            if not self._room_available():
                self._error(conn, "too_many_rooms", "服务器房间数已满")
                return False
            room = Room(room_name)
            self.rooms[room_name] = room
        self._expire_owner(room, now())
        event = {"kind": "join", "name": name}
        old = room.members.get(name)
        if self.owner_grace and sid:
            # A stale connection can still be in members before EOF arrives.
            # Never let legacy negotiation bypass the binding for a protected SID.
            for peer in room.members.values():
                expected = getattr(peer.conn, "resume_key", None)
                if peer.sid == sid and expected and (peer is not old or not hmac.compare_digest(
                        expected, getattr(conn, "resume_key", None) or "")):
                    self._error(conn, "seat_reserved", "原会话仍在使用，请稍后重试")
                    return False
        if old is not None and sid and old.sid == sid:
            # same companion reconnecting: replace the stale connection quietly
            self._cancel_countdown(room, old)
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
        if room.owner is None or (old is room.owner and event is None):
            room.owner = m
            room.owner_until = 0.0
            if room.ballot.phase != "idle" and getattr(conn, "ballot", False) is not True:
                room.ballot.reset()
                self._publish_ballot(room)
            if room.spire.phase != "idle" and getattr(conn, "spire", False) is not True:
                room.spire.reset()
                self._publish_spire(room)
            if room.coop.phase != "idle" and getattr(conn, "coop", False) is not True:
                room.coop.reset()
                self._publish_social(room, "coop", conn)
        if old is not None and event is None and old is room.selected_by:
            room.selected_by = m
        t = now()
        # Restore the base clock before the newcomer sees the first snapshot.
        # This includes SID replacement when the old socket never sent key-up.
        self._stop_nitro(room, t)
        if old is not None and event is None:
            room.auto_wait.forget(old)
            if getattr(conn, "party", False) is not True:
                self._leave_party(room, old)
        if room.owner is m and room.auto_wait.enabled and getattr(conn, "interactions", False) is not True:
            self._set_wait(room, False, t)
        room.members[name] = m
        room.empty_since = None
        if old is not None and event is None:
            # A reconnect with a legacy client cannot retain a seat needing
            # optional controls. Other reconnects keep the same frozen seat.
            self._social_departure(room, old, m is room.owner, conn)
        self._refresh_coop(room, conn)
        if (not getattr(room.owner.conn, "spotlight", False)
                and (room.spotlight.phase != "idle" or room.spotlight.tail is not None)):
            room.spotlight.reset(clear_order=True)
            self._publish_social(room, "spotlight", conn)
        elif room.spotlight.refresh(room):
            self._publish_social(room, "spotlight", conn)
        conn.send({"t": "joined", "name": name, "room": room.name})
        snapshot = room.snapshot(t)
        if getattr(conn, "presence", False) is not True:
            snapshot = self._without_presence(snapshot)
        elif not conn.shield:
            snapshot = self._without_presence(snapshot, keep_activity=True)
        for key in ("presence", "pulse", "episode_match", "shield", "spoiler", "party", "countdown"):
            if getattr(conn, key, False) is True:
                snapshot[key] = True
        if getattr(conn, "interactions", False) is True:
            snapshot["interactions"] = True
            snapshot["auto_wait"] = room.auto_wait.public(t)
        snapshot["seek_undo"] = True
        if getattr(conn, "ballot", False) is True:
            snapshot["ballot"] = room.ballot.state(m)
        if getattr(conn, "spire", False) is True:
            snapshot["spire"] = room.spire.state(m)
        for key in ("afterglow", "chain", "coop", "spotlight"):
            if getattr(conn, key, False) is True:
                snapshot[key] = getattr(room, key).state(m)
        if room.live and getattr(conn, "live", False) is not True:
            snapshot["state"]["pos"] = room.legacy_offset
        # A nearly full playlist plus 50 long end cards can exceed the
        # original 1 MiB room frame. Only negotiated activities can spill
        # into immediately following frames; the basic room always goes first.
        pending = []
        if len(room.items) > 64 and any(k in snapshot for k in ("chain", "afterglow", "coop", "spotlight")):
            data = encode(snapshot)
            if len(data) > 16 * MAX_LINE:
                for key in ("afterglow", "chain", "coop", "spotlight"):
                    if key in snapshot:
                        pending.append({"t": key, key: snapshot[key]})
                        snapshot[key] = True
            else:
                snapshot = data
        conn.send(snapshot)
        for update in pending:
            conn.send(update)
        if room.trash:
            conn.send(room.trash_msg())
        self._broadcast(room, room.members_msg(event))
        if room.countdown and getattr(conn, "countdown", False) is True:
            conn.send(room.countdown.message())
        # Keep the optional card separate from the bounded initial room frame.
        if party.subscribed(m) and (room.party.game or room.party.rest):
            self._publish_party(room, now())
        log.info("%s joined room %s from %s", name, room.name, conn.peer)
        return True

    def _connection_lost(self, conn):
        member = conn.member
        if (not self.owner_grace or not conn.resume_key or member is None
                or member.room.owner is not member or getattr(self, "stopping", False)):
            self._leave(conn)
            return
        room = member.room
        t = now()
        room.owner_until = t + self.owner_grace
        conn.member = None
        self._cancel_countdown(room, member)
        room.auto_wait.forget(member)
        member.conn = _ReservedOwner(member)
        self._leave_party(room, member)
        member.ready = member.pointing = False
        member.report = member.popcorn = member.last_seek = None
        self._stop_nitro(room, t)
        self._broadcast(room, room.members_msg())

    def _expire_owner(self, room, t):
        if room.owner_until and t >= room.owner_until:
            self._leave(room.owner.conn)

    def _leave(self, conn):
        m = conn.member
        if m is None:
            return
        conn.member = None
        room = m.room
        if room.members.get(m.name) is m:
            self._cancel_countdown(room, m)
            del room.members[m.name]
            room.auto_wait.forget(m)
            self._leave_party(room, m)
            if room.owner is m and room.auto_wait.enabled:
                self._set_wait(room, False, now())
            self._stop_nitro(room, now())
            if room.selected_by is m:
                room.selected_by = None
            self._social_departure(room, m, room.owner is m)
            if room.owner is m:
                room.owner_until = 0.0
                room.owner = next(iter(room.members.values()), None)
                if room.ballot.phase != "idle":
                    # A replacement owner must not inherit the power to
                    # disclose the previous host's anonymous nominations.
                    room.ballot.reset()
                    self._publish_ballot(room)
                if room.spire.phase != "idle":
                    room.spire.reset()
                    self._publish_spire(room)
                if room.coop.phase != "idle":
                    room.coop.reset()
                    self._publish_social(room, "coop")
                if room.spotlight.phase != "idle" or room.spotlight.tail is not None:
                    room.spotlight.reset(clear_order=True)
                    self._publish_social(room, "spotlight")
                if room.owner is None:
                    room.control_mode = "free"
            else:
                self._refresh_coop(room)
                if room.spotlight.refresh(room):
                    self._publish_social(room, "spotlight")
            log.info("%s left room %s", m.name, room.name)
            if room.members:
                self._broadcast(room, room.members_msg({"kind": "leave", "name": m.name}))
            else:
                room.empty_since = now()

    @staticmethod
    def _without_presence(packet, *, keep_activity=False):
        """Strip optional fields without mutating a shared member snapshot."""
        basic = []
        for row in packet["members"]:
            if "activity" in row:
                row = row.copy()
                row.pop("shield", None)
                if not keep_activity:
                    row.pop("activity")
                    row.pop("lag_s", None)
            basic.append(row)
        return dict(packet, members=basic)

    def _broadcast(self, room, msg, *, exclude=None):
        if room.members:
            # All connections queue the same immutable bytes, even for a full
            # list. A subsequent mutation cannot change an earlier revision.
            data = encode(msg)
            has_activity = msg.get("t") == "members" and any("activity" in p for p in msg["members"])
            has_shield = has_activity and any("shield" in p for p in msg["members"])
            basic = presence = None
            for m in list(room.members.values()):
                if m.conn is exclude:
                    continue
                if has_activity and getattr(m.conn, "presence", False) is not True:
                    if basic is None:
                        basic = encode(self._without_presence(msg))
                    m.conn.send(basic)
                elif has_shield and getattr(m.conn, "shield", False) is not True:
                    if presence is None:
                        presence = encode(self._without_presence(msg, keep_activity=True))
                    m.conn.send(presence)
                elif room.live and msg.get("t") in ("state", "sync") and getattr(m.conn, "live", False) is not True:
                    legacy = self._legacy_live_state(m, msg)
                    if legacy is not None:
                        m.conn.send(encode(legacy))
                else:
                    m.conn.send(data)

    @staticmethod
    def _legacy_live_state(m, msg):
        # Old players need regular sync packets for the laser pointer. A
        # shared time would seek them to another viewer's unrelated origin.
        # Echo only this connection's own fresh clock, never another user's.
        if msg.get("cause") == "live":
            return None
        room, r = m.room, m.report
        if r and r["item"] == room.current and r["pos"] is not None:
            age = max(0, msg["at"] - r["at"])
            if msg["t"] == "sync" and (age > 2 or r["rev"] != room.rev or r["buffering"]):
                return None
            pos = r["pos"]
            if not r["paused"] and not r["buffering"]:
                pos += min(REPORT_FRESH, age)
        elif msg["t"] == "sync" and not (r and r["view"] in ("waiting", "away")):
            return None  # no position during a load, never seek back to zero
        else:
            pos = room.legacy_offset
        return dict(msg, pos=round(pos, 3))

    # -------------------------------------------------------------- handlers
    def _on_ping(self, m, msg):
        m.conn.send({"t": "pong", "c": msg.get("c"), "s": now()})

    def _on_report(self, m, msg):
        t = now()
        room = m.room
        # Reports queued during a network stall already aged in transit.
        # Before the clock offset is known, receipt time is our only sample.
        at = as_number(msg.get("at"))
        at = t if at is None else min(t, at)
        rev = as_int(msg.get("rev"))
        if t - at > REPORT_FRESH or (rev is not None and rev < room.selection_rev):
            return
        item = as_int(msg.get("item"))
        loading, missing = as_int(msg.get("loading")), as_int(msg.get("missing"))
        if loading is not None and not 0 < loading < 2**53:
            loading = None
        if missing is not None and not 0 < missing < 2**53:
            missing = None
        view = msg.get("view") if msg.get("view") in ("waiting", "catching_up", "away") else None
        # Older clients can still report their preceding media while switching.
        # Keep identifying data out of both server state and member broadcasts.
        idx = (room.find(item) if item is not None and item == room.current and view is None
               and loading is None and missing is None else -1)
        active = idx >= 0
        # A trusted controller's demuxer can identify a rolling playlist
        # after loading. Never infer this from a missing duration alone.
        if (active and rev == room.rev and msg.get("live") is True
                and getattr(m.conn, "live", False) is True and room.items[idx]["kind"] == "url"
                and (room.owner is m or room.control_mode == "free" and room.selected_by is m)):
            offset = as_pos(msg.get("live_offset"))
            if not room.legacy_offset and offset is not None and .5 < offset <= 120:
                room.legacy_offset = round(offset, 3)
            if not room.live:
                if room.auto_wait.revision == room.rev:
                    room.paused = False
                room.auto_wait.cancel(t)
                self._publish_wait(room, t)
                self._cancel_countdown(room)
                room.live = True
                room.nitro.clear()
                room.ended, room.burst, room.ref = False, None, None
                room.pos, room.at = 0.0, t
                room.rev += 1
                self._broadcast(room, room.state_msg(t, "live"))
        f = msg.get("file")
        file_info = None
        if active and isinstance(f, dict):
            file_info = {"name": report_label(room.items[idx])[:MAX_FILENAME]}
            size = as_int(f.get("size"))
            if not room.live and size is not None and 0 <= size < 2 ** 53:
                file_info["size"] = size
            dur = as_pos(f.get("dur"))
            if not room.live and dur is not None:
                file_info["dur"] = round(dur, 3)
        buffering = active and msg.get("buffering") is True
        r = {
            "pos": as_pos(msg.get("pos")) if active else None,
            "auto_next": msg.get("auto_next") is True,
            "repeat": msg.get("repeat") if msg.get("repeat") in ("single", "all") else None,
            "paused": not active or bool(msg.get("paused", True)),
            "buffering": buffering,
            "synced": active and not buffering and bool(msg.get("synced")),
            "rev": rev,
            "item": item if active else None,
            "loading": loading if loading == room.current else None,
            "missing": missing if missing == room.current else None,
            "view": view,
            "file": file_info,
            "at": at,
        }
        old = m.public()
        # Use the same current-item and freshness checks as the playback
        # clock. Never publish a peer-provided status, path or private PTS.
        if getattr(m.conn, "presence", False) is True:
            if r["missing"]:
                r["activity"] = "missing"
            elif r["loading"]:
                r["activity"] = "loading"
            elif active:
                r["activity"] = ("buffering" if buffering else
                                 "paused" if r["paused"] and not room.paused else "ready")
                if (getattr(m.conn, "shield", False) is True and msg.get("shield") is True
                        and rev == room.rev):
                    r["shield"] = True
            elif (view == "away" and not room.live and room.current is not None
                  and rev == room.rev and msg.get("item") is None):
                lag = as_int(msg.get("lag_s"))
                if lag is not None and abs(lag) <= 86400:
                    r.update(activity="rewinding", lag_s=lag)
        if (room.auto_wait.enabled and m.report and m.report.get("rev") == room.rev
                and rev != room.rev and m in room.auto_wait.blockers):
            return
        m.report = r
        if room.countdown and room.countdown.member is m and not self._can_countdown(m, t):
            self._cancel_countdown(room)
        if (view or r["missing"]) and room.pending_pulse and room.pending_pulse[0] == m.name:
            room.pending_pulse = None  # leaving follow mode does not reset the rate limit
        if m in room.nitro.votes and not room.nitro.watching(room, m, t):
            self._stop_nitro(room, t)
        m.noslow = bool(msg.get("noslow", False))
        room.auto_wait.observe(m, t)
        if m.public() != old:
            m.room.members_dirty = True
        if msg.get("ended") is True:
            self._finish(m, t)

    def _finish(self, m, t):
        """Only finish an active, matching revision at the end of its clock.
        A spectator's own EOF, a stale EOF and a second viewer's EOF are inert."""
        room, r = m.room, m.report
        if (room.live or room.paused or room.current is None or r["item"] != room.current
                or r["rev"] != room.rev or r["view"] or r["buffering"]):
            return
        owner = room.owner.report or {}
        # While the owner watches, their length/EOF wins. If they are in the
        # lobby or watching privately, a follower can confirm the natural end.
        if m is not room.owner and owner.get("item") == room.current and t - owner["at"] <= REPORT_FRESH:
            return
        length = (r["file"] or {}).get("dur") or r["pos"]
        if (not length or room.pos_now(t) < length - 0.35
                or r["pos"] is not None and r["pos"] < length - 0.5):
            return
        if room.afterglow.start(room, automatic=True):
            self._publish_social(room, "afterglow")
        # Keep EOF visible for the host's route decision. Preserve the owner's
        # policy for the next film, even if a follower confirmed this ending.
        auto_next = (owner.get("auto_next") and room.spire.phase not in ("choosing", "watching")
                     and room.coop.phase not in coop_map.ACTIVE)
        poll = room.spotlight
        if auto_next and (poll.phase == "open" or poll.phase == "decided" and t < poll.until):
            # A real EOF has occurred. Only this exact selection may later autoplay.
            poll.eof = (room.current, room.selection_rev, owner.get("repeat"))
            auto_next = False
        if auto_next and not poll.pending and owner.get("repeat") == "single":
            room.pos = 0.0
            cause = "seek"
        elif auto_next and (poll.has_next(room) or owner.get("repeat") == "all"):
            self._step(room.owner, {"from": room.current, "autoplay": True,
                                    "loop": owner.get("repeat") == "all"}, 1)
            return
        else:
            room.pos, room.paused, room.ended = length, True, True
            cause = "pause"
        room.nitro.clear()
        room.at, room.by, room.burst = t, None, None
        room.rev += 1
        self._broadcast(room, room.state_msg(t, cause))

    def _on_ready(self, m, msg):
        ready = bool(msg.get("ready"))
        if ready == m.ready:
            return
        m.ready = ready
        self._broadcast(m.room, m.room.members_msg({"kind": "ready", "name": m.name, "ready": ready}))

    def _on_pulse(self, m, msg):
        """A seat can contribute once per pair. Only send short-lived, bounded events."""
        room = m.room
        kind, strength = msg.get("kind"), as_int(msg.get("strength", 1))
        if (not m.can_pulse() or room.members.get(m.name) is not m
                or set(msg) - {"t", "item", "kind", "strength"} or "item" not in msg
                or kind not in ("tap", "hold") or strength not in (1, 2, 3)
                or msg["item"] != room.current or (room.current is not None and as_int(msg["item"]) is None)):
            return
        t = now()
        if (m.last_pulse is not None and t - m.last_pulse < PULSE_GAP) or not room.pulses.allow(t):
            return
        event = dict(t="pulse", item=room.current, by=m.name, kind=kind, strength=strength, resonance=False)
        if room.current is not None and not room.live:
            event["pos"] = round(room.pos_now(t), 3)
        # Bind the pending press to this seat, not a reused display name.
        # No socket or member reference is retained after a leave.
        if room.pending_pulse:
            name, at, rev = room.pending_pulse
            peer = room.members.get(name)
            if (peer and peer.sid != m.sid and peer.last_pulse == at and peer.can_pulse()
                    and rev == room.rev and t - at < PULSE_WINDOW):
                room.streak = min(1000000, room.streak + 1)
                event.update(resonance=True, peers=[name, m.name], streak=room.streak)
        m.last_pulse = t
        room.pending_pulse = None if event["resonance"] else (m.name, t, room.rev)
        data = encode(event)
        for peer in room.members.values():
            conn = peer.conn
            if (getattr(conn, "pulse", False) is True and not conn.closed
                    and conn.queued_bytes < MAX_LINE and conn.queue.qsize() < 32):
                conn.send(data)

    @staticmethod
    def _interacting(m):
        return getattr(m.conn, "interactions", False) is True and not m.conn.closed

    @staticmethod
    def _same_scene(room, msg):
        return ("item" in msg and msg["item"] == room.current and type(msg["item"]) is type(room.current)
                and as_int(msg.get("rev")) == room.rev)

    def _on_interaction(self, m, msg):
        room, kind = m.room, msg["t"]
        if (not self._interacting(m) or room.members.get(m.name) is not m
                or room.current is None or not self._same_scene(room, msg)):
            return
        t = now()
        event = room_interactions.gesture(kind, {k: v for k, v in msg.items() if k not in ("t", "item", "rev")})
        if not event:
            return
        end = event.get("op") == "end"
        r = m.report or {}
        if end:
            if not m.drawing:
                return
            m.drawing = False  # One free release per accepted stroke, even when the bucket is empty.
        elif (r.get("view") or r.get("missing") or r.get("loading")
              or r.get("item") not in (None, room.current)):
            return
        elif kind == "laser":
            if not m.laser.allow(t) or not room.lasers.allow(t):
                return
            m.drawing = True
        else:
            if (m.last_dub is not None and t - m.last_dub < 3) or not room.dubs.allow(t):
                return
            m.last_dub = t
        data = encode(dict(event, t=kind, item=room.current, rev=room.rev, by=m.name))
        for peer in room.members.values():
            conn = peer.conn
            if self._interacting(peer) and conn.queued_bytes < MAX_LINE and conn.queue.qsize() < 32:
                conn.send(data)

    @staticmethod
    def _can_countdown(m, t):
        room, r = m.room, m.report
        return (room.paused and not room.live and not room.ended and not room.party.rest
                and room.auto_wait.revision is None and room.current is not None
                and room.members.get(m.name) is m and not m.conn.closed
                and (room.owner is m or room.control_mode == "free")
                and r and r["item"] == room.current and r["rev"] == room.rev
                and r["paused"] and not r["buffering"] and not r["view"]
                and r["pos"] is not None and t - r["at"] <= REPORT_FRESH)

    @staticmethod
    def _cancel_countdown(room, member=None):
        launch = room.countdown
        if launch and (member is None or launch.member is member):
            room.countdown = None
            launch.handle.cancel()
            launch.publish(clear=True)

    def _finish_countdown(self, launch):
        m = launch.member
        room, t = m.room, now()
        if room.countdown is not launch:
            return
        if launch.until > t:  # Event loops can fire one clock tick early.
            launch.handle = asyncio.get_running_loop().call_later(launch.until - t, self._finish_countdown, launch)
            return
        self._cancel_countdown(room)
        if (launch.item == room.current and launch.rev == room.rev
                and self._can_countdown(m, t) and t - launch.until <= 1):
            # Same clock, played flag and broadcast path as a manual play.
            self._on_ctl(m, dict(op="play", item=room.current, rev=room.rev, pos=room.pos))

    def _on_countdown(self, m, msg):
        room = m.room
        if (getattr(m.conn, "countdown", False) is not True or m.conn.closed
                or room.members.get(m.name) is not m or not self._allow(m)):
            return
        if room.current is None or not self._same_scene(room, msg):
            return self._error(m.conn, "stale_item", "房间进度已变化，请重新操作")
        data = {k: v for k, v in msg.items() if k not in ("t", "item", "rev")}
        if not party.valid_command("countdown", data):
            return
        if data["op"] == "cancel":
            if room.countdown and room.countdown.id == data["id"]:
                self._cancel_countdown(room)
            return
        t = now()
        if room.countdown or not self._can_countdown(m, t):
            return self._error(m.conn, "not_ready", "请在影片就绪并暂停后倒数开演")
        if not room.countdown_starts.allow(t):
            return self._error(m.conn, "rate_limit", "稍等一下再倒数")
        launch = Countdown(m, t)
        launch.handle = asyncio.get_running_loop().call_later(3, self._finish_countdown, launch)
        room.countdown = launch
        launch.publish()

    def _on_auto_wait(self, m, msg):
        room = m.room
        if (not self._interacting(m) or room.members.get(m.name) is not m
                or not self._same_scene(room, msg) or not self._allow(m, owner_only=True)):
            return
        payload = {k: v for k, v in msg.items() if k not in ("t", "item", "rev")}
        t = now()
        if not room_interactions.wait_command(payload) or not m.wait_controls.allow(t):
            return
        if payload["op"] == "resume":
            self._tick_wait(room, t, resume=True)
        elif not room.live or not payload["enabled"]:
            self._set_wait(room, payload["enabled"], t)

    def _set_wait(self, room, enabled, t):
        wait = room.auto_wait
        if wait.enabled != enabled:
            wait.enabled = enabled
            self._tick_wait(room, t, resume=not enabled)
            if not enabled:
                wait.cancel(t)
                wait.latched.clear()

    def _tick_wait(self, room, t, resume=False):
        cause = room.auto_wait.tick(room, t, resume)
        if cause:
            room.nitro.clear()
            room.at, room.by, room.ref, room.burst = t, None, None, None
            room.rev += 1
            room.members_dirty = True
            self._broadcast(room, room.state_msg(t, cause))
        self._publish_wait(room, t)

    def _publish_wait(self, room, t):
        state = room.auto_wait.dirty(t)
        if state:
            packet = encode(dict(t="auto_wait", auto_wait=state))
            for peer in room.members.values():
                if self._interacting(peer):
                    peer.conn.send(packet)

    def _allow(self, m, owner_only=False):
        if m.room.owner is m or not owner_only and m.room.control_mode == "free":
            return True
        self._error(m.conn, "forbidden", "此操作仅限房主")
        return False

    def _on_policy(self, m, msg):
        if not self._allow(m, owner_only=True) or msg.get("mode") not in ("free", "host"):
            return
        if m.room.control_mode != msg["mode"]:
            self._cancel_countdown(m.room)
            self._stop_nitro(m.room, now())
        m.room.control_mode = msg["mode"]
        self._broadcast(m.room, m.room.members_msg({"kind": "policy", "name": m.name}))

    def _stop_nitro(self, room, t):
        nitro = room.nitro
        active = nitro.step > 0
        if active:
            room.pos, room.at = room.pos_now(t), t
        if nitro.votes:
            room.members_dirty = True
        nitro.clear()
        if active:
            self._broadcast(room, room.state_msg(t, "nitro"))

    def _on_nitro(self, m, msg):
        room = m.room
        nitro = room.nitro
        if (not getattr(m.conn, "nitro", False) or type(msg.get("held")) is not bool
                or as_int(msg.get("item")) != room.current or as_int(msg.get("round")) != nitro.turn
                or as_int(msg.get("rev")) != room.rev):
            return
        t = now()
        if not msg["held"]:
            if m in nitro.votes:
                self._stop_nitro(room, t)
            return
        # This is consent for one member only, including under host-only
        # controls. A guest cannot accelerate without the owner's held vote.
        at = as_number(msg.get("at"))
        if (room.current is None or room.live or room.paused or room.ended or room.rate >= 2
                or at is None or not -1 <= t - at < Nitro.LEASE or not m.holds.allow(t)
                or not nitro.supported(room) or not nitro.watching(room, m, t)):
            return
        if not nitro.check(room, t):
            self._stop_nitro(room, t)
            return
        if m not in nitro.votes:
            room.members_dirty = True
        nitro.votes[m] = min(t, at) + Nitro.LEASE
        if len(nitro.votes) == len(room.members) and not nitro.step:
            self._advance_nitro(room, t)

    def _advance_nitro(self, room, t):
        nitro = room.nitro
        if not nitro.check(room, t):
            self._stop_nitro(room, t)
        elif (len(nitro.votes) == len(room.members) and nitro.step < Nitro.STEPS
              and (not nitro.step or t >= nitro.next_at)):
            # Integrate the previous rate first. Steps don't invalidate
            # reports or race with a controller's in-flight seek.
            room.pos, room.at = room.pos_now(t), t
            nitro.step += 1
            nitro.next_at = t + 0.2
            self._broadcast(room, room.state_msg(t, "nitro"))

    def _on_ctl(self, m, msg):
        if not self._allow(m):
            return
        room = m.room
        # Older clients omit item/rev. A delayed action from the previous
        # film must never seek, play or pause its successor.
        if room.current is None or ("item" in msg and as_int(msg["item"]) != room.current):
            return
        # Undo preserves the row id. Commands from the old playback must
        # still be ignored if that same row is selected again.
        base = as_int(msg.get("rev"))
        if base is not None and base < room.selection_rev:
            return
        op = msg.get("op")
        pos = as_pos(msg.get("pos"))
        undo = op == "undo_seek"
        if op not in ("pause", "play", "seek", "rate", "undo_seek") or pos is None:
            return
        if room.live:
            if op not in ("play", "pause"):
                return self._error(m.conn, "live_control", "直播不支持跳转和倍速，请使用回到最新")
            pos = 0.0
        t = now()
        if undo:
            # Only restore the previous public clock stored here. A delayed
            # undo must not override an intervening command from a friend.
            saved = m.last_seek
            if (not saved or saved[0] != base or room.rev != base or t >= saved[1]
                    or as_int(msg.get("item")) != room.current or "delta" in msg):
                return self._error(m.conn, "stale_seek", "房间进度已变化或撤回已过期")
            op, pos = "seek", saved[2]
            m.last_seek = None
            room.burst = None
        elif op == "seek" and "delta" in msg:
            # A low-latency client can receive a revision between two taps.
            # Track the target revision of each member instead of resetting
            # everyone's count whenever one acknowledgement arrives.
            delta = msg["delta"]
            if type(delta) not in (int, float) or not -1e7 <= delta <= 1e7:
                return
            if base is not None:
                burst = room.burst
                if not burst or burst.delta != delta or t - burst.last > SEEK_HISTORY:
                    burst = room.burst = SeekBurst(room.rev, delta, t)
                if not burst.advances(m.name, base, room.rev, t):
                    m.conn.send(room.state_msg(t, "snapshot"))
                    return
            pos = min(1e7, max(0.0, room.pos_now(t) + delta))
            duration = as_pos(msg.get("duration"))
            if duration:
                pos = min(duration, pos)
        else:
            room.burst = None
            if op != "seek" and ("rev" in msg or op == "rate"):
                pos = room.pos_now(t)
        if op == "rate":
            rate = as_pos(msg.get("rate"))
            if rate is None or not 0.25 <= rate <= 2:
                return
            room.rate = rate
        elif op == "pause":
            room.paused = True
        elif op == "play":
            if room.ended:
                pos = 0.0
            room.paused = False
            if room.party.rest:
                room.party.rest = None
                self._publish_party(room, t)
            index = room.find(room.current)
            if index >= 0 and not room.items[index].get("played"):
                room.items[index]["played"] = True
                self._publish_playlist(room, m.name, "played", False)
        self._cancel_countdown(room)
        if op == "seek" and not undo:
            m.last_seek = (room.rev + 1, t + 10, room.pos_now(t))
        if op in ("seek", "play"):
            room.ended = False
        room.nitro.clear()
        room.pos = pos
        room.at = t
        room.rev += 1
        room.by = m.name
        room.ref = None
        self._broadcast(room, room.state_msg(t, op))
        room.auto_wait.cancel(t)
        self._publish_wait(room, t)

    def _on_look(self, m, msg):
        if not m.conn.hall or "look" not in msg:
            return
        look = hall_look(msg["look"])
        if look is None and msg["look"] is not None:
            return
        key = (look or {}).get("art")
        if not key:
            self._wear(m, look)
            return
        if not m.conn.art:
            return
        if key == (m.look or {}).get("art") and m.png:
            self._wear(m, look, m.png)
            return
        png = msg.get("png")
        if (not isinstance(png, str) or len(self._costumes) >= 100
                or not m.changes.allow(now())):
            return
        # Never block a play/pause packet on an image decoder. A later
        # change, disconnect or opt-out always wins, even on the same TCP link.
        m.wardrobe_rev += 1
        task = asyncio.ensure_future(self._verify_look(m, m.wardrobe_rev, look, png))
        self._costumes.add(task)
        task.add_done_callback(self._costumes.discard)

    @staticmethod
    def _wear(m, look, png=None):
        m.wardrobe_rev += 1
        m.png = png
        if m.look != look:
            m.look = look
            m.room.members_dirty = True

    async def _verify_look(self, m, rev, look, png):
        def current():
            return (not m.conn.closed and m.conn.member is m and m.conn.hall
                    and m.room.members.get(m.name) is m and m.wardrobe_rev == rev)
        async with self._verifiers:
            if not current():
                return
            try:
                await asyncio.get_running_loop().run_in_executor(
                    None, lambda: avatar.inspect(png, art=look["art"]))
            except BridgeError:
                return
            if current():
                self._wear(m, look, png)

    def _on_hall_sub(self, m, msg):
        enabled = msg.get("enabled")
        if not m.conn.art or type(enabled) is not bool:
            return
        m.conn.hall = enabled
        if not enabled:
            self._wear(m, None)
            m.pointing = False
            m.popcorn = None

    def _on_art_get(self, m, msg):
        key = msg.get("art")
        c = m.conn
        if not (c.hall and c.art and avatar.valid_id(key)):
            return
        png = None
        # No global blob store or history. Only a currently worn costume
        # from this very room, requested explicitly by an opted-in client.
        if c.queued_bytes < MAX_LINE * 3 and m.reads.allow(now()):
            png = next((p.png for p in m.room.members.values()
                        if p.png and (p.look or {}).get("art") == key), None)
        c.send({"t": "art", "art": key, "png": png})

    def _on_act(self, m, msg):
        if not m.conn.hall:
            return
        room, t = m.room, now()
        act = hall_act(msg, room.members)
        if act is None:
            return
        point = act["a"] == "point"
        at = as_number(msg.get("at"))
        if at is not None and t - at > (1.2 if point else 2.5):
            return
        if point:
            # Across a film switch or seek, never put a mark on a different frame.
            if (room.current is None or as_int(msg.get("item")) != room.current
                    or as_int(msg.get("rev")) != room.rev):
                return
            if act["on"]:
                if not m.pointers.allow(t) or not room.pointers.allow(t):
                    return
            elif not m.pointing:
                return
            m.pointing = act["on"]  # allow one release even at the rate limit
            act.update(item=room.current, rev=room.rev)
        elif not m.gestures.allow(t) or not room.gestures.allow(t):
            return
        if act["a"] == "popcorn" and "to" in act:
            # Passing a bag consumes it. An unrelated person's throw cannot
            # advance the chain, nor erase a longer relay at the next seat.
            target = room.members[act["to"]]
            if target is not m and target.conn.hall:
                count = 1
                if m.popcorn and m.popcorn[0] > t:
                    count = act["relay"] = min(99, m.popcorn[1] + 1)
                m.popcorn = None
                if not target.popcorn or target.popcorn[0] <= t or target.popcorn[1] <= count:
                    target.popcorn = t + 6, count
        data = encode({"t": "act", "from": m.name, "at": t, **act})
        for peer in room.members.values():
            conn = peer.conn
            # Transient traffic must never fill a slow viewer's playback queue.
            if conn.hall and conn.queued_bytes < MAX_LINE and conn.queue.qsize() < 32:
                conn.send(data)

    @staticmethod
    def _publish_ballot(room):
        # Each participant sees only their own choices, never another SID.
        for peer in room.members.values():
            if getattr(peer.conn, "ballot", False) is True:
                peer.conn.send({"t": "ballot", "ballot": room.ballot.state(peer)})

    def _on_ballot(self, m, msg):
        if getattr(m.conn, "ballot", False) is not True or not m.sid:
            return
        room, t = m.room, now()
        if not m.ballots.allow(t):
            return self._error(m.conn, "busy", "操作过快，请稍后再投票")
        args = msg.copy()
        args.pop("t", None)
        # Both draws target the same next-up slot. Only one may be active.
        if args.get("op") == "start" and room.spotlight.phase != "idle":
            return self._error(m.conn, "spotlight_active", "请先结束打光选片")
        if m is room.owner and args.get("op") == "start" and room.chain.phase == "active":
            return self._error(m.conn, "chain_active", "请先结束或取消接龙")
        if m is room.owner and args.get("op") == "start" and room.spire.phase in ("choosing", "watching"):
            return self._error(m.conn, "spire_active", "请先完成或取消放映路线")
        if m is room.owner and args.get("op") == "start" and room.coop.phase in coop_map.ACTIVE:
            return self._error(m.conn, "coop_active", "请先完成或取消多人地图")
        try:
            changed = room.ballot.apply(m, args, MAX_ITEMS)
        except BridgeError as exc:
            return self._error(m.conn, exc.code.lower(), exc.message)
        if changed is None:
            return
        self._publish_ballot(room)
        if changed:
            self._publish_playlist(room, m.name, "ballot", False)

    @staticmethod
    def _publish_spire(room):
        for peer in room.members.values():
            if getattr(peer.conn, "spire", False) is True:
                peer.conn.send({"t": "spire", "spire": room.spire.state(peer)})

    def _on_spire(self, m, msg):
        if getattr(m.conn, "spire", False) is not True or not m.sid:
            return
        if not m.spires.allow(now()):
            return self._error(m.conn, "busy", "操作过快，请稍后再试")
        args = msg.copy()
        args.pop("t", None)
        room = m.room
        if m is room.owner and args.get("op") == "start" and room.coop.phase in coop_map.ACTIVE:
            return self._error(m.conn, "coop_active", "请先完成或取消多人地图")
        if m is room.owner and args.get("op") == "start" and room.chain.phase == "active":
            return self._error(m.conn, "chain_active", "请先结束或取消接龙")
        if m is room.owner and args.get("op") == "start" and room.ballot.phase == "open":
            return self._error(m.conn, "ballot_open", "请先揭晓或取消选片投票")
        if args.get("op") == "start" and room.spotlight.phase != "idle":
            return self._error(m.conn, "spotlight_active", "请先结束打光选片")
        try:
            changed = room.spire.apply(m, args, MAX_ITEMS)
        except BridgeError as exc:
            return self._error(m.conn, exc.code.lower(), exc.message)
        if changed is None:
            return
        if changed:
            self._publish_playlist(room, m.name, "spire", False)
        self._publish_spire(room)

    def _refresh_coop(self, room, exclude=None):
        changed = room.coop.refresh(room, MAX_ITEMS)
        if changed is not None:
            if changed:
                # A reconnect with fewer capabilities can settle a vote.
                # The joining connection must see joined + snapshot first.
                self._publish_playlist(room, room.owner.name, "coop", False, exclude=exclude)
            self._publish_social(room, "coop", exclude)

    def _on_coop(self, m, msg):
        if getattr(m.conn, "coop", False) is not True or not m.sid:
            return
        room = m.room
        board = room.coop
        args = {k: v for k, v in msg.items() if k != "t"}
        op = args.get("op")
        if op in map_signals.OPS:
            # Ephemeral traffic never occupies the reliable activity budget.
            if board.phase not in coop_map.ACTIVE or args.get("round") != board.turn:
                return
            try:
                event = board.signals.make(args, board.layers, board.seat(m))
            except BridgeError:
                return
            if event:
                self._broadcast_signal(room, "coop", event)
            return
        if not m.spires.allow(now()):
            return self._error(m.conn, "busy", "地图操作过快，请稍后重试")
        if op == "start" and m is room.owner:
            if room.spotlight.phase != "idle":
                return self._error(m.conn, "spotlight_active", "请先结束打光选片")
            if room.spire.phase in ("choosing", "watching"):
                return self._error(m.conn, "spire_active", "请先完成或取消放映路线")
            if room.chain.phase == "active":
                return self._error(m.conn, "chain_active", "请先结束或取消接龙")
            if room.ballot.phase == "open":
                return self._error(m.conn, "ballot_open", "请先揭晓或取消选片投票")
        try:
            changed = board.apply(m, args, MAX_ITEMS)
        except BridgeError as exc:
            return self._error(m.conn, exc.code.lower(), exc.message)
        if changed is None:
            return
        if changed:
            self._publish_playlist(room, room.owner.name, "coop", False)
        if (board.phase == "resting" and room.current == board.path[-2]["selected"]
                and room.afterglow.start(room, automatic=True)):
            self._publish_social(room, "afterglow")
        self._publish_social(room, "coop")

    @staticmethod
    def _broadcast_signal(room, kind, event):
        packet = {"t": kind + "_signal", "signal": event}
        for peer in room.members.values():
            conn = peer.conn
            if (getattr(conn, kind, False) is True and not conn.closed
                    and conn.queued_bytes < MAX_LINE and conn.queue.qsize() < 32):
                conn.send(packet)

    def _tick_spotlight(self, room, t):
        poll = room.spotlight
        if poll.phase == "open" and t >= poll.until:
            eof = poll.eof
            poll.decide()
            poll.eof = eof
            self._publish_social(room, "spotlight")
        if poll.eof and poll.phase != "open" and t >= poll.until and not room.owner_until:
            item, rev, repeat = poll.eof
            poll.eof = None
            if room.ended and item == room.current and rev == room.selection_rev:
                if not poll.pending and repeat == "single":
                    room.pos, room.paused, room.ended = 0.0, False, False
                    room.at, room.by, room.burst = t, None, None
                    room.rev += 1
                    self._broadcast(room, room.state_msg(t, "seek"))
                else:
                    self._step(room.owner, {"from": item, "autoplay": True, "loop": repeat == "all"}, 1)

    def _on_spotlight(self, m, msg):
        if getattr(m.conn, "spotlight", False) is not True or not m.sid:
            return
        room, t = m.room, now()
        self._tick_spotlight(room, t)
        poll = room.spotlight
        args = {k: v for k, v in msg.items() if k != "t"}
        if args.get("op") in map_signals.LIGHT_OPS:
            if poll.phase != "open" or args.get("round") != poll.turn:
                return
            try:
                event = spotlight.signal(poll.signals, args, poll.state(m))
            except BridgeError:
                return
            if event:
                self._broadcast_signal(room, "spotlight", event)
            return
        if not m.focus.allow(t):
            return self._error(m.conn, "busy", "打光选片操作过快，请稍后重试")
        try:
            if poll.apply(m, args):
                self._publish_social(room, "spotlight")
        except BridgeError as exc:
            self._error(m.conn, exc.code.lower(), exc.message)

    @staticmethod
    def _publish_social(room, kind, exclude=None):
        activity = getattr(room, kind)
        for peer in room.members.values():
            if peer.conn is not exclude and getattr(peer.conn, kind, False) is True:
                peer.conn.send({"t": kind, kind: activity.state(peer)})

    def _social_departure(self, room, member, owner, replacement=None):
        # Do not pass rights to reveal private reviews to a replacement host.
        for kind in ("afterglow", "chain"):
            activity = getattr(room, kind)
            if activity.phase == "idle" or getattr(replacement, kind, False) is True:
                continue
            if owner:
                activity.reset()
            elif kind == "chain" and activity.state(member)["eligible"]:
                activity.advance(room)
            else:
                continue
            self._publish_social(room, kind, replacement)

    def _on_social(self, m, msg):
        kind = msg.get("t")
        if kind not in ("afterglow", "chain") or getattr(m.conn, kind, False) is not True or not m.sid:
            return
        if not m.social.allow(now()):
            return self._error(m.conn, "busy", "操作过快，请稍后重试")
        room = m.room
        if kind == "chain" and m is room.owner and msg.get("op") == "start":
            if room.spotlight.phase != "idle":
                return self._error(m.conn, "spotlight_active", "请先结束打光选片")
            if (room.ballot.phase == "open" or room.spire.phase in ("choosing", "watching")
                    or room.coop.phase in coop_map.ACTIVE):
                return self._error(m.conn, "chain_conflict", "请先结束投票或放映路线")
        try:
            changed = getattr(room, kind).apply(m, {k: v for k, v in msg.items() if k != "t"})
        except BridgeError as exc:
            return self._error(m.conn, exc.code.lower(), exc.message)
        if changed:
            self._publish_playlist(room, m.name, "chain", False)
        self._publish_social(room, kind)

    @staticmethod
    def _publish_party(room, t, bell=None):
        room.party.dirty = False
        data = encode(room.party.snapshot(room, t, bell))
        for peer in room.members.values():
            if party.subscribed(peer):
                peer.conn.send(data)

    def _leave_party(self, room, member):
        if room.party.rest or room.party.game:
            room.party.leave(member.name)
            self._publish_party(room, now())

    def _tick_party(self, room, t):
        if room.party.rest and t >= room.party.until:
            bell = room.party.rest["id"]
            room.party.rest = None
            self._publish_party(room, t, bell)
        elif room.party.dirty and room.party.updates.allow(t):
            self._publish_party(room, t)

    def _on_party(self, m, msg):
        room, kind = m.room, msg["t"]
        if not party.subscribed(m) or room.members.get(m.name) is not m:
            return
        rev = as_int(msg.get("rev"))
        if (room.current is None or as_int(msg.get("item")) != room.current
                or rev is None or not room.selection_rev <= rev <= room.rev):
            return self._error(m.conn, "stale_item", "请确认当前影片")
        data = {k: v for k, v in msg.items() if k not in ("t", "item", "rev")}
        t = now()
        self._tick_party(room, t)
        try:
            bell = room.party.apply(m, kind, data, t)
        except BridgeError as err:
            return self._error(m.conn, err.code.lower(), err.message)
        if kind == "intermission" and data["op"] == "start":
            self._cancel_countdown(room)
        # Many viewers often stamp the same scene at once. Limit fan-out
        # rather than rejecting valid moves from the last seats.
        if data["op"] == "mark" and not room.party.updates.allow(t):
            room.party.dirty = True
            return
        if (kind == "intermission" and data["op"] == "start"
                and (room.owner is m or room.control_mode == "free")
                and (not room.paused or room.auto_wait.revision == room.rev)):
            # Use normal ctl so older viewers pause too, and take over any
            # buffering auto-resume. Returning never forces playback.
            self._on_ctl(m, dict(op="pause", item=room.current, rev=room.rev, pos=room.pos_now(t)))
        self._publish_party(room, t, bell)

    def _on_spoiler(self, m, msg):
        room = m.room
        if (getattr(m.conn, "spoiler", False) is not True or m.conn.closed
                or room.members.get(m.name) is not m):
            return
        try:
            data = encode(room.spoilers.publish(m, msg))
        except BridgeError as err:
            return self._error(m.conn, err.code.lower(), err.message)
        for peer in room.members.values():
            if getattr(peer.conn, "spoiler", False) is True and not peer.conn.closed:
                peer.conn.send(data)

    def _on_chat(self, m, msg):
        text = clean_text(msg.get("text"), MAX_CHAT)
        if spoiler.reserved(text):
            return self._error(m.conn, "bad_request", "请用新版桌面端发送防剧透胶囊")
        if text:
            self._broadcast(m.room, {"t": "chat", "from": m.name, "text": text})

    def _on_join(self, m, msg):
        room_name = clean_text(msg.get("room"), MAX_ROOM)
        if not room_name or room_name == m.room.name:
            return
        # Do not strand a connected client or hand over ownership when a
        # new room is refused. A sole member releases their slot by moving.
        if room_name not in self.rooms and not self._room_available() and len(m.room.members) > 1:
            return self._error(m.conn, "too_many_rooms", "服务器房间数已满")
        conn, name, sid = m.conn, m.name, m.sid
        self._leave(conn)
        if not self._join(conn, name, room_name, sid):
            conn.close()

    # playlist ---------------------------------------------------------------
    def _set_current(self, room, item_id, by):
        self._cancel_countdown(room)
        t = now()
        room.burst = None
        room.pending_pulse = None
        room.spoilers.pending.clear()
        if room.party.rest or room.party.game:
            room.party.clear()
            self._publish_party(room, t)
        room.auto_wait.cancel(t)
        room.auto_wait.cooldown = 0
        room.auto_wait.latched.clear()
        self._publish_wait(room, t)
        room.streak = 0
        room.ended = False
        room.nitro.clear()
        room.current = item_id
        room.selected_by = room.members.get(by)
        room.legacy_offset = 0.0
        idx = room.find(item_id) if item_id is not None else -1
        room.live = idx >= 0 and live_page(room.items[idx].get("uri"))
        room.paused = True
        room.pos = room.items[idx].get("start_pos", 0.0) if idx >= 0 and not room.live else 0.0
        room.at = t
        room.rev += 1
        room.selection_rev = room.rev
        room.by = by
        room.ref = None
        for mm in room.members.values():
            mm.ready = False
            mm.clear_playback()
            mm.popcorn = None
        room.members_dirty = True

    def _publish_playlist(self, room, by, cause, current_changed, *, exclude=None):
        poll_changed = room.spotlight.playlist_changed(room, cause, current_changed and cause != "next")
        room.plrev += 1
        # playlist first, then state: clients drop the old file before they
        # see the new play state
        self._broadcast(room, room.playlist_msg(by, cause), exclude=exclude)
        if current_changed:
            self._broadcast(room, room.state_msg(now(), "load"))
        if poll_changed or cause == "next" and current_changed:
            self._publish_social(room, "spotlight", exclude)

    def _on_pl_add(self, m, msg):
        room = m.room
        if msg.get("select") and not self._allow(m):
            return
        to = as_int(msg.get("to"))
        to = len(room.items) if to is None else max(0, min(to, len(room.items)))
        raw_items = msg.get("items")
        if not isinstance(raw_items, list):
            return
        ids, staged = [], room.items.copy()
        batch = len(raw_items) > 1
        if batch:
            # A legacy client may omit file size, so the first matching row
            # in playlist order wins. New rows go between these two groups.
            left, right = defaultdict(list), defaultdict(list)
            for i, row in enumerate(staged):
                group = left if i < to else right
                group[item_key(row)].append(row)
        for raw in raw_items[:200]:
            it = validate_item(raw)
            if it is None:
                continue
            # An explicit queue-only link batch can suggest a VOD start point.
            # Never treat this as a seek on the current movie or a live stream.
            if (msg.get("queue_only") is True and not msg.get("select") and it["kind"] == "url"
                    and (room.owner is m or room.control_mode == "free") and not live_page(it["uri"])):
                start = as_pos(raw.get("start_pos"))
                if start and start <= 604800:
                    it["start_pos"] = round(start, 3)
            candidates = staged
            if batch:
                key = item_key(it)
                candidates = chain(left[key], right.get(key, ()))
            existing = next((x for x in candidates if same_item(x, it)), None)
            if existing is not None:
                ids.append(existing["id"])
                continue
            if len(staged) >= MAX_ITEMS:
                return self._error(m.conn, "playlist_full", "房间片单已满，本次没有添加影片")
            it["id"] = room.next_id + len(staged) - len(room.items)
            it["by"] = m.name
            if it["kind"] == "file" and m.series_key is not None:
                group, episode = raw.get("series_id"), as_int(raw.get("episode"))
                if (isinstance(group, str) and len(group) == 16 and all(c in "0123456789abcdef" for c in group)
                        and episode is not None and 1 <= episode <= 99999):
                    alias = hmac.digest(m.series_key, group.encode("ascii"), "sha256")[:8].hex()
                    it.update(series_id=alias, episode=episode)
            staged.insert(to, it)
            if batch:
                left[key].append(it)
            to += 1
            ids.append(it["id"])
        if not ids:
            return
        if not room.fits(staged):
            return self._error(m.conn, "playlist_full", "房间片单中的链接过长，请先移出部分影片")
        room.next_id += len(staged) - len(room.items)
        room.items = staged
        select = None
        if msg.get("select"):
            idx = as_int(msg.get("select_index")) or 0
            select = ids[min(max(idx, 0), len(ids) - 1)]
        elif room.current is None and not msg.get("queue_only") and (room.owner is m or room.control_mode == "free"):
            select = ids[0]
        changed = select is not None and select != room.current
        if changed:
            self._set_current(room, select, m.name)
        self._publish_playlist(room, m.name, "add", changed)

    def _on_trash(self, m, msg):
        room, op = m.room, msg.get("op")
        if not self._allow(m, owner_only=op in ("clear", "purge")):
            return
        if op == "clear":
            room.trash.clear()
        elif op in ("purge", "restore"):
            entry = next((x for x in room.trash if x[1]["id"] == as_int(msg.get("id"))), None)
            if entry is None:
                return self._error(m.conn, "not_found", "记录已删除或已恢复")
            if op == "restore":
                index, item = entry
                if len(room.items) >= MAX_ITEMS or any(same_item(it, item) for it in room.items):
                    return self._error(m.conn, "conflict", "房间片单已满或已有这部影片")
                if not room.fits(room.items + [item]):
                    return self._error(m.conn, "playlist_full", "房间片单没有足够空间，影片仍在回收站")
                room.trash.remove(entry)
                room.items.insert(index - sum(i < index for i, _ in room.trash), item)
                self._publish_playlist(room, m.name, "restore", False)
            else:
                room.forget([entry])
        else:
            return
        self._broadcast(room, room.trash_msg())

    def _on_pl_remove(self, m, msg):
        if not self._allow(m):
            return
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        if idx < 0:
            return
        room.recycle([idx])
        removed = room.items.pop(idx)
        self._broadcast(room, room.trash_msg())
        changed = removed["id"] == room.current
        if changed:
            # Removal is an explicit stop. Only a real EOF can auto-advance.
            self._set_current(room, None, m.name)
        self._publish_playlist(room, m.name, "remove", changed)

    def _on_pl_move(self, m, msg):
        if not self._allow(m):
            return
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        to = as_int(msg.get("to"))
        if "after_current" in msg:
            # The sender's index may already be stale after concurrent edits.
            # A null anchor means head of an idle queue, never "any film".
            anchor = msg["after_current"]
            if to is None or (anchor is not None and type(anchor) is not int):
                return
            pos = room.find(anchor) if anchor is not None else -1
            if idx < 0 or anchor != room.current or (anchor is not None and pos < 0):
                return self._error(m.conn, "stale_playlist", "房间片单或当前影片已变化，请重新选择")
            if idx == pos or idx == pos + 1:
                return
            to = pos if idx < pos else pos + 1
        if idx < 0 or to is None:
            return
        it = room.items.pop(idx)
        to = min(max(to, 0), len(room.items))
        room.items.insert(to, it)
        self._publish_playlist(room, m.name, "move", False)

    def _on_pl_select(self, m, msg):
        if not self._allow(m):
            return
        room = m.room
        item_id = as_int(msg.get("id"))
        if room.find(item_id) < 0 or item_id == room.current:
            return
        if item_id == room.spotlight.pending:
            # Clicking the winning row is equivalent to pressing Next.
            self._step(m, {"from": room.current}, 1)
            return
        self._set_current(room, item_id, m.name)
        self._publish_playlist(room, m.name, "select", True)

    def _step(self, m, msg, delta):
        if not self._allow(m):
            return
        room = m.room
        # only the first client that reaches the end moves the room on
        poll = room.spotlight
        if (as_int(msg.get("from")) != room.current
                or room.current is None and (not poll.pending or delta != 1 or msg.get("from") is not None)):
            return
        if room.live and msg.get("autoplay"):
            return  # a legacy client's end of stream isn't a vote for the next episode
        # Legacy EOF sends autoplay=False from standalone mpv, True from
        # desktop. Both would switch films. Manual next omits the field.
        if "autoplay" in msg and (room.spire.phase in ("choosing", "watching")
                                  or room.coop.phase in coop_map.ACTIVE or poll.phase == "open"
                                  or poll.phase == "decided" and now() < poll.until):
            return
        if delta == 1 and poll.phase == "open":
            return self._error(m.conn, "spotlight_active", "打光投票中，稍等片刻或取消")
        idx = room.find(room.current) + delta
        if delta == 1 and (poll.pending or poll.tail is not None):
            if not poll.has_next(room) and not msg.get("loop"):
                return
            ident = poll.advance(room)
            idx = room.find(ident) if ident is not None else 0
        if idx >= len(room.items) or idx < 0:
            if not msg.get("loop") or not room.items:
                return
            idx %= len(room.items)
        self._set_current(room, room.items[idx]["id"], m.name)
        if msg.get("autoplay") and room.owner is m:
            room.paused = False
            room.items[idx]["played"] = True
        self._publish_playlist(room, m.name, "next" if delta > 0 else "prev", True)

    def _on_pl_next(self, m, msg):
        # The authoritative EOF path calls _step directly. A legacy EOF must
        # not consume a choice on behalf of a host who prefers to pause.
        if "autoplay" in msg and m.room.spotlight.phase != "idle":
            return
        self._step(m, msg, 1)

    def _on_pl_prev(self, m, msg):
        self._step(m, msg, -1)

    def _on_pl_clear(self, m, msg):
        if not self._allow(m):
            return
        room = m.room
        if not room.items:
            return
        room.recycle(range(len(room.items)))
        self._broadcast(room, room.trash_msg())
        room.items = []
        self._set_current(room, None, m.name)
        self._publish_playlist(room, m.name, "clear", True)

    def _on_pl_title(self, m, msg):
        room = m.room
        idx = room.find(as_int(msg.get("id")))
        if idx < 0 or room.items[idx].get("title"):
            return
        title = room_title(msg.get("title"), room.items[idx].get("uri"))
        if not title:
            return
        if not room.fits(room.items[:idx] + [dict(room.items[idx], title=title)] + room.items[idx + 1:]):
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
                    self._expire_owner(room, t)
                    self._tick_spotlight(room, t)
                    self._tick_party(room, t)
                    if room.auto_wait.enabled:
                        self._tick_wait(room, t)
                    if room.nitro.votes:
                        self._advance_nitro(room, t)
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

    def _sync_room(self, room, t):
        lags = {}
        ref_pos = room.pos_now(t)
        for m in room.members.values():
            r = m.report
            if r is None:
                continue
            if t - r["at"] > REPORT_FRESH:
                m.clear_playback()
                continue
            if (not room.live and not room.paused and r["item"] is not None and r["item"] == room.current
                    and r["rev"] == room.rev and r["pos"] is not None
                    and not r["paused"] and not r["buffering"]):
                ext = r["pos"] + max(0.0, t - r["at"]) * room.effective_rate()
                lags[m.name] = round(ext - ref_pos, 2)
        msg = room.state_msg(t, "sync")
        msg["t"] = "sync"
        msg["lags"] = lags
        self._broadcast(room, msg)

    def _cleanup_rooms(self, force=False):
        t = now()
        for name, room in list(self.rooms.items()):
            if force:
                # Admission can run after a grace deadline but before the next tick.
                self._expire_owner(room, t)
            if not room.members and room.empty_since is not None and (force or t - room.empty_since >= self.empty_room_ttl):
                del self.rooms[name]


async def serve_forever(host, port, password="", motd=""):
    srv = Server(password=password, motd=motd)
    await srv.start(host=host, port=port)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await srv.stop()
