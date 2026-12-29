# -*- coding: utf-8 -*-
"""Protocol helpers shared by the companion (client) and the server.

Wire format: one JSON object per line, UTF-8, every object has a string
field "t" (message type). See PROTOCOL.md for the full list of messages.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import time
from urllib.parse import unquote, urlsplit

PROTO_VERSION = 1
APP_VERSION = "0.20.0"
MAX_LINE = 64 * 1024          # longest accepted protocol line (bytes)
DEFAULT_PORT = 8999
MAX_NAME = 32
MAX_ROOM = 64
MAX_CHAT = 500
MAX_URI = 2000
MAX_FILENAME = 255
MAX_TITLE = 200

# Control characters and bidi overrides are removed from any text that is
# shown to other people (names, chat, titles).
# A JSON string may contain an unpaired surrogate. Keep text sent to mpv
# and WebView encodable as UTF-8, without stripping valid emoji.
_CTRL = re.compile("[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_URL_RE = re.compile(r"^https?://[^\s/?#]+", re.IGNORECASE)
# From a drive letter or a network share to the end: file names may contain
# spaces, brackets and commas, so there is no telling where the path stops.
_PATH_RE = re.compile(r'(?:(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/])[^\r\n"<>|]*')


class BridgeError(Exception):
    """A request that cannot be carried out. `code` is for programs (see
    BRIDGE_PROTOCOL.md), `message` is shown to the user. `local` is the same
    text for the mpv window only, with a file name the user may want to hide
    from everything outside of it."""

    def __init__(self, code, message, local=None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.local = local or message
        self.extra = extra

    def as_dict(self):
        return dict(self.extra, code=self.code, message=without_paths(self.message))


def now() -> float:
    """Monotonic clock used for every timestamp on the wire."""
    return time.monotonic()


def encode(msg: dict) -> bytes:
    return (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    obj = json.loads(line.decode("utf-8"))
    if not isinstance(obj, dict) or not isinstance(obj.get("t"), str):
        raise ValueError("bad message")
    return obj


def auth_digest(password: str, nonce: str) -> str:
    """Challenge response: the password itself never goes over the wire."""
    return hmac.new(password.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()


def clean_text(value, maxlen: int) -> str:
    if not isinstance(value, str):
        return ""
    return _CTRL.sub(" ", value).strip()[:maxlen]


def without_paths(text: str) -> str:
    """Safety net for text that leaves the bridge: no paths of this computer."""
    return _PATH_RE.sub("（本机路径）", text)


def as_number(value):
    """Finite wire number. Monotonic system time has no duration ceiling."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        v = float(value)
    except OverflowError:
        return None
    return v if math.isfinite(v) else None


def as_pos(value):
    """Validate a playback position or duration in seconds."""
    v = as_number(value)
    return v if v is not None and 0 <= v <= 1e7 else None


def as_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


# The hall is an optional protocol-1 extension. Rebuild both messages from
# bounded fields on BOTH sides. Never forward e.g. supplied names or URLs.
def _hall_key(value):
    # UI packs are keyed by plain JS object properties. Lowercase letters
    # already exclude all inherited keys except this one. This applies to
    # action/costume ids, never to a viewer's display name.
    return (isinstance(value, str) and value != "constructor"
            and re.fullmatch("[a-z]{1,16}", value) is not None)


def hall_look(value):
    if not isinstance(value, dict):
        return None
    kind, hue = value.get("kind"), as_number(value.get("hue"))
    if not _hall_key(kind) or hue is None or not 0 <= hue <= 360:
        return None
    look = {"kind": kind, "hue": round(hue, 2)}
    if kind == "own":
        art = value.get("art")
        if not isinstance(art, str) or not re.fullmatch("[0-9a-f]{32}", art):
            return None
        look["art"] = art
    return look


def hall_act(msg, members):
    action, target = msg.get("a"), msg.get("to")
    if not _hall_key(action):
        return None
    if action != "point":
        if target is None:
            return {"a": action}
        if isinstance(target, str) and target in members:
            return {"a": action, "to": target}
        return None
    if msg.get("on") is False:
        return {"a": "point", "on": False, "pts": []}
    pts = msg.get("pts")
    if msg.get("on") is not True or not isinstance(pts, list) or not 1 <= len(pts) <= 12:
        return None
    result = []
    for pair in pts:
        if not isinstance(pair, list) or len(pair) != 2:
            return None
        x, y = map(as_number, pair)
        if x is None or y is None or not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        result.append([round(x, 4), round(y, 4)])
    return {"a": "point", "on": True, "pts": result}


class RateLimit:
    """A small token bucket with no timers or background work while idle."""

    def __init__(self, rate, burst):
        self.rate = rate
        self.tokens = self.burst = burst
        self.at = now()

    def allow(self, t):
        self.tokens = min(self.burst, self.tokens + max(0, t - self.at) * self.rate)
        self.at = t
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def fmt_time(sec) -> str:
    if sec is None:
        return "--:--"
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%d:%02d" % (m, s)


def room_title(value, uri=None):
    """Optional room metadata must not be a filesystem or transport address."""
    title = clean_text(value, MAX_TITLE)
    if (title.startswith(("/", "\\")) or "://" in title or without_paths(title) != title
            or uri and "?" in title and title in uri):
        return ""
    return title


def bare_filename(name):
    """A room may name a file but may never choose its directory."""
    return (isinstance(name, str) and 0 < len(name) <= MAX_FILENAME
            and name == clean_text(name, MAX_FILENAME)
            and not name.endswith(".") and not any(c in name for c in '/\\:*?"<>|'))


_TWITCH_ROUTES = frozenset("""
    activation bits browse clip clips collections dashboard directory downloads
    drops embed friends inventory jobs login messages moderator p partners
    payments prime products search settings signup store subscriptions team
    turbo user videos wallet watchparty
""".split())


def live_page(uri):
    """Public channel endpoints, never individual videos or archived /live/IDs."""
    if not isinstance(uri, str):
        return False
    try:
        parts = urlsplit(uri)
        if (parts.scheme not in ("http", "https") or parts.username is not None
                or parts.port not in (None, 80, 443)):
            return False
        host = parts.hostname
        if host == "live.bilibili.com":
            return bool(re.fullmatch(r"/(?:(?:blanc|h5)/)?[1-9][0-9]{0,18}/?", parts.path))
        if host in ("twitch.tv", "www.twitch.tv", "m.twitch.tv"):
            channel = re.fullmatch(r"/([A-Za-z0-9_]{1,25})/?", parts.path)
            return bool(channel and channel[1].lower() not in _TWITCH_ROUTES)
        if host in ("www.youtube.com", "m.youtube.com", "youtube.com"):
            if "%2f" in parts.path.lower():
                return False  # encoded characters must not create a /live route
            return bool(re.fullmatch(r"/(?:@[\w.-]{1,50}|channel/UC[\w-]{22}|(?:user|c)/[\w.-]{1,64})/live/?",
                                     unquote(parts.path)))
        return False
    except ValueError:
        return False


def validate_item(raw):
    """Validate a playlist item coming from the network.

    Two kinds exist:
      {"kind": "url",  "uri": "https://..."}
      {"kind": "file", "name": "video.mkv", "size": 123, "dur": 1420.5}
    A file item is a bare file name, never a path: every client looks the
    name up inside its own media folders.
    """
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    if kind == "url":
        # one character more than allowed: a longer address is refused, a
        # shortened one would silently point somewhere else
        uri = clean_text(raw.get("uri"), MAX_URI + 1)
        if len(uri) > MAX_URI or not _URL_RE.match(uri) or " " in uri:
            return None
        item = {"kind": "url", "uri": uri}
    elif kind == "file":
        name = raw.get("name")
        if not bare_filename(name):
            return None
        item = {"kind": "file", "name": name}
        size = as_int(raw.get("size"))
        if size is not None and 0 <= size < 2 ** 53:
            item["size"] = size
    else:
        return None
    dur = as_pos(raw.get("dur"))
    if dur:
        item["dur"] = round(dur, 3)
    title = room_title(raw.get("title"), item.get("uri"))
    if title:
        item["title"] = title
    return item


def item_key(item):
    if item.get("kind") == "url":
        return ("url", item.get("uri", ""))
    return ("file", item.get("name", "").lower())


def same_item(first, second):
    """Older clients only supplied a name. Prefer byte length when both know it."""
    return (item_key(first) == item_key(second)
            and (first.get("kind") == "url" or first.get("size") is None
                 or second.get("size") is None or first["size"] == second["size"]))


_WEB_ADDRESS = re.compile(r"""https?://[^\s"'<>（）]+""", re.I)


def web_label(uri, title=None):
    """For display only. A signed request target is not a human-readable title."""
    def domain(address):
        try:
            return urlsplit(address).hostname or "在线视频"
        except (ValueError, TypeError):
            return "在线视频"

    if not isinstance(title, str) or not title or "?" in title and title in uri:
        return domain(uri)
    # Some demuxers supply the entire URL with an extra prefix or suffix.
    if "://" in title:
        return _WEB_ADDRESS.sub(lambda m: domain(m[0]), title)
    return title


def report_label(item):
    """Use the public queue entry, never a local path or redirected media URL."""
    return web_label(item["uri"]) if item["kind"] == "url" else item["name"]


def item_label(item) -> str:
    if not item:
        return "（无）"
    if item.get("kind") == "url":
        return web_label(item.get("uri") or "", item.get("title"))
    if item.get("title"):
        return item["title"]
    name = item.get("name", "")
    if name.startswith("#"):
        return "（隐藏的文件名）"
    return name
