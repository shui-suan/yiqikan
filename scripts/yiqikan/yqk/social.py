"""Two optional, in-memory activities. No filenames, network or player access."""
from __future__ import annotations

import re
import secrets
import unicodedata

from .common import BridgeError, MAX_NAME, RateLimit, clean_text, now
from .spire_map import _public_label

MOODS = {"love": "喜欢", "laugh": "笑了", "moved": "感动", "wow": "惊喜", "think": "回味", "calm": "平静"}
MAX_PATH = 50
_TURN = re.compile("[0-9a-f]{16}")
_PRIVATE = re.compile(
    r"[<>/\\=@\u2044\u2215]|%[0-9a-f]{2}|&(?:#|[a-z0-9]+;)|\]\s*\("
    r"|[a-z]\.\w|\w\.[a-z]|[a-z0-9]。[a-z]{2,}\b"
    r"|[a-z_-]+\s*:|\d+\.\d+\.\d+|[a-z0-9_-]{32,}|邀请码|连接码|密码|口令"
    r"|yqk\s*\d+\s*[-‐‑‒–—−:]|bearer\s+\S", re.I)


def _text(value, *, limit=80):
    if (not isinstance(value, str) or not 1 <= len(value) <= limit or value != value.strip()
            or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp", "Cf") and c != "\u200d" for c in value)):
        return False
    check = unicodedata.normalize("NFKC", value)
    check = re.sub("[\u200d\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", check)
    # Keep the conservative scheme filter, but allow common soundtrack labels.
    check = re.sub(r"(?<![a-z0-9_-])(op|ed|ost|bgm)\s*:", r"\1 ", check, flags=re.I)
    return bool(check.strip()) and not _PRIVATE.search(check)


def _review(row):
    return isinstance(row.get("mood"), str) and row["mood"] in MOODS and _text(row.get("text"))


def _name(value):
    return (isinstance(value, str) and 0 < len(value) <= MAX_NAME and value.strip()
            and value.rstrip() == clean_text(value, MAX_NAME))


def _id(value):
    return type(value) is int and 0 < value < 2**53


def _token(value):
    return isinstance(value, str) and _TURN.fullmatch(value)


def read_state(kind, data):
    """Check an untrusted server snapshot before retaining or exposing it."""
    if not isinstance(data, dict) or not _token(data.get("round")) or type(data.get("eligible")) is not bool:
        return None
    phase, eligible, count = data.get("phase"), data["eligible"], data.get("count")
    if type(count) is not int or not 0 <= count <= 50:
        return None
    extra = data.keys() - {"round", "phase", "eligible", "count"}
    if kind == "afterglow":
        if extra != {"submitted", "cards", "item", "total"} or phase not in ("idle", "open", "revealed"):
            return None
        total, cards, item = data["total"], data["cards"], data["item"]
        if (type(total) is not int or not count <= total <= 50 or type(data["submitted"]) is not bool
                or data["submitted"] and (not eligible or not count)
                or not isinstance(cards, list) or len(cards) != (count if phase == "revealed" and eligible else 0)
                or phase == "idle" and (total or eligible or item is not None)
                or phase != "idle" and (not total or not _id(item))):
            return None
        for card in cards:
            if (not isinstance(card, dict) or card.keys() != {"by", "text", "mood"}
                    or not _name(card["by"]) or not _review(card)):
                return None
    elif kind == "chain":
        if extra != {"next", "path", "choices"} or phase not in ("idle", "active", "finished"):
            return None
        path, choices, who = data["path"], data["choices"], data["next"]
        if (not isinstance(path, list) or len(path) != count or phase == "idle" and path
                or phase == "active" and not _name(who)
                or phase != "active" and (eligible or who is not None or choices != [])
                or not isinstance(choices, list) or len(choices) > 1000 or not all(_id(i) for i in choices)):
            return None
        for step in path:
            if (not isinstance(step, dict) or step.keys() != {"id", "by"} or not _id(step["id"])
                    or not _name(step["by"])):
                return None
        if len({step["id"] for step in path}.union(choices)) != len(choices) + count:
            return None
    else:
        return None
    return data


def initial(kind, snapshot):
    # True advertises a negotiated state arriving in the following frame.
    # Empty dict is disabled for local calls until the full state validates.
    data = snapshot.get(kind)
    return {} if data is True else read_state(kind, data)


def summary(state):
    # Send only counts/status through shared plugin events. Full cards and
    # ordered lists are fetched once via a desktop-only get after a change.
    if state:
        return {k: v for k, v in state.items() if k not in ("cards", "path", "choices")}


def check(kind, args, state, owner, current, live):
    """Client preflight; run again against server-owned room and member state."""
    if not isinstance(args, dict) or not _token(args.get("round")):
        raise BridgeError("BAD_REQUEST", "请带上本轮标识")
    if args["round"] != state["round"]:
        raise BridgeError("STALE_SOCIAL", "本轮已经变化，请重新确认")
    op, phase = args.get("op"), state["phase"]
    extra = args.keys() - {"op", "round"}
    if op in ("start", "reveal", "finish", "skip", "cancel") and not owner:
        raise BridgeError("FORBIDDEN", "只有房主可管理本轮")
    if op == "cancel" and not extra:
        return op
    if kind == "afterglow":
        if op == "start" and extra == {"item"} and _id(args["item"]):
            if live or args["item"] != current or phase == "open":
                raise BridgeError("AFTERGLOW_PHASE", "请选择当前点播影片，并先结束上一轮盲评")
            return op
        if phase != "open":
            raise BridgeError("AFTERGLOW_PHASE", "当前没有开放的盲评")
        if op == "reveal" and not extra:
            return op
        if op == "submit" and extra == {"mood", "text"} and _review(args):
            if not state["eligible"] or state["submitted"]:
                raise BridgeError("AFTERGLOW_SEAT", "本轮仅开场成员可参与，每人一条短评")
            return op
        raise BridgeError("BAD_REQUEST", "请选择心情并填写 1 至 80 字单行短评，不含链接、标记或私密信息")
    if op == "start" and not extra:
        if phase == "active" or live:
            raise BridgeError("CHAIN_PHASE", "请先结束本轮接龙或退出直播")
        return op
    if phase != "active":
        raise BridgeError("CHAIN_PHASE", "当前没有开放的接龙")
    if op in ("finish", "skip") and not extra:
        return op
    if op == "pick" and extra == {"id"} and _id(args["id"]):
        if not state["eligible"]:
            raise BridgeError("CHAIN_TURN", "还没有轮到你接片")
        if args["id"] == current or args["id"] not in state["choices"]:
            raise BridgeError("CHAIN_CHOICE", "请选择开局时尚未接过的影片")
        return op
    raise BridgeError("BAD_REQUEST", "请检查接龙操作和影片编号")


def report(kind, state, items):
    """Local Markdown. Never include nicknames, room name, raw URLs or paths."""
    if read_state(kind, state) is None:
        raise BridgeError("BAD_REQUEST", "活动记录无效")
    if kind == "afterglow":
        if state["phase"] != "revealed" or not state["eligible"]:
            raise BridgeError("AFTERGLOW_PHASE", "本轮参与者可在揭晓后导出")
        lines = ["# 散场纪念", ""]
        for card in state["cards"]:
            note = re.sub(r"([\\*_\[\]()!#~|$@^&]|\x60)", r"\\\1", card["text"])
            lines.append("- %s · %s" % (MOODS[card["mood"]], note))
    else:
        if state["phase"] != "finished":
            raise BridgeError("CHAIN_PHASE", "本轮结束后可导出接龙片单")
        index = {i["id"]: i for i in items}
        lines = ["# 今晚的观影接龙", ""]
        for n, step in enumerate(state["path"], 1):
            label = _public_label(index.get(step["id"], {}))
            lines.append("%d. %s" % (n, label if _text(label) else "影片已隐藏"))
    return {"markdown": "\n".join(lines) + "\n"}


def _seats(room, feature):
    # Freeze a single seat per SID; a new connection with the same name alone
    # cannot take over a review or a turn. Keep the host first on reconnect.
    seats = {}
    for peer in (room.owner, *room.members.values()):
        if peer.sid and getattr(peer.conn, feature, False) is True:
            seats.setdefault(peer.sid, peer.name)
    return seats


class Afterglow:
    def __init__(self):
        self.reset()

    def reset(self):
        self.phase, self.turn = "idle", secrets.token_hex(8)
        self.item = self.selection = None
        self.seats, self.cards = {}, {}

    def state(self, peer):
        eligible = self.seats.get(peer.sid) == peer.name
        cards = []
        if self.phase == "revealed" and eligible:
            # Seat order, not submission order.
            cards = [self.cards[sid] for sid in self.seats if sid in self.cards]
        return dict(phase=self.phase, round=self.turn, item=self.item, eligible=eligible,
                    submitted=eligible and peer.sid in self.cards,
                    count=len(self.cards), total=len(self.seats), cards=cards)

    def start(self, room, automatic=False):
        if automatic and (getattr(room.owner.conn, "afterglow", False) is not True or room.live or room.current is None
                          or self.phase == "open" or room.selection_rev == self.selection):
            return False
        self.reset()
        self.item, self.selection = room.current, room.selection_rev
        self.phase = "open"
        self.seats = _seats(room, "afterglow")
        return True

    def apply(self, member, args):
        room = member.room
        op = check("afterglow", args, self.state(member), room.owner is member, room.current, room.live)
        if op == "cancel":
            self.reset()
        elif op == "start":
            self.start(room)
        else:
            if op == "submit":
                self.cards[member.sid] = dict(by=member.name, text=args["text"], mood=args["mood"])
            if op == "reveal" or len(self.cards) == len(self.seats):
                self.phase, self.turn = "revealed", secrets.token_hex(8)


class Chain:
    """A relay can reorder existing queue items, never select or open a source."""

    def __init__(self):
        self.limit = RateLimit(6, 12)
        self.reset()

    def reset(self):
        self.phase, self.turn = "idle", secrets.token_hex(8)
        self.seats, self.path, self.choices = {}, [], []
        self.next_sid = None

    def state(self, peer):
        return dict(phase=self.phase, round=self.turn, count=len(self.path),
                    next=self.seats.get(self.next_sid), path=self.path.copy(), choices=self.choices.copy(),
                    eligible=self.next_sid == peer.sid and self.seats.get(peer.sid) == peer.name)

    def advance(self, room):
        """Skip disconnected members. An original seat can rejoin on its next lap."""
        order = list(self.seats)
        cursor = order.index(self.next_sid) + 1
        for sid in order[cursor:] + order[:cursor]:
            peer = room.members.get(self.seats[sid])
            if peer and peer.sid == sid and getattr(peer.conn, "chain", False) is True:
                self.next_sid, self.turn = sid, secrets.token_hex(8)
                return
        self.reset()

    def apply(self, member, args):
        room = member.room
        op = check("chain", args, self.state(member), room.owner is member, room.current, room.live)
        changed = False
        if op == "cancel":
            self.reset()
        elif op == "start":
            ids = [it["id"] for it in room.items if it["id"] != room.current]
            if not ids:
                raise BridgeError("CHAIN_EMPTY", "请先在房间片单中准备待选影片")
            self.reset()
            self.phase = "active"
            self.seats = _seats(room, "chain")
            self.next_sid, self.choices = member.sid, ids
        elif op == "pick":
            idx = room.find(args["id"])
            if idx < 0:
                raise BridgeError("CHAIN_CHOICE", "该影片已离开片单")
            if not self.limit.allow(now()):
                raise BridgeError("BUSY", "操作过快，请稍后再试")
            picked = room.items.pop(idx)
            # Preserve the current movie and all previous picks. Do not change
            # playback even if the room had no current selection at all.
            anchors = {row["id"] for row in self.path}
            anchors.add(room.current)
            to = max((i + 1 for i, row in enumerate(room.items) if row["id"] in anchors), default=0)
            room.items.insert(to, picked)
            changed = to != idx
            self.path.append(dict(id=picked["id"], by=member.name))
            self.choices.remove(picked["id"])
        if op == "finish" or len(self.path) >= MAX_PATH:
            self.phase, self.turn = "finished", secrets.token_hex(8)
            self.next_sid, self.choices = None, []
        elif op in ("pick", "skip"):
            self.advance(room)
        return changed
