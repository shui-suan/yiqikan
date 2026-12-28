"""Ephemeral map gestures. Seats, colours and lifetimes come from the server."""

from __future__ import annotations

import re

from .common import BridgeError, RateLimit, as_number, encode, now

OPS = ("stroke", "ping", "clear")
LIGHT_OPS = ("stroke", "cursor", "pull", "clear")
MAX_POINTS = 24
MAX_REQUEST = 1280
MAX_EVENT = 768
_TURN = re.compile(r"[0-9a-f]{16}")
_TTL = {"stroke": 8000, "ping": 1500, "clear": 0, "cursor": 750, "pull": 900}
# Each action gets its own bucket. Clearing must still work during a burst of drawing.
_SEAT_LIMITS = {"stroke": (10, 3), "ping": (1, 2), "clear": (1, 2), "cursor": (12, 3), "pull": (0.5, 1)}
_ROOM_LIMITS = {"stroke": (40, 10), "ping": (8, 8), "clear": (8, 8), "cursor": (60, 12), "pull": (4, 3)}
_SERVER_FIELDS = {"seat", "color", "ttl_ms"}


def _index(n, count):
    return type(n) is int and 1 <= n <= count


def _node(layers, level, choice):
    if not isinstance(layers, list) or not _index(level, len(layers)):
        return False
    row = layers[level - 1]
    if not isinstance(row, dict):
        return False
    # The anonymous pool is a single node, regardless of its hidden contents.
    if row.get("kind") in ("blind", "rest"):
        return _index(choice, 1)
    ids = row.get("ids")
    return (row.get("kind") in ("watch", "fork", "finale") and isinstance(ids, list)
            and _index(choice, len(ids)))


def _stroke(points):
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
        return False
    for pair in points:
        if not isinstance(pair, list) or len(pair) != 2:
            return False
        for coord in pair:
            value = as_number(coord)
            if value is None or not 0 <= value <= 1:
                return False
    return True


def validate(args, layers, *, light=False):
    """Check a decoded signal without accepting identity, paint styles or free text."""
    if (isinstance(args, dict) and isinstance(args.get("round"), str)
            and _TURN.fullmatch(args["round"]) and isinstance(layers, list) and layers):
        op = args.get("op")
        valid = (op == "clear" and args.keys() == {"op", "round"}
                 or op == "stroke" and args.keys() == {"op", "round", "points"} and _stroke(args["points"])
                 or light and op == "cursor" and args.keys() == {"op", "round", "x", "y"}
                 and all((v := as_number(args[k])) is not None and 0 <= v <= 1 for k in ("x", "y"))
                 or light and op == "pull" and args.keys() == {"op", "round", "target", "choice"}
                 and _index(args["target"], 50) and _node(layers, 1, args["choice"])
                 or not light and op == "ping" and args.keys() == {"op", "round", "level", "choice"}
                 and _node(layers, args["level"], args["choice"]))
        if valid and len(encode(args)) <= MAX_REQUEST:
            return op
    raise BridgeError("BAD_REQUEST", "请检查地图坐标、节点或笔迹长度")


def _event(args, seat):
    op = args["op"]
    event = dict(op=op, round=args["round"], seat=seat, color=(seat - 1) % 8, ttl_ms=_TTL[op])
    if op == "stroke":
        event["points"] = [[round(x, 4), round(y, 4)] for x, y in args["points"]]
    elif op == "ping":
        event.update(level=args["level"], choice=args["choice"])
    elif op == "cursor":
        event.update(x=round(args["x"], 4), y=round(args["y"], 4))
    elif op == "pull":
        event.update(target=args["target"], choice=args["choice"])
    return event


def read_event(data, layers, turn, *, light=False):
    """Validate again at the receiving bridge. Stale or malformed gestures disappear."""
    if (not isinstance(data, dict) or data.get("round") != turn or not _index(data.get("seat"), 50)
            or type(data.get("color")) is not int or type(data.get("ttl_ms")) is not int):
        return None
    args = {key: value for key, value in data.items() if key not in _SERVER_FIELDS}
    try:
        validate(args, layers, light=light)
    except BridgeError:
        return None
    expected = _event(args, data["seat"])
    if data == expected and len(encode(data)) <= MAX_EVENT:
        return expected
    return None


class Signals:
    """Room-local rate limits only. Never store a drawing or include it on reconnect."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.room = {op: RateLimit(*limit) for op, limit in _ROOM_LIMITS.items()}
        self.seats = {}

    def make(self, args, layers, seat, *, light=False):
        """Caller supplies the current round's authenticated seat after checking membership."""
        if not _index(seat, 50):
            raise BridgeError("BAD_REQUEST", "无效的地图席位")
        op = validate(args, layers, light=light)
        key = (seat, op)
        if key not in self.seats:
            self.seats[key] = RateLimit(*_SEAT_LIMITS[op])
        t = now()
        if not self.seats[key].allow(t) or not self.room[op].allow(t):
            return None
        event = _event(args, seat)
        return event if len(encode(event)) <= MAX_EVENT else None
