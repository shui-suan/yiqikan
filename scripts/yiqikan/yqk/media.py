# -*- coding: utf-8 -*-
"""Media helpers: URL normalisation, trusted domains, local file lookup."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import stat
import time
import urllib.request
from collections import deque
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

from .common import as_int, bare_filename

log = logging.getLogger("yiqikan.media")

_URL = re.compile(r"^https?://", re.IGNORECASE)
# Generic media URLs can be signed over the exact request target. Do not
# parse/reassemble their query or rewrite already escaped bytes.
_URL_SAFE = "/?:;@&=+$,-_.!~*'()[]%"


def is_url(text) -> bool:
    return isinstance(text, str) and bool(_URL.match(text.strip()))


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
    query = parse_qs(parts.query, keep_blank_values=True)

    if host == "bilibili.com" or host.endswith(".bilibili.com"):
        m = re.match(r"^/video/(BV[0-9A-Za-z]{10}|av\d+)", parts.path, re.IGNORECASE)
        if m:
            vid = m.group(1)
            vid = "BV" + vid[2:] if vid[:2].lower() == "bv" else vid.lower()
            out = "https://www.bilibili.com/video/%s/" % vid
            p = (query.get("p") or [""])[0]
            if p.isdigit() and int(p) > 1:
                out += "?p=%d" % int(p)
            return out
        m = re.match(r"^/bangumi/play/((?:ep|ss)\d+)", parts.path, re.IGNORECASE)
        if m:
            return "https://www.bilibili.com/bangumi/play/%s" % m.group(1).lower()

    if host in ("youtu.be", "www.youtu.be"):
        vid = parts.path.strip("/").split("/")[0]
        if vid:
            return "https://www.youtube.com/watch?v=%s" % vid
    if host == "youtube.com" or host.endswith(".youtube.com"):
        vid = None
        if parts.path == "/watch":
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
    return not is_url(path) and \
        os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(target))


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


class _StopOutside(urllib.request.HTTPRedirectHandler):
    """Follows a short link only as long as it stays with the shortener."""

    target = None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_short_link(newurl):
            self.target = newurl
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def expand_short_url(url: str, timeout=6.0) -> str:
    """Where does a b23.tv link lead (blocking)? The site behind it is not
    contacted: the user may not have agreed to it yet. Returns the link itself
    when it does not say."""
    stop = _StopOutside()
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
            for d in self.known_dirs + self.media_dirs:
                p = os.path.join(d, name)
                if self._matches(p, size):
                    return p
        if time.monotonic() - self._index_time > self.REBUILD_EVERY or want not in self._index:
            if time.monotonic() - self._index_time > 2.0:
                self._rebuild()
        paths = self._index.get(want, ())
        if isinstance(paths, str):
            paths = (paths,)
        return next((p for p in paths if self._matches(p, size)), None)

    def invalidate(self):
        self._index_time = 0.0

    def _rebuild(self):
        index = {}
        count = 0
        for root in self.known_dirs + self.media_dirs:
            if not os.path.isdir(root):
                continue
            base_depth = root.rstrip("\\/").count(os.sep)
            for dirpath, dirnames, filenames in os.walk(root):
                if dirpath.count(os.sep) - base_depth >= self.MAX_DEPTH:
                    dirnames[:] = []
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "$"))]
                for fn in filenames:
                    key = self._key(fn)
                    path = os.path.join(dirpath, fn)
                    previous = index.setdefault(key, path)
                    # Most names are unique. Only allocate a list for collisions.
                    if isinstance(previous, list):
                        previous.append(path)
                    elif previous != path:
                        index[key] = [previous, path]
                    count += 1
                if count > self.MAX_FILES:
                    break
            if count > self.MAX_FILES:
                log.warning("media folders hold more than %d files, index truncated", self.MAX_FILES)
                break
        self._index = index
        self._index_time = time.monotonic()
        log.info("indexed %d files", len(index))
