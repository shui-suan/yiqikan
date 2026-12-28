"""Opt-in, server-owned group screening decisions. Independent of the solo/v1 route."""
from __future__ import annotations

import secrets

from . import ballot, map_signals
from .common import BridgeError, MAX_NAME, clean_text, now
from .spire_map import MAX_POOL, Spire, _TURN, _id, _number, _public_label

ACTIVE = ("choosing", "watching", "resting")
KINDS = {"watch": "正片", "fork": "岔路", "blind": "盲盒", "rest": "中场小憩", "finale": "终幕"}
MAX_LEVELS = 12


def valid_layers(rows, *, public=False):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LEVELS:
        return False
    used = set()
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or row.keys() != {"kind", "ids"}:
            return False
        kind, ids = row["kind"], row["ids"]
        if not isinstance(kind, str) or kind not in KINDS or not isinstance(ids, list):
            return False
        if kind == "rest":
            if ids or not 0 < i < len(rows) - 1 or rows[i - 1]["kind"] == "rest":
                return False
        elif kind == "fork":
            if not 2 <= len(ids) <= 4:
                return False
        elif kind == "blind":
            if len(ids) > MAX_POOL or public and ids:
                return False
        elif len(ids) != 1 or kind == "finale" and i != len(rows) - 1:
            return False
        for ident in ids:
            if not _id(ident, False) or ident in used:
                return False
            used.add(ident)
    return True


def check(args, state, owner):
    if (not isinstance(args, dict) or not isinstance(args.get("round"), str)
            or not _TURN.fullmatch(args["round"])):
        raise BridgeError("BAD_REQUEST", "请带上当前地图轮次")
    op = args.get("op")
    extra = args.keys() - {"op", "round"}
    if args["round"] != state["round"]:
        raise BridgeError("STALE_COOP", "地图已更新，请重新确认")
    if op in ("start", "resolve", "complete", "cancel") and not owner:
        raise BridgeError("FORBIDDEN", "由房主开启、拍板和推进地图")
    if op == "cancel" and not extra:
        return op
    phase = state["phase"]
    if op == "start" and extra == {"layers"} and valid_layers(args["layers"]):
        if phase in ACTIVE:
            raise BridgeError("COOP_ACTIVE", "请先结束或取消当前地图")
        return op
    if op == "complete" and not extra:
        if phase not in ("watching", "resting"):
            raise BridgeError("COOP_PHASE", "当前没有已选影片或中场")
        return op
    if op in map_signals.OPS or op in ("pick", "submit"):
        if not state["eligible"]:
            raise BridgeError("COOP_SPECTATOR", "本局仅限开局时在席的成员互动")
        if op in map_signals.OPS:
            if phase not in ACTIVE:
                raise BridgeError("COOP_PHASE", "没有进行中的地图")
            return map_signals.validate(args, state["layers"])
    if op in ("pick", "submit", "resolve"):
        if phase != "choosing":
            raise BridgeError("COOP_PHASE", "当前未开放选片")
        row = state["layers"][state["level"] - 1]
        kind = row["kind"]
        if op == "pick" and kind == "fork" and extra == {"choice"} and _number(args["choice"], 1, len(row["ids"])):
            return op
        if op == "submit" and kind == "blind" and not extra - {"url", "title"}:
            ballot.validate(dict(args, anonymous=True))
            if state["submitted"] or state["pool"] >= MAX_POOL:
                raise BridgeError("COOP_FULL", "每人每次限投一部，盲盒最多放 12 部")
            return op
        if op == "resolve" and not extra:
            if kind == "blind" and not state["pool"] or kind == "fork" and not any(state["votes"]):
                raise BridgeError("COOP_EMPTY", "还没有候选影片或投票")
            return op
    raise BridgeError("BAD_REQUEST", "请检查地图节点和操作参数")


def _animation(weights, winner, seed):
    split = sum(n > 0 for n in weights) > 1
    n = len(weights)
    # Display starts at seed % n. Never use a client animation to pick the film.
    steps = n * (4 + seed % 3) + (winner - 1 - seed) % n if split else 0
    return dict(weights=weights, winner=winner, seed=seed, steps=steps, duration_ms=1800 if split else 0)


def draw(weights):
    ticket = secrets.randbelow(sum(weights))
    for index, weight in enumerate(weights, 1):
        if ticket < weight:
            return _animation(weights, index, secrets.randbits(31))
        ticket -= weight
    raise ValueError("no votes")


class CoopMap(Spire):
    """Private sid -> stable numbered seat. Broadcast only currently present names."""

    def reset(self):
        super().reset()
        self.signals = map_signals.Signals()
        self.present = {}
        self.numbers = {}

    def _turn(self):
        self.turn = secrets.token_hex(8)
        self.signals.reset()
        self.picks.clear()
        self.entries.clear()

    def seat(self, peer):
        return self.present.get(peer.sid) if self.seats.get(peer.sid) == peer.name else None

    def _voters(self):
        if self.phase != "choosing" or self.layers[self.level - 1]["kind"] != "fork":
            return []
        rows = [[] for _ in self.layers[self.level - 1]["ids"]]
        for sid, vote in self.picks.items():
            rows[vote - 1].append(self.present[sid])
        return [sorted(row) for row in rows]

    def state(self, member):
        me = self.seat(member)
        voters = self._voters()
        pool = len(self.entries)
        if self.phase == "choosing" and self.layers[self.level - 1]["kind"] == "blind":
            pool += len(self.layers[self.level - 1]["ids"])
        return dict(phase=self.phase, round=self.turn, level=self.level,
                    me=me, eligible=me is not None,
                    seats=[dict(seat=n, name=self.seats[sid]) for sid, n in self.present.items()],
                    layers=[dict(kind=row["kind"], ids=[] if row["kind"] == "blind" else row["ids"][:])
                            for row in self.layers],
                    voters=voters, votes=list(map(len, voters)), picked=self.picks.get(member.sid) if me else None,
                    pool=pool, submitted=bool(me and member.sid in self.entries),
                    path=[step.copy() for step in self.path],
                    result=self.path[-1]["result"] if self.phase == "watching" else None)

    def refresh(self, room, capacity):
        """A dropped or downgraded seat cannot veto or stuff the draw."""
        if self.phase == "idle":
            return None
        present = {sid: number for sid, number in self.numbers.items()
                   if (peer := room.members.get(self.seats[sid])) is not None and peer.sid == sid
                   and getattr(peer.conn, "coop", False) is True}
        if present == self.present:
            return None
        self.present = present
        for votes in (self.picks, self.entries):
            for sid in votes.keys() - present.keys():
                votes.pop(sid)
        if self._unanimous():
            try:
                return self._resolve_vote(room, capacity)
            except BridgeError:
                # A removed film may need restoring. Never prevent departure.
                pass
        return False

    def _unanimous(self):
        return bool(self.picks) and self.picks.keys() == self.present.keys() and len(set(self.picks.values())) == 1

    def apply(self, member, args, capacity):
        room, sid = member.room, member.sid
        op = check(args, self.state(member), room.owner is member)
        if op == "cancel":
            self.reset()
        elif op == "start":
            existing = {it["id"] for it in room.items}
            if any(i not in existing for row in args["layers"] for i in row["ids"]):
                raise BridgeError("COOP_MISSING", "影片已离开片单，请重新排片")
            self.reset()
            self.layers = [dict(kind=row["kind"], ids=row["ids"][:]) for row in args["layers"]]
            for peer in [member, *room.members.values()]:
                if peer.sid and peer.sid not in self.seats and getattr(peer.conn, "coop", False) is True:
                    self.seats[peer.sid] = peer.name
                    self.numbers[peer.sid] = len(self.seats)
            self.present = self.numbers.copy()
            self.level, self.phase = 1, "choosing"
        elif op == "pick":
            choice = args["choice"]
            if self.picks.get(sid) == choice:
                return None
            if sid in self.picks and not self.limit.allow(now()):
                raise BridgeError("BUSY", "请稍后再改票")
            previous = self.picks.copy()
            self.picks[sid] = choice
            if self._unanimous():
                try:
                    return self._resolve_vote(room, capacity)
                except BridgeError:
                    self.picks = previous
                    raise
        elif op == "submit":
            self.entries[sid] = (args["url"], args.get("title", ""))
        elif op == "resolve":
            return self._resolve_vote(room, capacity)
        elif op == "complete":
            self._turn()
            if self.level == len(self.layers):
                self.phase = "finished"
            else:
                self.level += 1
                self.phase = "choosing"
                if self.layers[self.level - 1]["kind"] == "rest":
                    self.phase = "resting"
                    self.path.append(dict(level=self.level, kind="rest", selected=None, skipped=[], result=None))
        else:
            raise BridgeError("BAD_REQUEST", "互动消息不修改投票状态")
        return False

    def _resolve_vote(self, room, capacity):
        row = self.layers[self.level - 1]
        kind, ids = row["kind"], row["ids"]
        lookup = {item["id"]: item for item in room.items}
        result = None
        if kind == "blind":
            item = self._draw(ids, lookup, room)
        elif kind == "fork":
            weights = list(map(len, self._voters()))
            if any(weight and ident not in lookup for weight, ident in zip(weights, ids)):
                raise BridgeError("COOP_MISSING", "选中的影片已离开片单，请还原、改票或取消路线")
            result = draw(weights)
            item = lookup.get(ids[result["winner"] - 1])
        else:
            item = lookup.get(ids[0])
        if not item:
            raise BridgeError("COOP_MISSING", "待选影片不可用，请还原片单或重新排片")
        changed = self._stage(room, room.items, capacity, item, lookup)
        self.path.append(dict(level=self.level, kind=kind, selected=item["id"],
                              skipped=[i for i in ids if i != item["id"]] if kind == "fork" else [],
                              result=result))
        self._turn()
        self.phase = "watching"
        return changed


def valid_result(r, ids, selected):
    if not isinstance(r, dict):
        return False
    weights, winner, seed = r.get("weights"), r.get("winner"), r.get("seed")
    return (isinstance(weights, list) and len(weights) == len(ids)
            and all(_number(n, 0, 50) for n in weights) and sum(weights) <= 50
            and _number(winner, 1, len(ids)) and weights[winner - 1] > 0 and ids[winner - 1] == selected
            and _number(seed, 0, 2**31 - 1) and type(r.get("steps")) is int
            and type(r.get("duration_ms")) is int and r == _animation(weights, winner, seed))


def _valid_path(data):
    path, layers, level, phase = (data[k] for k in ("path", "layers", "level", "phase"))
    if not isinstance(path, list) or len(path) != level - (phase == "choosing"):
        return False
    reserved = {ident for layer in layers for ident in layer["ids"]}
    for i, (step, row) in enumerate(zip(path, layers), 1):
        if (not isinstance(step, dict) or step.keys() != {"level", "kind", "selected", "skipped", "result"}
                or not _number(step["level"], i, i) or step["kind"] != row["kind"]):
            return False
        kind, ids, selected = row["kind"], row["ids"], step["selected"]
        if kind == "rest":
            if selected is not None:
                return False
        elif not _id(selected, False):
            return False
        elif kind == "blind":
            if selected in reserved:
                return False
            reserved.add(selected)
        elif selected not in ids:
            return False
        if kind == "fork":
            if (not valid_result(step["result"], ids, selected)
                    or step["skipped"] != [n for n in ids if n != selected]
                    or not all(_id(n, False) for n in step["skipped"])):
                return False
        elif step["skipped"] != [] or step["result"] is not None:
            return False
    if phase == "watching" and path[-1]["kind"] == "fork":
        return (data["result"] == path[-1]["result"]
                and valid_result(data["result"], layers[level - 1]["ids"],
                                  path[-1]["selected"]))
    return data["result"] is None


def read_state(data):
    """An invalid network projection is ignored, never passed through to a webview."""
    if not isinstance(data, dict) or data.keys() != {
            "phase", "round", "level", "me", "eligible", "seats", "layers", "votes", "voters",
            "picked", "pool", "submitted", "path", "result"}:
        return None
    phase, level, layers = data["phase"], data["level"], data["layers"]
    if (phase not in (*ACTIVE, "idle", "finished") or not isinstance(data["round"], str)
            or not _TURN.fullmatch(data["round"]) or not isinstance(data["seats"], list)
            or len(data["seats"]) > 50):
        return None
    if phase == "idle":
        if not _number(level, 0, 0) or layers != [] or data["seats"]:
            return None
    elif (not valid_layers(layers, public=True) or not _number(level, 1, len(layers))
          or not data["seats"] or (phase == "resting") != (layers[level - 1]["kind"] == "rest")
          or phase == "finished" and level != len(layers)):
        return None
    if (type(data["submitted"]) is not bool or not _number(data["pool"], 0, MAX_POOL)
            or data["submitted"] and (not data["me"] or not data["pool"])):
        return None
    row = layers[level - 1] if phase == "choosing" else None
    n = len(row["ids"]) if row and row["kind"] == "fork" else 0
    if data["pool"] and (not row or row["kind"] != "blind"):
        return None
    return data if valid_votes(data, n) and _valid_path(data) else None


def valid_votes(data, n):
    """Validate the shared public projection of seats and one vote per member."""
    if not isinstance(data["seats"], list) or len(data["seats"]) > 50:
        return False
    seats, names = set(), set()
    for person in data["seats"]:
        if not isinstance(person, dict) or person.keys() != {"seat", "name"}:
            return False
        name = person["name"]
        # The server truncates *after* stripping. An internal space may end
        # up at the right boundary of a valid, truncated display name.
        if (not _number(person["seat"], 1, 50) or person["seat"] in seats
                or not isinstance(name, str) or not 0 < len(name) <= MAX_NAME
                or not name.strip() or name.rstrip() != clean_text(name, MAX_NAME) or name in names):
            return False
        seats.add(person["seat"])
        names.add(person["name"])
    me = data["me"]
    if ((me is not None and (not _number(me, 1, 50) or me not in seats))
            or data["eligible"] is not (me is not None)):
        return False
    if any(not isinstance(data[k], list) or len(data[k]) != n for k in ("votes", "voters")):
        return False
    seen = set()
    picked = None
    for i, (count, group) in enumerate(zip(data["votes"], data["voters"]), 1):
        if not _number(count, 0, 50) or not isinstance(group, list) or count != len(group):
            return False
        for seat in group:
            if not _number(seat, 1, 50) or seat not in seats or seat in seen:
                return False
            seen.add(seat)
            if seat == me:
                picked = i
    if data["picked"] != picked or (picked is not None and type(data["picked"]) is not int):
        return False
    return True


def report(state, items):
    if not read_state(state) or state["phase"] != "finished":
        raise BridgeError("COOP_PHASE", "完成地图后可以导出战报")
    by_id = {item["id"]: item for item in items}

    def label(ident):
        return _public_label(by_id.get(ident, {})) or "影片已隐藏"

    lines = ["# 今晚的放映地图", "", "## 走过的路线", ""]
    missed = []
    for step, layer in zip(state["path"], state["layers"]):
        level, kind = step["level"], step["kind"]
        line = f"- 第 {level} 站 · {KINDS[kind]}"
        if kind != "rest":
            line += " · " + label(step["selected"])
        if kind == "fork":
            r = step["result"]
            line += "（第 %d 项，票数 %s）" % (r["winner"], " / ".join(map(str, r["weights"])))
            for ident in step["skipped"]:
                missed.append(f"- 第 {level} 站 · 第 {layer['ids'].index(ident) + 1} 项 · {label(ident)}")
        lines.append(line)
    lines += ["", "## 遗憾岔路", ""] + (missed or ["本次没有错过的岔路。"])
    return "\n".join(lines) + "\n"
