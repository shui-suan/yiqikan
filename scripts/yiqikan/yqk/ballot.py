"""Optional room ballot. Only submitted public video pages enter this module.

No resolver, disk, player or room clock. The standalone server needs common.py
only. The same small schema is checked on both sides of the connection.
"""
from __future__ import annotations

import re
import secrets
import unicodedata
from collections import Counter

from .common import BridgeError, MAX_NAME, RateLimit, clean_text, now, room_title

MAX_CHOICES = 12
HOST_OPS = ("start", "reveal", "cancel")
# Canonical VOD pages only. No fragments, trackers, credentials, live URLs,
# direct media, redirectors, user-specified origins or arbitrary query strings.
_PAGE = re.compile(
    r"https://www\.(?:bilibili\.com/(?:video/(?:BV[0-9A-Za-z]{10}|av[1-9][0-9]{0,18})/"
    r"(?:\?p=(?:[2-9]|[1-9][0-9]{1,5}))?|bangumi/play/(?:ep|ss)[1-9][0-9]{0,18})"
    r"|youtube\.com/watch\?v=[-_A-Za-z0-9]{11})")
_PRIVATE = re.compile(r"[/:\\<>@&=?%]|[a-z0-9][.。][a-z0-9]|[a-z0-9_-]{32,}"
                      r"|邀请码|连接码|密码|yqk\s*\d+\s*[-‐‑‒–—−]|bearer\s+\S", re.I)
_TURN = re.compile("[0-9a-f]{16}")


def _valid_movie(url, title):
    if (not isinstance(url, str) or len(url) > 100 or not _PAGE.fullmatch(url)
            or not isinstance(title, str) or len(title) > 60 or room_title(title, url) != title):
        return False
    normalized = unicodedata.normalize("NFKC", title)
    return (not _PRIVATE.search(normalized) and
            not any(unicodedata.category(c) in ("Cc", "Cs", "Cf", "Zl", "Zp") for c in normalized))


def _turn(value):
    return isinstance(value, str) and bool(_TURN.fullmatch(value))


def _choice(value):
    return type(value) is int and 1 <= value <= MAX_CHOICES


def validate(args):
    """Whitelist fields before sending, then again before applying on the server."""
    op = args.get("op")
    extra = args.keys() - {"op", "round"}
    if _turn(args.get("round")):
        if op in HOST_OPS and not extra:
            return op
        if op in ("pick", "ban") and extra == {"id"} and _choice(args["id"]):
            return op
        if (op == "submit" and not extra - {"url", "title", "anonymous"}
                and type(args.get("anonymous", True)) is bool
                and _valid_movie(args.get("url"), args.get("title", ""))):
            return op
    raise BridgeError("BAD_REQUEST", "请核对选片参数，仅接受不带跟踪参数的 B 站或 YouTube 点播页和简短片名")


def check(command, state, owner, current):
    """Reject known-invalid choices locally, then repeat against authoritative state."""
    op = validate(command)
    if op in HOST_OPS and not owner:
        raise BridgeError("FORBIDDEN", "只有房主可以管理选片回合")
    if command["round"] != state["round"]:
        raise BridgeError("STALE_BALLOT", "选片回合已变化，请刷新后重试")
    if op == "start":
        if state["phase"] == "open":
            raise BridgeError("BALLOT_OPEN", "已有一轮选片正在进行")
    elif op != "cancel" and state["phase"] != "open":
        raise BridgeError("STALE_BALLOT", "本轮选片未开放")
    elif op not in HOST_OPS:
        if not state["eligible"]:
            raise BridgeError("BALLOT_SPECTATOR", "本轮已开始，请等下一轮参与")
        items = state["items"]
        if op == "submit":
            if state["submitted"] or len(items) >= MAX_CHOICES:
                raise BridgeError("BALLOT_FULL", "每人可投稿一次，候选池最多 12 部")
            if current == command["url"] or any(i["url"] == command["url"] for i in items):
                raise BridgeError("BALLOT_DUPLICATE", "这部影片正在播放或已经入选")
        elif command["id"] > len(items) or items[command["id"] - 1]["banned"]:
            raise BridgeError("BALLOT_UNAVAILABLE", "候选不存在或已被否决")
        elif op == "ban" and state["banned"]:
            raise BridgeError("BALLOT_BAN_USED", "本轮否决机会已用过")
    return op


def read_state(data):
    """Keep anonymous fields, unexpected metadata and oversized payloads out of the UI."""
    if (not isinstance(data, dict) or data.keys() != {"phase", "round", "eligible", "submitted",
            "picked", "banned", "winner", "items"} or data["phase"] not in ("idle", "open", "revealed")
            or not _turn(data["round"]) or type(data["eligible"]) is not bool
            or not isinstance(data["items"], list) or len(data["items"]) > MAX_CHOICES
            or (data["phase"] == "idle" and data["items"])
            or (data["phase"] != "revealed" and data["winner"] is not None)):
        return None
    for key in ("submitted", "picked", "banned", "winner"):
        value = data[key]
        if value is not None and (not _choice(value) or value > len(data["items"])):
            return None
    for index, row in enumerate(data["items"], 1):
        if (not isinstance(row, dict) or row.keys() != {"id", "url", "title", "by", "votes", "banned"}
                or not _choice(row["id"]) or row["id"] != index
                or not _valid_movie(row["url"], row["title"])
                or type(row["votes"]) is not int or not 0 <= row["votes"] <= 50
                or type(row["banned"]) is not bool):
            return None
        author = row["by"]
        if author is not None and (not author or author != clean_text(author, MAX_NAME)):
            return None
    return data


class Ballot:
    """One frozen electorate, one submission, one mutable pick and one veto per seat."""

    def __init__(self):
        self.limit = RateLimit(8, 16)
        self.reset()

    def reset(self):
        self.phase = "idle"
        self.turn = secrets.token_hex(8)
        self.seats = {}
        self.rows = []
        self.picks = {}
        self.bans = {}
        self.submitted = {}
        self.winner = None

    def _eligible(self, member):
        # A TCP reconnect preserves votes. Rejoining with a new nickname or
        # a new SID cannot mint another seat after submissions become visible.
        return self.seats.get(member.sid) == member.name

    def state(self, member):
        sid = member.sid if self._eligible(member) else None
        counts = Counter(self.picks.values())
        items = [dict(id=i, url=row["url"], title=row["title"], votes=counts[i],
                      by=row["author"] if self.phase == "revealed" or not row["hidden"] else None,
                      banned=i in self.bans.values()) for i, row in enumerate(self.rows, 1)]
        return dict(phase=self.phase, round=self.turn, eligible=sid is not None,
                    submitted=self.submitted.get(sid), picked=self.picks.get(sid),
                    banned=self.bans.get(sid), winner=self.winner, items=items)

    def apply(self, member, args, capacity):
        """Return None for retries, True for a queue change, False for a vote only."""
        room, sid = member.room, member.sid
        current = room.find(room.current) if room.current is not None else -1
        op = check(args, self.state(member), room.owner is member,
                   room.items[current].get("uri") if current >= 0 else None)
        if op == "pick" and self.picks.get(sid) == args["id"]:
            return None
        # Invalid commands, retries or a crowd voting at once must not prevent
        # the host from cancelling/revealing. A per-connection cap also applies.
        if op not in HOST_OPS and not self.limit.allow(now()):
            raise BridgeError("BUSY", "投票繁忙，请稍后重试")
        if op == "cancel":
            self.reset()
        elif op == "start":
            self.reset()
            self.phase = "open"
            self.seats[sid] = member.name
            for peer in room.members.values():
                if peer.sid and getattr(peer.conn, "ballot", False) is True:
                    self.seats.setdefault(peer.sid, peer.name)
        elif op == "reveal":
            return self._reveal(room, capacity)
        elif op == "submit":
            self.rows.append(dict(url=args["url"], title=args.get("title", ""), author=member.name,
                                  hidden=args.get("anonymous", True)))
            self.submitted[sid] = len(self.rows)
        else:
            index = args["id"]
            if op == "pick":
                self.picks[sid] = index
            else:
                self.bans[sid] = index
                self.picks = {s: i for s, i in self.picks.items() if i != index}
        return False

    def _reveal(self, room, capacity):
        # Pick the first submitted positive leader. Banning removes its votes.
        counts = Counter(self.picks.values())
        winner = max(sorted(counts), key=counts.get, default=None)
        changed = False
        if winner is not None:
            row = self.rows[winner - 1]
            staged = room.items.copy()
            existing = next((it for it in staged if it.get("uri") == row["url"]), None)
            if existing is None:
                item = dict(kind="url", uri=row["url"], id=room.next_id, by=row["author"])
                if row["title"]:
                    item["title"] = row["title"]
            elif existing["id"] == room.current:
                # The host already started the winner during voting.
                item = None
            else:
                staged.remove(existing)
                item = existing
            if item is not None:
                after = next((i + 1 for i, it in enumerate(staged) if it["id"] == room.current), 0)
                staged.insert(after, item)
                if len(staged) > capacity or not room.fits(staged):
                    raise BridgeError("PLAYLIST_FULL", "房间片单已满，腾出位置后再开牌")
                changed = staged != room.items
                room.items = staged
                if existing is None:
                    room.next_id += 1
        self.winner = winner
        self.phase = "revealed"
        self.turn = secrets.token_hex(8)
        return changed
