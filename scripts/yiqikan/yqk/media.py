# -*- coding: utf-8 -*-
"""Media helpers: URL normalisation, trusted domains, local file lookup."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import stat
import time
from collections import deque
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

from .common import MAX_TITLE, as_int, bare_filename, item_label, live_page

log = logging.getLogger("yiqikan.media")

_URL = re.compile(r"^https?://", re.IGNORECASE)
# Generic media URLs can be signed over the exact request target. Do not
# parse/reassemble their query or rewrite already escaped bytes.
_URL_SAFE = "/?:;@&=+$,-_.!~*'()[]%"


def is_url(text) -> bool:
    return isinstance(text, str) and bool(_URL.match(text.strip()))


EXTRACTOR_HINT = "缺少在线解析组件 yt-dlp.exe，请在插件中心安装或修复，也可运行 Setup.cmd 后重开一起看。"


def missing_extractor(url, *, failure=None):
    """Only the Windows host makes this decision. Keep raw media and
    extensionless streams playable even on a machine without yt-dlp."""
    if os.environ.get("YQK_DESKTOP_YTDLP") != "missing" or not is_url(url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = parts.path.lower().rstrip("/")
    if path.endswith((".m3u8", ".mpd", ".flv", ".ts", ".mp4", ".mkv", ".webm", ".mp3", ".m4a",
                      ".mov", ".avi", ".m4v", ".wmv", ".flac", ".wav", ".ogg", ".opus", ".aac")):
        return False
    if failure is not None:
        return "unrecognized file format" in str(failure).lower()
    if live_page(url):
        return True
    host = (parts.hostname or "").lower()
    if host in ("www.bilibili.com", "m.bilibili.com", "bilibili.com"):
        return path.startswith(("/video/", "/bangumi/play/", "/list/"))
    if host in ("www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube.com"):
        return path == "/watch" or path.startswith(("/shorts/", "/live/", "/embed/"))
    return host in ("youtu.be", "b23.tv", "player.bilibili.com", "www.twitch.tv", "twitch.tv", "m.twitch.tv")


_BILI_WATCH = re.compile(r"/video/(BV[0-9A-Za-z]{10}|av\d+)(?:/(?:index_(\d+)\.html|p(\d+)))?/?",
                         re.I | re.ASCII)


def _bili_video(parts):
    """Read the part before removing tracking parameters, as in desktop/app/ui/links.js."""
    host = parts.hostname or ""
    if host != "bilibili.com" and not host.endswith(".bilibili.com"):
        return None
    watch = _BILI_WATCH.fullmatch(parts.path)
    embed = host == "player.bilibili.com" and parts.path == "/player.html"
    if not watch and not embed and not parts.path.startswith("/list/"):
        return None
    # Some browser drag payloads use HTML entities even in text/uri-list.
    # Decode only for Bilibili watch pages. Signed direct links stay byte-exact.
    query = parse_qs(re.sub(r"&amp;", "&", parts.query, flags=re.I), keep_blank_values=True)
    if watch:
        vid = watch[1]
    else:
        vid = (query.get("bvid") or [""])[0]
        if not re.fullmatch(r"BV[0-9A-Za-z]{10}", vid, re.I | re.ASCII):
            aid = (query.get("aid") or [""])[0]
            if not re.fullmatch(r"[0-9]+", aid):
                return None
            vid = "av" + aid
    vid = "BV" + vid[2:] if vid[:2].lower() == "bv" else vid.lower()
    suffix = (watch[2] or watch[3]) if watch else ""
    value = (query.get("p") or query.get("page") or [suffix])[0] or ""
    digits = value.lstrip("0")
    part = int(digits) if re.fullmatch(r"[0-9]{1,16}", digits) else 1
    return vid, part if part < 2**53 else 1


_PART_LABEL = re.compile(r"(?<![a-z0-9])p0*([1-9][0-9]*)", re.I)


def desktop_label(item, label=None):
    """Show the chosen part without changing stored titles or exposing a URL."""
    if label is None:
        label = item_label(item)
    uri = item.get("uri") if item and item.get("kind") == "url" else None
    if not uri or "bilibili.com" not in uri.lower():
        return label
    try:
        parts = urlsplit(uri)
    except ValueError:
        return label
    video = _bili_video(parts)
    if not video or video[1] == 1:
        return label
    part = video[1]
    # yt-dlp already supplies a p02-style part label for many resolved titles.
    # Match the whole number once; compiling one regexp per episode is
    # particularly costly when the first search spans hundreds of parts.
    if any(match[1] == str(part) for match in _PART_LABEL.finditer(label)):
        return label
    if label == parts.hostname:
        label = "B站视频"
    return ("P%d · %s" % (part, label))[:MAX_TITLE]


def normalize_url(url: str) -> str:
    """Canonical form used to compare and share online videos.

    Bilibili keeps the BV/av id and the part number (p), YouTube keeps the
    video id. Other request targets keep every parameter, in order.
    """
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower()

    if host == "bilibili.com" or host.endswith(".bilibili.com"):
        if live_page(url):
            # The public room number is sufficient to share a broadcast.
            return "https://live.bilibili.com/" + parts.path.rstrip("/").rsplit("/", 1)[-1]
        video = _bili_video(parts)
        if video:
            vid, part = video
            return "https://www.bilibili.com/video/%s/" % vid + ("?p=%d" % part if part > 1 else "")
        m = re.match(r"^/bangumi/play/((?:ep|ss)\d+)", parts.path, re.IGNORECASE)
        if m:
            return "https://www.bilibili.com/bangumi/play/%s" % m.group(1).lower()

    if live_page(url):
        # A public channel link does not require referral or session parameters.
        if host.endswith("twitch.tv"):
            return "https://www.twitch.tv/" + parts.path.strip("/").lower()
        return "https://www.youtube.com" + quote(parts.path.rstrip("/"), safe=_URL_SAFE)
    if host in ("youtu.be", "www.youtu.be"):
        vid = parts.path.strip("/").split("/")[0]
        if vid:
            return "https://www.youtube.com/watch?v=%s" % vid
    if host == "youtube.com" or host.endswith(".youtube.com"):
        vid = None
        if parts.path == "/watch":
            query = parse_qs(parts.query, keep_blank_values=True)
            vid = (query.get("v") or [None])[0]
        else:
            m = re.match(r"^/(?:shorts|live|embed)/([\w-]{6,})", parts.path)
            if m:
                vid = m.group(1)
        if vid:
            return "https://www.youtube.com/watch?v=%s" % vid

    return urlunsplit((parts.scheme.lower(), parts.netloc,
                       quote(parts.path or "/", safe=_URL_SAFE),
                       quote(parts.query, safe=_URL_SAFE), ""))


def same_target(path, target) -> bool:
    """Do two addresses / file paths mean the same video?"""
    if not path or not target:
        return False
    if is_url(target):
        return is_url(path) and normalize_url(path) == normalize_url(target)
    if is_url(path):
        return False
    a, b = os.path.abspath(path), os.path.abspath(target)
    if os.path.normcase(a) == os.path.normcase(b):
        return True
    if os.name == "nt" and ("~" in a or "~" in b):
        from .local_video import local_path_key
        return local_path_key(a) == local_path_key(b)
    return False


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_trusted(url, domains, extra=()) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    if not host:
        return False
    for d in list(domains) + list(extra):
        d = d.lower().strip().lstrip(".")
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def is_short_link(url) -> bool:
    """A link that does not tell where it leads."""
    return host_of(url) == "b23.tv"


def expand_short_url(url: str, timeout=6.0) -> str:
    """Where does a b23.tv link lead (blocking)? The site behind it is not
    contacted: the user may not have agreed to it yet. Returns the link itself
    when it does not say."""
    # Defer the HTTP stack until a background worker actually needs it.
    import urllib.request

    class StopOutside(urllib.request.HTTPRedirectHandler):
        target = None

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not is_short_link(newurl):
                self.target = newurl
                return None
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    stop = StopOutside()
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.build_opener(stop).open(req, timeout=timeout):
            pass
    except Exception as e:
        if stop.target is None:
            log.info("could not expand short link: %s", type(e).__name__)
    return stop.target if is_url(stop.target) else url


def confirmed_host(payload, url):
    """The site the user has agreed to, for this one request: the one named in
    the question (trust_host), otherwise the one in the address itself. None
    without a confirmation. If the video turns out to be somewhere else, the
    user has to be asked again."""
    if payload.get("trust_once") is not True:
        return None
    host = payload.get("trust_host")
    return host.lower() if isinstance(host, str) and host else host_of(url)


def privacy_name(name: str, mode: str) -> str:
    if mode == "hash":
        return "#" + hashlib.sha256(name.lower().encode("utf-8")).hexdigest()[:16]
    return name


class FileFinder:
    """Finds a playlist file item (bare name) inside the media folders."""

    MAX_DEPTH = 5
    MAX_FILES = 60000
    REBUILD_EVERY = 15.0

    def __init__(self, media_dirs, privacy="raw"):
        self.media_dirs = [d for d in media_dirs if d]
        self.known_dirs = []
        self._recent = deque(maxlen=128)
        self.privacy = privacy
        self._index = {}
        self._index_time = 0.0
        self._generation, self._indexed = 0, -1

    def note_path(self, path):
        full = os.path.abspath(path)
        d = os.path.dirname(full)
        # Explicitly shared paths can be outside configured folders and too new
        # for the index, especially when the incoming name is a privacy alias.
        hint = (self._key(os.path.basename(full)), full)
        if hint in self._recent:
            self._recent.remove(hint)
        self._recent.appendleft(hint)
        if d and d not in self.known_dirs:
            self.known_dirs.insert(0, d)
            del self.known_dirs[20:]
            self.invalidate()

    def _key(self, name):
        return privacy_name(name, self.privacy).lower()

    @staticmethod
    def _matches(path, size):
        try:
            info = os.stat(path)
        except (ValueError, OSError):
            return False
        return stat.S_ISREG(info.st_mode) and (size is None or size == info.st_size)

    def find(self, name, size=None):
        """Blocking. Only resolve bare room names, inside our own search roots."""
        if not bare_filename(name) or (size is not None and (as_int(size) is None or size < 0)):
            return None
        want = name.lower()
        for key, path in tuple(self._recent):
            if key == want and self._matches(path, size):
                return path
        if not name.startswith("#"):
            for d in self._roots():
                p = os.path.join(d, name)
                if self._matches(p, size):
                    return p
        age = time.monotonic() - self._index_time
        if (self._generation != self._indexed or age > self.REBUILD_EVERY
                or (age > 2.0 and want not in self._index)):
            self._rebuild()
        paths = self._index.get(want, ())
        if isinstance(paths, str):
            paths = (paths,)
        return next((p for p in paths if self._matches(p, size)), None)

    def invalidate(self):
        # A directory can be added while the existing walk is still running.
        # Mark its generation stale even if that walk publishes afterwards.
        self._generation += 1

    def _roots(self):
        seen = set()
        for root in self.known_dirs + self.media_dirs:
            canonical = os.path.normcase(os.path.abspath(root))
            if canonical not in seen:
                seen.add(canonical)
                yield root

    def _files(self):
        # Keep the usual precedence (explicit roots first, parent before
        # children). scandir yields one entry at a time even for a huge folder.
        seen = {}
        stack = [(root, 0) for root in reversed(list(self._roots()))]
        while stack:
            root, depth = stack.pop()
            key = os.path.normcase(os.path.abspath(root))
            before = seen.get(key)
            if before is not None and before <= depth:
                continue
            seen[key] = depth
            children = []
            try:
                with os.scandir(root) as entries:
                    for entry in entries:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if (depth < self.MAX_DEPTH and not entry.name.startswith((".", "$"))
                                        and not (hasattr(entry, "is_junction") and entry.is_junction())):
                                    children.append((entry.path, depth + 1))
                            elif before is None and entry.is_file():
                                yield entry.name, entry.path
                        except OSError:
                            continue
            except (OSError, ValueError):
                continue
            stack.extend(reversed(children))

    def _rebuild(self):
        generation = self._generation
        index = {}
        for count, (fn, path) in enumerate(self._files()):
            if count == self.MAX_FILES:
                log.warning("media folders hold more than %d files, index truncated", self.MAX_FILES)
                break
            key = self._key(fn)
            previous = index.setdefault(key, path)
            # Most names are unique. Only allocate a list for collisions.
            if isinstance(previous, list):
                previous.append(path)
            elif previous != path:
                index[key] = [previous, path]
        self._index = index
        self._indexed = generation
        self._index_time = time.monotonic()
        log.info("indexed %d files", len(index))
