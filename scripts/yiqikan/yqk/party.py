"""Opt-in, ephemeral intermissions and nine-cell bingo. No player I/O."""
import re
import secrets

from . import social, spoiler
from .common import BridgeError, RateLimit, as_int, as_number

BREAKS = ("water", "food", "wc", "stretch")
MINUTES = (2, 5, 10)
THEMES = ("horror", "drama", "anime", "daily")
LINES = (7, 56, 448, 73, 146, 292, 273, 84)
_ID = re.compile("[a-f0-9]{16}")


def lines(mask):
    return sum(mask & bits == bits for bits in LINES)


def _token(key):
    return isinstance(key, str) and bool(_ID.fullmatch(key))


def _card(data):
    cells = data.get("cells")
    return (data.get("theme") in THEMES and isinstance(cells, list) and len(cells) == 9
            and all(spoiler.safe(s) and len(s) <= 16 for s in cells) and len(set(cells)) == 9)


def valid_command(kind, data):
    op = data.get("op")
    if kind == "countdown":
        return (data == {"op": "start"} or
                op == "cancel" and data.keys() == {"op", "id"} and _token(data["id"]))
    if kind == "intermission":
        if op == "start":
            return (data.keys() == {"op", "kind", "minutes"} and data["kind"] in BREAKS
                    and as_int(data["minutes"]) in MINUTES)
        return op == "back" and data.keys() == {"op", "id"} and _token(data["id"])
    if kind != "bingo":
        return False
    if op == "start":
        return data.keys() == {"op", "theme", "cells"} and _card(data)
    if not _token(data.get("id")):
        return False
    if op == "mark":
        return data.keys() == {"op", "id", "index"} and as_int(data["index"]) in range(9)
    return op == "stop" and data.keys() == {"op", "id"}


def valid_countdown(msg):
    return (msg.keys() == {"t", "id", "item", "rev", "by", "until", "remaining_ms"}
            and _token(msg["id"]) and social._name(msg["by"])
            and as_number(msg["until"]) is not None and 0 <= msg["until"] < 1e12
            and as_int(msg["remaining_ms"]) is not None and 0 <= msg["remaining_ms"] <= 3000)


def valid_rest(row):
    return (isinstance(row, dict) and row.keys() == {"id", "by", "kind", "total_ms", "remaining_ms"}
            and _token(row["id"]) and social._name(row["by"]) and row["kind"] in BREAKS
            and as_int(row["total_ms"]) in (120000, 300000, 600000)
            and as_int(row["remaining_ms"]) is not None and 0 <= row["remaining_ms"] <= row["total_ms"])


def valid_game(row):
    if (not isinstance(row, dict) or row.keys() != {"id", "by", "theme", "cells", "players"}
            or not _token(row["id"]) or not social._name(row["by"]) or not _card(row)
            or not isinstance(row["players"], list) or not 1 <= len(row["players"]) <= 50):
        return False
    seen = set()
    for p in row["players"]:
        if (not isinstance(p, dict) or p.keys() != {"name", "mask", "lines"}
                or not social._name(p["name"]) or p["name"] in seen
                or as_int(p["mask"]) not in range(512) or as_int(p["lines"]) != lines(p["mask"])):
            return False
        seen.add(p["name"])
    return row["by"] in seen


def subscribed(m):
    return getattr(m.conn, "party", False) is True and not m.conn.closed


class Party:
    def __init__(self):
        self.starts = RateLimit(.5, 3)
        self.updates = RateLimit(16, 12)
        self.clear()

    def clear(self):
        self.rest = self.game = None
        self.dirty = False
        self.until = 0
        self.masks = {}

    def leave(self, name):
        # Never transfer an activity to a different viewer reusing a nickname.
        if self.rest and self.rest["by"] == name:
            self.rest = None
        if self.game and self.game["by"] == name:
            self.game = None
            self.masks.clear()
        self.masks.pop(name, None)

    def snapshot(self, room, t, bell=None):
        rest, game = self.rest, self.game
        if rest:
            rest = dict(rest, remaining_ms=max(0, min(rest["total_ms"], round((self.until - t) * 1000))))
        if game:
            players = []
            for m in room.members.values():
                if subscribed(m):
                    mask = self.masks.get(m.name, 0)
                    players.append(dict(name=m.name, mask=mask, lines=lines(mask)))
            game = dict(game, players=players)
        return dict(t="party", item=room.current, intermission=rest, bingo=game, bell=bell)

    def apply(self, m, kind, data, t):
        """Returns the ID to ring once on explicit return. Never trust a client clock."""
        if not valid_command(kind, data):
            raise BridgeError("BAD_REQUEST", "请检查休息选项或宾果卡内容")
        op = data["op"]
        current = self.rest if kind == "intermission" else self.game
        if op == "start":
            if current:
                message = "已经有人在休息了" if kind == "intermission" else "已有宾果卡，请先结束这局"
                raise BridgeError("BUSY", message)
            if not m.party_starts.allow(t) or not self.starts.allow(t):
                raise BridgeError("RATE_LIMIT", "发起过快，请稍后再试")
            key = secrets.token_hex(8)
            if kind == "intermission":
                self.until = t + data["minutes"] * 60
                self.rest = dict(by=m.name, id=key, kind=data["kind"], total_ms=data["minutes"] * 60000)
            else:
                self.game = dict(by=m.name, id=key, theme=data["theme"], cells=data["cells"][:])
                self.masks.clear()
            return
        if not current or data["id"] != current["id"]:
            raise BridgeError("STALE_PARTY", "活动已变更")
        if op == "back":
            if current["by"] != m.name:
                raise BridgeError("FORBIDDEN", "只能报告自己回来了")
            self.rest = None
            return current["id"]
        if op == "stop":
            if current["by"] != m.name and m.room.owner is not m:
                raise BridgeError("FORBIDDEN", "只有发起人或房主能结束宾果")
            self.game = None
            self.masks.clear()
            return
        if not m.party_marks.allow(t):
            raise BridgeError("RATE_LIMIT", "盖章太快了，稍等一下")
        self.masks[m.name] = self.masks.get(m.name, 0) ^ (1 << data["index"])
