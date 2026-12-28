"""A short, negotiated, server-owned poll. Never move or duplicate a playlist row."""
from __future__ import annotations

import secrets

from . import coop_map, map_signals
from .common import BridgeError, as_number, now
from .spire_map import _TURN, _id, _number

WINDOW = 10.0


def candidates(ids):
    return (isinstance(ids, list) and 2 <= len(ids) <= 6
            and all(_id(i, False) for i in ids) and len(set(ids)) == len(ids))


def check(args, state, owner):
    if (not isinstance(args, dict) or not isinstance(args.get("round"), str)
            or not _TURN.fullmatch(args["round"])):
        raise BridgeError("BAD_REQUEST", "请带上本轮打光标识")
    if args["round"] != state["round"]:
        raise BridgeError("STALE_SPOTLIGHT", "本轮打光已变化，请刷新")
    op, extra = args.get("op"), args.keys() - {"op", "round"}
    if op in ("start", "cancel", "resolve") and not owner:
        raise BridgeError("FORBIDDEN", "只有房主能开启、取消或提前决定")
    if op == "cancel" and not extra:
        return op
    if op == "start":
        if state["phase"] != "idle":
            raise BridgeError("SPOTLIGHT_ACTIVE", "请先取消本轮打光或播放胜出影片")
        if not extra or extra == {"ids"} and candidates(args["ids"]):
            return op
    elif state["phase"] != "open":
        raise BridgeError("SPOTLIGHT_PHASE", "当前没有开放的打光")
    elif op == "resolve" and not extra:
        if not any(state["votes"]):
            raise BridgeError("SPOTLIGHT_EMPTY", "还没有人选片")
        return op
    elif not state["eligible"]:
        raise BridgeError("SPOTLIGHT_SPECTATOR", "此轮已开始，请旁观或参加下一轮")
    elif op == "pick" and extra == {"choice"} and _number(args["choice"], 1, len(state["ids"])):
        return op
    raise BridgeError("BAD_REQUEST", "请检查候选影片和选项序号")


def _layers(state):
    return [dict(kind="fork", ids=state["ids"])]


def signal(channel, args, state):
    if args.get("round") != state["round"]:
        raise BridgeError("STALE_SPOTLIGHT", "本轮打光已变化")
    if state["phase"] != "open":
        raise BridgeError("SPOTLIGHT_PHASE", "打光已结束")
    if not state["eligible"]:
        raise BridgeError("SPOTLIGHT_SPECTATOR", "旁观时不能打光")
    # Tugging is a transient suggestion. It never casts a vote for the target.
    if args.get("op") == "pull":
        if (args.keys() != {"op", "round", "target"} or not state["picked"]
                or args["target"] == state["me"] or not _number(args["target"], 1, 50)
                or not any(s["seat"] == args["target"] for s in state["seats"])):
            raise BridgeError("BAD_REQUEST", "请先选一部，再邀请在场的朋友")
        args = dict(args, choice=state["picked"])
    return channel.make(args, _layers(state), state["me"], light=True)


def read_event(data, state):
    if not state or state.get("phase") != "open":
        return None
    event = map_signals.read_event(data, _layers(state), state["round"], light=True)
    if event:
        seats = {s["seat"] for s in state["seats"]}
        if event["seat"] not in seats:
            return None
        if event["op"] == "pull" and (event["target"] == event["seat"] or event["target"] not in seats
                                      or event["seat"] not in state["voters"][event["choice"] - 1]):
            return None
    return event


def read_state(data):
    """Validate public state before it crosses from the wire to the desktop."""
    if (not isinstance(data, dict) or data.keys() != {
            "phase", "round", "ids", "seats", "me", "eligible", "votes", "voters", "picked",
            "result", "pending", "override", "next_id", "until"}
            or not isinstance(data["round"], str) or not _TURN.fullmatch(data["round"])
            or type(data["override"]) is not bool
            or data["next_id"] is not None and (not data["override"] or not _id(data["next_id"], False))
            or as_number(data["until"]) is None or not 0 <= data["until"] <= 1e12):
        return None
    phase, ids, result = data["phase"], data["ids"], data["result"]
    if phase == "idle":
        if ids != [] or data["seats"] or data["until"]:
            return None
    elif phase not in ("open", "decided") or not candidates(ids) or not data["seats"]:
        return None
    if not coop_map.valid_votes(data, len(ids)):
        return None
    if phase == "decided":
        if (not _id(data["pending"], False) or data["next_id"] != data["pending"]
                or not coop_map.valid_result(result, ids, data["pending"])
                or result["weights"] != data["votes"]):
            return None
    elif result is not None or data["pending"] is not None:
        return None
    return data


class Spotlight:
    def __init__(self):
        # A detour may leave ordinary episodes to resume, even at the physical
        # last row. None means normal order, [] means end of the current pass.
        self.tail = None
        self.reset()

    def reset(self, *, clear_order=False):
        if clear_order:
            self.tail = None
        self.turn = secrets.token_hex(8)
        self.phase, self.until = "idle", 0.0
        self.ids = []
        self.seats = {}
        self.present = {}
        self.picks = {}
        self.result = self.pending = None
        self.signals = map_signals.Signals()
        self.eof = None

    def state(self, member):
        me = self.present.get((member.sid, member.name))
        voters = [[] for _ in self.ids]
        for seat, choice in self.picks.items():
            voters[choice - 1].append(seat)
        return dict(phase=self.phase, round=self.turn, until=self.until, ids=self.ids[:],
                    me=me, eligible=me is not None, picked=self.picks.get(me),
                    seats=[dict(seat=n, name=name) for (_, name), n in self.present.items()],
                    votes=list(map(len, voters)), voters=[sorted(v) for v in voters],
                    pending=self.pending, result=self.result,
                    override=self.tail is not None or self.pending is not None,
                    next_id=self.pending or (self.tail[0] if self.tail else None))

    def refresh(self, room):
        if self.phase != "open":
            return False  # Never reroll or rewrite a decided draw.
        present = {key: seat for key, seat in self.seats.items()
                   if (peer := room.members.get(key[1])) is not None and peer.sid == key[0]
                   and getattr(peer.conn, "spotlight", False) is True}
        if self.present == present:
            return False
        self.present = present
        for seat in self.picks.keys() - set(present.values()):
            del self.picks[seat]
        self._consensus()
        return True

    def _consensus(self):
        if len(self.picks) == len(self.present) >= 2 and len(set(self.picks.values())) == 1:
            self.decide()

    def decide(self):
        if not self.picks:
            self.reset()
            return
        votes = [0] * len(self.ids)
        for choice in self.picks.values():
            votes[choice - 1] += 1
        self.result = coop_map.draw(votes)
        self.pending = self.ids[self.result["winner"] - 1]
        self.phase = "decided"
        self.turn = secrets.token_hex(8)
        self.until = now() + self.result["duration_ms"] / 1000

    def upcoming(self, room):
        if self.tail is not None:
            return self.tail
        return [item["id"] for item in room.items[room.find(room.current) + 1:]]

    def has_next(self, room):
        return bool(self.pending or (self.tail if self.tail is not None else
                                     room.find(room.current) + 1 < len(room.items)))

    def advance(self, room):
        """Consume a one-shot choice, remembering the skipped episodes in order."""
        future = self.upcoming(room)
        selected = self.pending or (future[0] if future else None)
        if selected is not None:
            self.tail = [i for i in future if i != selected]
            self.watermark = room.next_id
        else:
            self.tail = None
        self.reset()
        return selected

    def playlist_changed(self, room, cause, current_changed):
        if self.phase == "idle" and self.tail is None:
            return False
        if current_changed or cause in ("move", "restore", "ballot", "chain", "spire", "coop"):
            self.reset(clear_order=True)
            return True
        if cause not in ("add", "remove"):
            return False
        ordered = [item["id"] for item in room.items]
        existing = set(ordered)
        missing = any(i not in existing for i in self.ids)
        if missing:
            self.reset()
        if self.tail is not None:
            # Preserve explicit insert positions as well as append order. A
            # previously selected winner has already been consumed this pass.
            remaining = set(self.tail)
            self.tail = [i for i in ordered if i in remaining or i >= self.watermark]
            self.watermark = room.next_id
            return True
        return missing

    def apply(self, member, args):
        room = member.room
        state = self.state(member)
        op = check(args, state, member is room.owner)
        if op == "cancel":
            self.reset()
        elif op == "start":
            if room.ballot.phase == "open":
                raise BridgeError("BALLOT_OPEN", "请先结束投票选片")
            if room.spire.phase in ("choosing", "watching"):
                raise BridgeError("SPIRE_ACTIVE", "请先结束放映路线")
            if room.coop.phase in coop_map.ACTIVE:
                raise BridgeError("COOP_ACTIVE", "请先结束今晚专线")
            if room.chain.phase == "active":
                raise BridgeError("CHAIN_ACTIVE", "请先结束接龙")
            ids = args.get("ids")
            if ids is None:
                ids = self.upcoming(room)[:6]
                if len(ids) < 2:
                    ids += [it["id"] for it in room.items if it["id"] != room.current and it["id"] not in ids][:6-len(ids)]
            if not candidates(ids) or any(i == room.current or room.find(i) < 0 for i in ids):
                raise BridgeError("SPOTLIGHT_MISSING", "请从当前影片之外选 2 至 6 部候选片")
            self.reset()
            self.phase, self.ids, self.until = "open", ids[:], now() + WINDOW
            seen = set()
            for peer in [member, *room.members.values()]:
                if peer.sid and peer.sid not in seen and getattr(peer.conn, "spotlight", False) is True:
                    seen.add(peer.sid)
                    self.seats[peer.sid, peer.name] = len(seen)
            self.present = self.seats.copy()
        elif op == "pick":
            seat = state["me"]
            if self.picks.get(seat) == args["choice"]:
                return False
            self.picks[seat] = args["choice"]
            self._consensus()
        else:
            self.decide()
        return True
