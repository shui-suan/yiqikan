"""Extract public video references from pasted text. No I/O or trust decisions."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qs, urlsplit

from .common import BridgeError, MAX_URI, live_page
from .media import host_of, is_short_link, normalize_url
from .public_list import public_url

MAX_TEXT = 8192
MAX_BATCH_TEXT = 16384
MAX_LINKS = 50
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]{0,15}://", re.I | re.ASCII)
_START = re.compile(r"(?<![a-z0-9_\-.:/@\\%=&?])(?:https?://|b23\.tv/|"
                    r"(?:(?:www|m)\.)?(?:bilibili\.com|youtu\.be|youtube\.com|twitch\.tv)/)", re.I | re.ASCII)
_BV = re.compile(r"(?<![a-z0-9_./@\\%=&?])BV[a-z0-9]{10}(?![a-z0-9_])", re.I | re.ASCII)
_END = re.compile(r"""[\s"'<>“”‘’【】《》「」『』，。！？（）、；：…]""")
_YT = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}


def _public(raw):
    """Rebuild from public IDs only. In particular, do not dereference b23.tv here."""
    if len(raw) > MAX_URI or "\\" in raw:
        return None
    parts = urlsplit(raw)
    host, path = parts.netloc.lower(), parts.path
    if (parts.scheme not in ("http", "https") or not host or host != parts.hostname
            or not host.isascii() or not path.startswith("/")):
        return None
    url = "https://" + host + path
    query = parse_qs(parts.query.replace("&amp;", "&"), keep_blank_values=True, max_num_fields=64)
    if host == "b23.tv" and re.fullmatch(r"/[-_a-zA-Z0-9]{1,64}/?", path):
        return url
    if live_page(url):
        return normalize_url(url)
    if host in ("twitch.tv", "www.twitch.tv", "m.twitch.tv") and re.fullmatch(r"/videos/[1-9][0-9]{0,18}/?", path):
        return "https://www.twitch.tv" + path.rstrip("/")
    if host in _YT:
        playlist = query.get("list", [])
        keep = len(playlist) == 1 and re.fullmatch(r"PL[-_a-zA-Z0-9]{16,32}", playlist[0])
        if path == "/playlist" and keep and not host.endswith("youtu.be"):
            return "https://www.youtube.com/playlist?list=" + playlist[0]
        if path == "/watch" and len(query.get("v", [])) == 1:
            url += "?v=" + query["v"][0]
        watch = public_url(url)
        if watch and keep:
            return watch + "&list=" + playlist[0]
        return watch
    if host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com", "player.bilibili.com"):
        if path.lower().startswith("/bangumi/") and not re.fullmatch(
                r"/bangumi/play/(?:ep|ss)[1-9][0-9]{0,18}/?", path, re.I | re.ASCII):
            return None
        part = query.get("p", []) + query.get("page", [])
        if part and (len(part) != 1 or not re.fullmatch(r"[0-9]{1,6}", part[0]) or not int(part[0])):
            return None
        return public_url(normalize_url(raw))
    return None


def extract(text):
    error = BridgeError("INVALID_MEDIA", "未识别到可用的公开视频链接，请单独粘贴网址")
    if (type(text) is not str or not 1 <= len(text) <= MAX_TEXT
            or any(unicodedata.category(c) in ("Cc", "Cs", "Cf") and c not in "\r\n\t" for c in text)):
        raise error
    starts = list(_START.finditer(text))
    schemes = list(_SCHEME.finditer(text))
    if len(starts) > 1 or len(schemes) > 1:
        raise BridgeError("MULTIPLE_LINKS", "检测到多个链接，请一次粘贴一个")
    if schemes and (not starts or schemes[0].start() != starts[0].start()):
        raise error
    if starts:
        ref = starts[0]
        prefix = "" if schemes else "https://"
    else:
        matches = list(_BV.finditer(text))
        if len(matches) > 1:
            raise BridgeError("MULTIPLE_LINKS", "检测到多个 BV 号，请一次粘贴一个")
        if not matches or "\\" in text or "//" in text:
            raise error
        ref = matches[0]
        prefix = "https://www.bilibili.com/video/"
    raw = _END.split(text[ref.start():], 1)[0].rstrip(".,;!)]}")
    try:
        url = _public(prefix + raw)
    except (ValueError, UnicodeError):
        raise error from None
    if not url:
        raise error
    return {"url": url, "host": host_of(url), "short": is_short_link(url)}


_REFERENCE = re.compile(_START.pattern + "|" + _BV.pattern, re.I | re.ASCII)
_CLOCK = re.compile(r"(?:(\d{1,3})h)?(?:(\d{1,3})m)?(?:(\d{1,6})s)?", re.I | re.ASCII)
_SEPARATOR = re.compile(_END.pattern + r"|[,;](?=(?:https?://|BV[a-z0-9]{10}\b|b23\.tv/))", re.I)


def _seconds(parts):
    # Accept one explicit seek point, never an opaque fragment or playlist index.
    values = []
    for s in (parts.query, parts.fragment):
        q = parse_qs(s.replace("&amp;", "&"), keep_blank_values=True, max_num_fields=64)
        values.extend(q.get("start", []) + q.get("t", []))
    if len(values) != 1:
        return 0
    value = values[0]
    if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,3})?", value):
        n = float(value)
    elif match := _CLOCK.fullmatch(value):
        n = sum(int(v or 0) * scale for v, scale in zip(match.groups(), (3600, 60, 1)))
    else:
        return 0
    return n if 0 < n <= 604800 else 0


def batch_url(url):
    """Canonical video and short-link IDs only. Never widen the public-file whitelist."""
    from .browser_series import browser_url
    if isinstance(url, str) and re.fullmatch(r"https://b23\.tv/[-_a-zA-Z0-9]{1,64}", url):
        return url
    return browser_url(url)


def extract_batch(text):
    if (type(text) is not str or not 1 <= len(text) <= MAX_BATCH_TEXT
            or any(unicodedata.category(c) in ("Cc", "Cs", "Cf") and c not in "\r\n\t\u200d" for c in text)):
        raise BridgeError("INVALID_MEDIA", "请粘贴不超过 16384 字的分享文案")
    rows, skipped, count = {}, 0, 0
    for token in _SEPARATOR.split(text):
        token = re.sub(r"^\(?[0-9]{1,3}[.):]", "", token)
        match = _REFERENCE.search(token)
        if not match:
            continue
        # Consume an entire URL once. Do not fish IDs out of paths, credentials
        # or nested redirect queries even when the outer domain is rejected.
        if any(c in token[:match.start()] for c in r":/\@%=?&#") or _SCHEME.search(token, match.end()):
            skipped += 1
            continue
        raw = token[match.start():].rstrip(".,;!)]}")
        if match[0][:2].lower() == "bv":
            raw = "https://www.bilibili.com/video/" + raw
        elif not _SCHEME.match(raw):
            raw = "https://" + raw
        try:
            url = _public(raw)
            if url and is_short_link(url):
                url = url.rstrip("/")
            if url and url.startswith("https://www.youtube.com/watch?"):
                url = url.partition("&list=")[0]
            if not url or batch_url(url) != url:
                skipped += 1
                continue
            start = 0 if live_page(url) else _seconds(urlsplit(raw))
        except (ValueError, UnicodeError):
            skipped += 1
            continue
        count += 1
        if count > MAX_LINKS:
            raise BridgeError("LINK_LIMIT", "一次最多提取 50 条链接，请分批粘贴")
        row = rows.setdefault(url, {"url": url, "title": "", "short": is_short_link(url)})
        if start and "start_pos" not in row:
            row["start_pos"] = start
    if not rows:
        raise BridgeError("INVALID_MEDIA", "没有可加入的公开视频，请检查链接或 BV 号")
    return list(rows.values()), count - len(rows), skipped
