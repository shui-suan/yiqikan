"""Blocking, anonymous metadata lookup for standard public watch pages."""
from __future__ import annotations

from collections import OrderedDict
from html.parser import HTMLParser
from http.client import HTTPSConnection
import json
import re
from threading import Lock
from urllib.parse import quote, urlsplit

from .common import live_page, now
from .danmaku import UA
from .public_list import public_url, safe_title


TIMEOUT = 4
MAX_BYTES = 128 * 1024
MAX_HEAD = 32 * 1024
_BILI = "https://www.bilibili.com/video/"
_BANGUMI = "https://www.bilibili.com/bangumi/play/"
_YOUTUBE = "https://www.youtube.com/watch?v="
_TWITCH = "https://www.twitch.tv/"
# Separate title-only allowlist. Never expand the public playlist export policy.
_TWITCH_URL = re.compile(
    r"(?i:https?://(?:(?:www|m)\.)?twitch\.tv/)([a-zA-Z0-9_]{1,25}|videos/[1-9][0-9]{0,18})/?",
    re.ASCII)
_END_HEAD = re.compile(b"</head>", re.IGNORECASE)
_BILI_PICTURE = re.compile(
    r"https?://(i[012]\.hdslb\.com)(/bfs/(?:(?:archive|bangumi(?:/image)?)/[a-f0-9]{40}"
    r"|storyff/[a-z0-9]{20,48}_firsti)\.(?:jpg|png|jpeg))", re.ASCII)
_COVERS = OrderedDict()
_LOCK = Lock()


def _remember_cover(key, *pictures):
    """Keep only fixed CDN paths from an ID-matched metadata response, never a raw URL."""
    for raw in pictures:
        if not isinstance(raw, str) or not (match := _BILI_PICTURE.fullmatch(raw)):
            continue
        with _LOCK:
            _COVERS[key] = (now() + 1800, (match[1], match[2] + "@320w_180h_1c.jpg"))
            _COVERS.move_to_end(key)
            if len(_COVERS) > 200:
                _COVERS.popitem(last=False)
        break


def cover_source(url, *, cached_only=False):
    """On-demand only. A recent title lookup already supplied the Bilibili picture."""
    key = public_key(url)
    if key.startswith(_YOUTUBE):
        # Never use oEmbed thumbnail_url or any publisher-chosen request target.
        return "i.ytimg.com", "/vi/" + key[len(_YOUTUBE):] + "/mqdefault.jpg"
    if not key.startswith((_BILI, _BANGUMI)):
        return None
    with _LOCK:
        expires, source = _COVERS.get(key, (0, None))
        if expires > now():
            return source
    if cached_only:
        return None
    # Already-titled and user-selected room entries have no local metadata.
    fetch_title(key)
    with _LOCK:
        expires, source = _COVERS.get(key, (0, None))
        return source if expires > now() else None


def public_key(url) -> str:
    """Validate the entire original link before discarding anything."""
    key = public_url(url) or ""
    if key.startswith((_BILI, _BANGUMI)):
        return key
    # public_url also maps short links, live and embedded players to /watch.
    if key.startswith(_YOUTUBE) and urlsplit(url).path.startswith(("/watch", "/shorts/")):
        return key
    if isinstance(url, str) and (match := _TWITCH_URL.fullmatch(url)):
        if match[1].startswith("videos/") or live_page(url):
            return _TWITCH + match[1].lower()
    return ""


class _TwitchHead(HTMLParser):
    """Read Open Graph fields in a complete head. No DOM, scripts or subrequests."""
    def __init__(self):
        super().__init__()
        self.tags = {}
        self.inside = self.done = False

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.inside = True
        elif self.inside and tag == "meta":
            values = dict(attrs)
            field = values.get("property")
            if field in ("og:site_name", "og:title", "og:type", "og:url"):
                if field in self.tags:
                    raise ValueError
                self.tags[field] = values.get("content")

    def handle_endtag(self, tag):
        if tag == "head" and self.inside:
            self.done = True
            self.inside = False


def _read(host, path):
    """One direct HTTPS request. No proxy, cookies or redirect handling."""
    headers = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if host == "api.bilibili.com":
        headers["Referer"] = "https://www.bilibili.com/"
    deadline = now() + TIMEOUT
    conn = HTTPSConnection(host, timeout=TIMEOUT)

    def update_timeout():
        left = deadline - now()
        if left <= 0:
            raise TimeoutError
        if conn.sock is not None:
            conn.sock.settimeout(left)

    try:
        conn.request("GET", path, headers=headers)
        update_timeout()
        with conn.getresponse() as res:
            html = host == "www.twitch.tv"
            mime = "text/html" if html else "application/json"
            if (res.status != 200 or res.headers.get_content_type() != mime
                    or res.getheader("Content-Encoding", "identity").lower() != "identity"
                    or not html and (res.length or 0) > MAX_BYTES):
                return {}
            body = bytearray()
            # Twitch's full page can be large. Consume only the bounded head,
            # never the body or linked scripts, even with chunked transfer.
            limit = MAX_HEAD if html else MAX_BYTES + 1
            while len(body) < limit:
                update_timeout()
                chunk = res.read1(min(16384, limit - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if html:
                    end = _END_HEAD.search(body, max(0, len(body) - len(chunk) - 6))
                    if end:
                        update_timeout()
                        parser = _TwitchHead()
                        parser.feed(body[:end.end()].decode("utf-8"))
                        return parser.tags if parser.done else {}
            if html or len(body) > MAX_BYTES or res.length or now() >= deadline:
                return {}
    finally:
        conn.close()
    return json.loads(body.decode("utf-8"))


def _bili_title(key):
    video, _, page = key[len(_BILI):].partition("/")
    field, value = ("bvid", video) if video.startswith("BV") else ("aid", video[2:])
    doc = _read("api.bilibili.com", f"/x/web-interface/view?{field}={value}")
    if type(doc.get("code")) is not int or doc["code"] != 0:
        return ""
    data = doc["data"]
    if str(data[field]) != value:
        return ""
    title = safe_title(data.get("title"), "")
    if not page:
        _remember_cover(key, data.get("pic"))
        return title
    number = int(page.removeprefix("?p="))
    part = data["pages"][number - 1]
    if type(part["page"]) is not int or part["page"] != number:
        return ""
    _remember_cover(key, part.get("first_frame"), data.get("pic"))
    label = safe_title(part.get("part"), "")
    if not title or not label:
        return ""
    text = label if title == label else f"{label} · {title}"
    return safe_title(f"P{number} · {text}", "")


def _bangumi_title(key):
    slug = key[len(_BANGUMI):]
    season, number = slug.startswith("ss"), slug[2:]
    field = "season_id" if season else "ep_id"
    doc = _read("api.bilibili.com", f"/pgc/view/web/season?{field}={number}")
    if type(doc.get("code")) is not int or doc["code"] != 0:
        return ""
    data = doc["result"]
    name = safe_title(data.get("title"), "")
    if season:
        if str(data.get("season_id")) != number:
            return ""
        _remember_cover(key, data.get("cover"))
        return name
    if not name:
        return ""
    # A season can include specials in a separate section. Never substitute
    # the first video if the requested episode was removed or unavailable.
    for section in [data, *(data.get("section") or [])]:
        for episode in section.get("episodes") or []:
            if str(episode.get("id") or episode.get("ep_id")) != number:
                continue
            _remember_cover(key, episode.get("cover"), data.get("cover"))
            label = safe_title(episode.get("title"), "")
            if label.isdecimal():
                label = f"第{label}集"
            detail = safe_title(episode.get("long_title"), "")
            if not label and not detail:
                return ""
            pieces = dict.fromkeys(part for part in (label, detail, name) if part)
            return safe_title(" · ".join(pieces), "")
    return ""


def fetch_title(key) -> str:
    """Run off the event loop. Never surface remote messages or errors."""
    key = public_key(key)
    try:
        if key.startswith(_BILI):
            return _bili_title(key)
        if key.startswith(_BANGUMI):
            return _bangumi_title(key)
        if key.startswith(_TWITCH):
            tags = _read("www.twitch.tv", "/" + key[len(_TWITCH):])
            expected = "video.other" if key.startswith(_TWITCH + "videos/") else "profile"
            if (tags.get("og:site_name") == "Twitch" and tags.get("og:url") == key
                    and tags.get("og:type") == expected):
                title = safe_title(tags.get("og:title"), "")
                return title if title.casefold() != "twitch" else ""
        if key.startswith(_YOUTUBE):
            path = "/oembed?url=" + quote(key, safe="") + "&format=json"
            doc = _read("www.youtube.com", path)
            if doc.get("type") == "video" and doc.get("provider_name") == "YouTube":
                return safe_title(doc.get("title"), "")
    except Exception:
        # Even TLS and JSON error strings may contain sensitive details.
        return ""
    return ""
