"""Bounded desktop room extensions. No text, trails or wait state are persisted."""
import re
import unicodedata

from .common import MAX_NAME, as_number, clean_text
from .social import _text


def gesture(kind, payload):
    """Validate at both ends. Only return fields safe to forward."""
    if kind == "dub" and payload.keys() == {"text"}:
        text = payload["text"]
        if isinstance(text, str) and len(text) <= 40 and _text(text):
            normalized = unicodedata.normalize("NFKC", text)
            if not re.search(r"\d{7,}|(?:\d[ +()-]*){10}|[{}]|(?:cookie|token|secret)\b", normalized, re.I):
                return {"text": text}
    elif kind == "laser":
        if payload == {"op": "end"}:
            return {"op": "end"}
        pts = payload.get("pts")
        if (payload.keys() == {"op", "pts"} and payload["op"] == "move"
                and isinstance(pts, list) and 1 <= len(pts) <= 12
                and all(isinstance(p, list) and len(p) == 2
                        and all(as_number(v) is not None and 0 <= v <= 1 for v in p) for p in pts)):
            return dict(op="move", pts=[[round(v, 5) for v in p] for p in pts])


def wait_command(payload):
    return (payload == {"op": "resume"} or
            payload.keys() == {"op", "enabled"} and payload["op"] == "set" and type(payload["enabled"]) is bool)


def read_wait(state):
    if (not isinstance(state, dict) or state.keys() != {"enabled", "waiting", "remaining_ms"}
            or type(state["enabled"]) is not bool or not isinstance(state["waiting"], list)
            or len(state["waiting"]) > 50 or type(state["remaining_ms"]) is not int
            or not 0 <= state["remaining_ms"] <= 15000
            or not state["enabled"] and state["waiting"]
            or not all(isinstance(n, str) and 0 < len(n) <= MAX_NAME and clean_text(n, MAX_NAME) == n
                       for n in state["waiting"])):
        return None
    return dict(enabled=state["enabled"], waiting=list(state["waiting"]), remaining_ms=state["remaining_ms"])


class AutoWait:
    """Room clock is authoritative. Never resume another actor's pause."""
    DELAY, RELEASE, LIMIT, COOL = 2.5, .5, 15, 12

    def __init__(self):
        self.enabled = False
        self.since = {}   # member identity -> (first report time, most recent time)
        self.blockers = set()
        self.latched = set()
        self.revision = None
        self.deadline = self.cooldown = 0
        self.clear_at = None
        self.last_sent = (False, (), 0)

    def public(self, t):
        return dict(enabled=self.enabled, waiting=sorted(m.name for m in self.blockers),
                    remaining_ms=max(0, round((self.deadline - t) * 1000)) if self.revision is not None else 0)

    def dirty(self, t):
        state = self.public(t)
        key = self.enabled, tuple(state["waiting"]), (state["remaining_ms"] + 999) // 1000
        if key != self.last_sent:
            self.last_sent = key
            return state

    def forget(self, m):
        self.since.pop(m, None)
        self.blockers.discard(m)
        self.latched.discard(m)

    def cancel(self, t):
        if self.revision is not None:
            self.cooldown = t + self.COOL
        self.latched.update(self.blockers)
        self.blockers.clear()
        self.since.clear()
        self.revision = self.clear_at = None

    def observe(self, m, t):
        room, r = m.room, m.report
        if not self.enabled or r["rev"] != room.rev or r["at"] < room.at:
            return
        if (not room.current or room.live or room.ended or r["item"] != room.current
                or r["view"] or r["missing"] or r["loading"] or m.noslow or not r["buffering"]):
            self.since.pop(m, None)
            self.latched.discard(m)
            return
        # A single delayed report must never freeze the entire room. Only
        # count consecutive samples received after enabling, not claimed age.
        if (m in self.latched or (room.paused and self.revision is None) or t < self.cooldown
                or t - r["at"] > 1.6):
            return
        first, last = self.since.get(m, (t, t))
        self.since[m] = (first if t - last <= 2 else t, t)

    def tick(self, room, t, resume=False):
        """Return the ordinary clock transition to send to *all* peers, if any."""
        if self.revision is not None:
            if self.revision != room.rev or not room.paused or room.ended or room.live:
                self.cancel(t)
                return
            # A paused decoder can still be buffering. Keep each original
            # blocker until a fresh post-pause report, departure or deadline.
            self.blockers.update(self.since)
            if self.blockers and not resume and t < self.deadline and self.enabled:
                # A movie change, private review or /noslow also releases a
                # seat. A missing report or an old revision never does.
                pending = {m for m in self.blockers if m in self.since or not m.report
                           or m.report["rev"] != self.revision or m.report["at"] < room.at}
                if pending:
                    self.blockers = pending
                    self.clear_at = None
                    return
                if self.clear_at is None:
                    self.clear_at = t
                if t - self.clear_at < self.RELEASE:
                    return
            self.blockers.intersection_update(self.since)
            self.cancel(t)
            room.paused = False
            return "play"
        if resume or not self.enabled or room.paused or room.ended or room.live or not room.current or t < self.cooldown:
            return
        self.since = {m: span for m, span in self.since.items()
                      if t - span[1] <= 1.6 and m.report and m.report["rev"] == room.rev}
        if not any(t - first >= self.DELAY for first, last in self.since.values()) or len(room.members) < 2:
            return
        self.deadline = t + self.LIMIT
        self.revision = room.rev + 1
        self.blockers = set(self.since)
        room.pos = room.pos_now(t)
        room.paused = True
        return "pause"
