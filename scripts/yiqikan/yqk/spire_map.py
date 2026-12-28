"""A short optional screening route. No network, file or player access here.

Rooms deal only in their existing numeric playlist IDs and explicitly submitted
public video pages. Solo games take local IDs and never enter the wire protocol.
"""
from __future__ import annotations

from collections import Counter
import re
import secrets
import unicodedata

from . import ballot
from .common import BridgeError, RateLimit, now

HOST_OPS = ("start", "resolve", "complete", "cancel")
REWARDS = {"watch": "star", "fork": "compass", "blind": "moon"}
NAMES = {"watch": "放映", "fork": "岔路", "blind": "盲盒"}
TREASURES = {"star": "星章", "compass": "罗盘", "moon": "月石"}
MAX_POOL = 12
_TURN = re.compile(r"[0-9a-f]{16}")
_LOCAL = re.compile(r"[a-zA-Z0-9_.-]{1,128}")


def _id(value, local):
    if local:
        return isinstance(value, str) and bool(_LOCAL.fullmatch(value))
    return type(value) is int and 0 < value < 2**53


def _number(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def _layers(rows, local, hidden=False):
    if not isinstance(rows, list) or not 3 <= len(rows) <= 5:
        return False
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"kind", "ids"} or not isinstance(row["ids"], list):
            return False
        kind, ids = row["kind"], row["ids"]
        if not isinstance(kind, str) or kind not in REWARDS:
            return False
        if kind == "blind":
            if (hidden and ids) or len(ids) > MAX_POOL or (local and not hidden and not ids):
                return False
        elif len(ids) != (2 if kind == "fork" else 1):
            return False
        for ident in ids:
            if not _id(ident, local) or ident in seen:
                return False
            seen.add(ident)
    return True


def validate(args, local=False):
    if not isinstance(args, dict) or not isinstance(args.get("round"), str) or not _TURN.fullmatch(args["round"]):
        raise BridgeError("BAD_REQUEST", "请带上本层路线标识")
    op = args.get("op")
    fields = args.keys() - {"op", "round"}
    if op in ("resolve", "complete", "cancel") and not fields:
        return op
    if op == "start" and fields == {"layers"} and _layers(args["layers"], local):
        return op
    if op == "pick" and fields == {"choice"} and _number(args["choice"], 1, 2):
        return op
    if op == "submit" and not local and not fields - {"url", "title"}:
        # Use the existing ballot allowlist for public video pages.
        ballot.validate(dict(args, anonymous=True))
        return op
    raise BridgeError("BAD_REQUEST", "请检查路线、片单条目和操作参数")


def check(command, state, owner, local=False):
    """Client preflight. Authoritative checks also run on the room server."""
    op = validate(command, local)
    if op in HOST_OPS and not owner:
        raise BridgeError("FORBIDDEN", "只有房主可推进放映路线")
    if state["round"] != command["round"]:
        raise BridgeError("STALE_SPIRE", "这一层已经变更，请重新确认")
    phase = state["phase"]
    if op == "cancel":
        return op
    if op == "start":
        if phase not in ("idle", "finished"):
            raise BridgeError("SPIRE_ACTIVE", "请先完成或取消当前路线")
    elif op == "complete":
        if phase != "watching":
            raise BridgeError("SPIRE_PHASE", "请先决定本层影片")
    elif phase != "choosing":
        raise BridgeError("SPIRE_PHASE", "当前没有待选的影片")
    else:
        kind = state["layers"][state["level"] - 1]["kind"]
        if op in ("submit", "pick") and not state["eligible"]:
            raise BridgeError("SPIRE_SPECTATOR", "开局后加入的成员可旁观本轮")
        if ((op == "pick" and kind != "fork") or (op == "submit" and kind != "blind")):
            raise BridgeError("SPIRE_PHASE", "本层不支持这个操作")
        if op == "submit" and (state["submitted"] or state["pool"] >= MAX_POOL):
            raise BridgeError("SPIRE_FULL", "每人每层限投一部，盲盒最多放 12 部")
        if op == "resolve" and ((kind == "blind" and not state["pool"])
                                or (kind == "fork" and not any(state["votes"]))):
            raise BridgeError("SPIRE_EMPTY", "请先投票或往盲盒里放入一部影片")
    return op


def _inventory():
    return dict.fromkeys(TREASURES, 0)


def read_state(data, local=False):
    """Accept only bounded public fields, even from a different server build."""
    if not isinstance(data, dict) or data.keys() != {
            "phase", "round", "level", "eligible", "layers", "votes", "picked", "submitted", "pool", "path", "relics"}:
        return None
    phase, level, layers, path = data["phase"], data["level"], data["layers"], data["path"]
    votes, picked, relics = data["votes"], data["picked"], data["relics"]
    if (not isinstance(data["round"], str) or not _TURN.fullmatch(data["round"])
            or phase not in ("idle", "choosing", "watching", "finished")
            or type(data["eligible"]) is not bool or type(data["submitted"]) is not bool
            or not isinstance(votes, list) or len(votes) != 2 or not all(_number(n, 0, 50) for n in votes)
            or sum(votes) > 50 or not _number(data["pool"], 0, MAX_POOL)
            or picked is not None and (not _number(picked, 1, 2) or not votes[picked - 1])
            or not data["eligible"] and (picked is not None or data["submitted"])
            or not isinstance(path, list) or not isinstance(relics, dict)
            or not all(_number(v, 0, 5) for v in relics.values())):
        return None
    if phase == "idle":
        if layers != [] or not _number(level, 0, 0) or data["eligible"]:
            return None
    elif (not _layers(layers, local, hidden=True) or not _number(level, 1, len(layers))
          or phase == "finished" and level != len(layers)):
        return None
    pending = layers[level - 1]["kind"] if phase == "choosing" else None
    if (pending != "fork" and any(votes) or pending != "blind" and data["pool"]
            or data["submitted"] and not data["pool"] or len(path) != level - (phase == "choosing")):
        return None
    collected = _inventory()
    used = {i for row in layers for i in row["ids"]}
    for i, step in enumerate(path, 1):
        if not isinstance(step, dict) or step.keys() != {"level", "kind", "selected", "skipped", "reward"}:
            return None
        kind, ids = layers[i - 1]["kind"], layers[i - 1]["ids"]
        selected, skipped = step["selected"], step["skipped"]
        if (not _number(step["level"], i, i) or step["kind"] != kind or not _id(selected, local)
                or ids and selected not in ids):
            return None
        if kind == "fork":
            if not _id(skipped, local) or skipped not in ids or skipped == selected:
                return None
        elif skipped is not None:
            return None
        if kind == "blind":
            if selected in used:
                return None
            used.add(selected)
        reward = None if phase == "watching" and i == level else REWARDS[kind]
        if reward != step["reward"]:
            return None
        if reward:
            collected[reward] += 1
    return data if collected == relics else None


def _public_label(item):
    """Only a short, plain title from a canonical public page may enter a receipt."""
    if item.get("kind") != "url" or item.get("local_no_export"):
        return ""
    title = item.get("title", "")
    try:
        ballot.validate(dict(op="submit", round="0" * 16, url=item.get("uri"), title=title))
    except BridgeError:
        return ""
    text = unicodedata.normalize("NFKC", title)
    if len(text) > 60 or not all(c.isalnum() or c in " 《》、，。！？·" for c in text):
        return ""
    return text


def report(state, items=None):
    if not isinstance(state, dict) or state.get("phase") != "finished":
        raise BridgeError("SPIRE_PHASE", "完成整条放映路线后可导出战报")
    local = read_state(state) is None
    if local and read_state(state, local=True) is None:
        raise BridgeError("BAD_REQUEST", "放映路线记录不完整")
    lookup = {it["id"]: it for it in (items or []) if isinstance(it, dict) and _id(it.get("id"), local)}

    def label(ident):
        return _public_label(lookup.get(ident, {})) or "影片已隐藏"

    lines = ["# 今晚的放映路线", "", "## 走过的路线", ""]
    missed = []
    for step, layer in zip(state["path"], state["layers"]):
        i, kind, selected = step["level"], step["kind"], step["selected"]
        line = "第 %d 层 · %s" % (i, NAMES[kind])
        if kind == "fork":
            line += "（%s）" % ("左" if selected == layer["ids"][0] else "右")
            missed.append("- 第 %d 层 · %s路 · %s" % (
                i, "右" if selected == layer["ids"][0] else "左", label(step["skipped"])))
        lines.append("- %s · %s · 获得%s" % (line, label(selected), TREASURES[step["reward"]]))
    lines += ["", "## 遗憾岔路", ""] + (missed or ["本次没有错过的岔路。"])
    lines += ["", "## 今晚的收藏", "",
              " · ".join("%s × %d" % (name, state["relics"][key]) for key, name in TREASURES.items()), ""]
    return "\n".join(lines)


class Spire:
    """A route is in memory only. No client snapshot carries unopened entries."""

    def __init__(self):
        self.limit = RateLimit(8, 16)
        self.reset()

    def reset(self):
        self.phase = "idle"
        self.turn = secrets.token_hex(8)
        self.level = 0
        self.layers = []
        self.path = []
        self.seats = {}
        self.picks = {}
        self.entries = {}
        self.relics = _inventory()

    def state(self, member=None):
        # A reconnect can recover one seat, never give a replacement its vote.
        eligible = (None in self.seats if member is None
                    else member.sid in self.seats and self.seats[member.sid] == member.name)
        sid = member.sid if member is not None else None
        votes = Counter(self.picks.values())
        pool = len(self.entries)
        if self.phase == "choosing" and self.layers[self.level - 1]["kind"] == "blind":
            pool += len(self.layers[self.level - 1]["ids"])
        return dict(phase=self.phase, round=self.turn, level=self.level, eligible=eligible,
                    layers=[dict(kind=row["kind"], ids=[] if row["kind"] == "blind" else row["ids"].copy())
                            for row in self.layers],
                    votes=[votes[1], votes[2]], picked=self.picks.get(sid) if eligible else None,
                    submitted=eligible and sid in self.entries, pool=pool,
                    path=[step.copy() for step in self.path], relics=self.relics.copy())

    def solo(self, command, items):
        """Apply one local move. The caller handles playback of the selected ID."""
        self._apply(None, command, items, None)
        return self.state()

    def apply(self, member, args, capacity):
        """Return None on a retry, True on playlist change, False on route-only change."""
        return self._apply(member, args, member.room.items, capacity)

    def _apply(self, member, args, items, capacity):
        local = member is None
        sid = None if local else member.sid
        room = None if local else member.room
        op = check(args, self.state(member), local or member is room.owner, local)
        if op == "pick" and self.picks.get(sid) == args["choice"]:
            return None
        # First votes are bounded by the frozen seats, even in a full room.
        # Throttle changes only, so the first 16 voters cannot lock others out.
        if not local and op == "pick" and sid in self.picks and not self.limit.allow(now()):
            raise BridgeError("BUSY", "投票繁忙，请稍后重试")
        if op == "cancel":
            self.reset()
        elif op == "start":
            valid = {item["id"] for item in items}
            if not all(i in valid for row in args["layers"] for i in row["ids"]):
                raise BridgeError("SPIRE_MISSING", "路线中有影片已离开片单，请重新选择")
            self.reset()
            self.phase = "choosing"
            self.level = 1
            self.layers = [dict(kind=row["kind"], ids=row["ids"].copy()) for row in args["layers"]]
            self.seats[sid] = None if local else member.name
            if not local:
                for peer in room.members.values():
                    if peer.sid and getattr(peer.conn, "spire", False) is True:
                        self.seats.setdefault(peer.sid, peer.name)
        elif op == "submit":
            # Do not reveal duplicate submissions via an error/changed count.
            # Deduplication is private and deferred until draw time.
            self.entries[sid] = (args["url"], args.get("title", ""))
        elif op == "pick":
            self.picks[sid] = args["choice"]
        elif op == "resolve":
            return self._resolve(room, items, capacity)
        elif op == "complete":
            # Only the host confirms completion. EOF is not authoritative
            # because the group can pause, switch sources and watch privately.
            step = self.path[-1]
            step["reward"] = REWARDS[step["kind"]]
            self.relics[step["reward"]] += 1
            self.turn = secrets.token_hex(8)
            if self.level == len(self.layers):
                self.phase = "finished"
            else:
                self.level += 1
                self.phase = "choosing"
        return False

    def _draw(self, ids, items, room):
        """Each available seed/page gets one chance. Unchosen pages never leave this object."""
        candidates = {}
        for ident in ids:
            item = items.get(ident)
            if item:
                candidates.setdefault(item.get("uri") or ident, item)
        if room is not None and self.entries:
            reserved = {i for layer in self.layers for i in layer["ids"]}
            reserved.update(step["selected"] for step in self.path)
            reserved.add(room.current)
            by_url = {i["uri"]: i for i in items.values() if i["kind"] == "url"}
            for url, title in self.entries.values():
                row = by_url.get(url)
                if row is None:
                    row = dict(kind="url", uri=url, id=room.next_id, by="盲盒")
                    if title:
                        row["title"] = title
                elif row["id"] in reserved:
                    continue
                candidates.setdefault(url, row)
        return secrets.choice(list(candidates.values())) if candidates else None

    def _resolve(self, room, items, capacity):
        row = self.layers[self.level - 1]
        kind, ids = row["kind"], row["ids"]
        lookup = {item["id"]: item for item in items}
        skipped = None
        if kind == "blind":
            item = self._draw(ids, lookup, room)
        elif kind == "fork":
            votes = Counter(self.picks.values())
            index = 1 if votes[2] > votes[1] else 0  # ties go left
            item = lookup.get(ids[index])
            skipped = ids[1 - index]
        else:
            item = lookup.get(ids[0])
        if item is None:
            raise BridgeError("SPIRE_MISSING", "待选影片已不可用，请还原片单、重新投票或取消路线")
        selected = item["id"]
        changed = self._stage(room, items, capacity, item, lookup)
        self.path.append(dict(level=self.level, kind=kind, selected=selected, skipped=skipped, reward=None))
        self.picks.clear()
        self.entries.clear()
        self.phase = "watching"
        self.turn = secrets.token_hex(8)
        return changed

    @staticmethod
    def _stage(room, items, capacity, item, lookup):
        """Only a confirmed winner can move. Preserve the order of every other film."""
        selected = item["id"]
        changed = False
        if room is not None and selected != room.current:
            # Atomic staging. A full playlist leaves this vote intact and
            # cannot reveal a private submission by changing the route.
            staged = [it for it in items if it["id"] != selected]
            after = next((i + 1 for i, it in enumerate(staged) if it["id"] == room.current), 0)
            staged.insert(after, item)
            if len(staged) > capacity or not room.fits(staged):
                raise BridgeError("PLAYLIST_FULL", "房间片单已满，腾出位置后再开牌")
            changed = staged != items
            room.items = staged
            if selected not in lookup:
                room.next_id += 1
        return changed
