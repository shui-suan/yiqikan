"""Ephemeral spoilers. Send to negotiated peers only; open independently per player."""
import re
import secrets
import time
import unicodedata

from . import social
from .common import BridgeError, RateLimit, as_int, as_pos, now

MAX_PENDING = 30
_TOKEN = re.compile(r"[0-9a-f]{16}")
_SENSITIVE = re.compile(r"\d{7,}|(?:\d[ +()-]*){10}|[{}]|(?:cookie|token|secret|password)\b", re.I)


def reserved(text):
    """Even malformed commands must not fall through to plain chat."""
    return (isinstance(text, str) and
            unicodedata.normalize("NFKC", text).strip().lstrip("\ufeff").lstrip().casefold().startswith("/spoiler"))


def safe(text):
    return (social._text(text, limit=120)
            and not _SENSITIVE.search(unicodedata.normalize("NFKC", text).replace("\u200d", "")))


def valid_time(at):
    return at is None or (as_pos(at) is not None and at > 0)


def deadline(args, clock):
    """Only the desktop computes relative times. No local offset goes on the wire."""
    keys = args.keys()
    if keys == {"end"} and args["end"] is True:
        return None
    if keys == {"at"} and args["at"] is not None and valid_time(args["at"]):
        return args["at"]
    if keys == {"after"} and 1 <= (as_int(args["after"]) or 0) <= 86400:
        if clock is None:
            raise BridgeError("PLAYER_UNAVAILABLE", "请等画面就绪后再设置倒计时")
        target = round(clock + args["after"], 3)
        if valid_time(target):
            return target
    raise BridgeError("BAD_REQUEST", "请选择有效的拆封时间或散场拆封")


class Gate:
    """Per-room limit. The server retains only due times, never a text archive."""

    def __init__(self):
        self.rate = RateLimit(3, 6)
        self.pending = []

    def publish(self, member, msg):
        room = member.room
        at, rev = msg.get("at"), as_int(msg.get("rev"))
        report = member.report or {}
        if (msg.keys() != {"t", "item", "rev", "at", "text"}
                or not safe(msg["text"]) or not valid_time(at)
                or room.current is None or room.live or as_int(msg["item"]) != room.current
                or rev is None or not room.selection_rev <= rev <= room.rev
                or report.get("view") or report.get("missing")
                or report.get("loading") or report.get("item") not in (None, room.current)):
            raise BridgeError("BAD_REQUEST", "请在同看当前点播影片时发送有效胶囊")
        t = now()
        if not member.spoilers.allow(t) or not self.rate.allow(t):
            raise BridgeError("RATE_LIMIT", "发得太快了，稍等一下")
        current = room.pos_now(t)
        self.pending = [p for p in self.pending if not room.ended and (p is None or p > current)]
        if len(self.pending) >= MAX_PENDING:
            raise BridgeError("SPOILER_LIMIT", "本片已有 30 条待拆胶囊，等拆开一些再发")
        self.pending.append(at)
        return dict(t="spoiler", item=room.current, by=member.name, id=secrets.token_hex(8),
                    at=at, text=msg["text"])


class Inbox:
    """One instance per connection and room movie. Never put a secret into chat."""

    def __init__(self):
        self.rate = RateLimit(1, 3)
        self.rows = {}
        self.sealed = {}

    def receive(self, scene, msg):
        key, by, at = msg.get("id"), msg.get("by"), msg.get("at")
        if (msg.keys() != {"t", "item", "id", "by", "at", "text"}
                or not isinstance(key, str) or not _TOKEN.fullmatch(key) or key in self.rows
                or not social._name(by) or by not in scene.members
                or scene.current is None or as_int(msg["item"]) != scene.current or scene._room_live()
                or not safe(msg["text"]) or not valid_time(at)
                or len(self.sealed) >= MAX_PENDING):
            return
        if len(self.rows) >= MAX_PENDING:
            # The previous check guarantees there is at least one open row.
            self.rows.pop(next(k for k in self.rows if k not in self.sealed))
        self.rows[key] = dict(id=key, by=by, at=at, ts=int(time.time()), opened=False,
                              room_item_id=str(scene.current), room_session=scene._room_session)
        self.sealed[key] = msg["text"]
        scene.ctx.emit_plugin_event("room.spoiler", self.rows[key].copy())
        self.sample(scene)

    def open(self, scene, key):
        if not isinstance(key, str) or key not in self.rows:
            raise BridgeError("STALE_ITEM", "胶囊已失效")
        if key in self.sealed:
            self.rows[key].update(opened=True, text=self.sealed.pop(key))
            scene.ctx.emit_plugin_event("room.spoiler", self.rows[key].copy())
        return self.rows[key].copy()

    def sample(self, scene):
        # A room clock, a seek target or the end of an unrelated private film
        # must never reveal a line. Read only a local sample of this selection.
        if (not self.sealed or not scene._in_room() or scene.current is None
                or scene._room_live() or scene._between_files or scene.loading or scene.waiting
                or scene.bridge.loading or scene.after_load or scene.m.get("seeking")
                or not scene.bridge.frame_ready or scene.bridge._seek_started is not None
                or scene.bridge.entry is None or not scene.m.get("path")):
            return
        if not (scene._on_current() or scene.private and
                scene._review_source == (scene.current, scene.bridge.entry)):
            return
        ended = scene.m.get("eof-reached") is True
        pos = as_pos(scene.bridge.pos)
        public = scene._to_room(pos) if pos is not None else None
        for key in list(self.sealed):
            target = self.rows[key]["at"]
            if (target is None and ended) or (target is not None and public is not None and public >= target):
                self.open(scene, key)
