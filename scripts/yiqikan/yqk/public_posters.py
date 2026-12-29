"""Bounded, direct HTTPS cover fetches. Called only by local desktop workers."""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future
from http.client import HTTPSConnection
import re
from threading import Lock

from . import public_titles
from .common import RateLimit, now
from .danmaku import UA
from .preview import MAX_JPEG

TIMEOUT = 5
LIMIT = 48
_CACHE = OrderedDict()
_PENDING = {}
_GATE = RateLimit(2, 6)
_LOCK = Lock()
# FF00 is an escaped byte. Restart markers belong to the entropy-coded scan.
_END_SCAN = re.compile(rb"\xff[^\x00\xd0-\xd7]")


def public_key(uri) -> str:
    key = public_titles.public_key(uri)
    return key if key.startswith(("https://www.bilibili.com/", "https://www.youtube.com/watch?v=")) else ""


def _jpeg(raw):
    """Accept small 8-bit baseline/progressive JPEGs. Remove APP/EXIF and comments."""
    if not (4 < len(raw) <= MAX_JPEG and raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")):
        return None
    out = bytearray(raw[:2])
    i, components, scans = 2, 0, 0
    tables = set()
    while i + 1 < len(raw):
        if raw[i] != 255:
            return None
        marker = raw[i + 1]
        if marker == 255:
            i += 1
            continue
        if marker == 0xd9:
            if scans and i + 2 == len(raw):
                return bytes(out) + b"\xff\xd9"
            return None
        size = int.from_bytes(raw[i + 2:i + 4], "big")
        end = i + 2 + size
        if size < 2 or end > len(raw) - 2:
            return None
        if 0xe0 <= marker <= 0xef or marker == 0xfe:
            i = end
            continue
        if marker in (0xc0, 0xc2):
            if components or size < 11:
                return None
            components = raw[i + 9]
            height = int.from_bytes(raw[i + 5:i + 7], "big")
            width = int.from_bytes(raw[i + 7:i + 9], "big")
            if (raw[i + 4] != 8 or components not in (1, 3) or size != 8 + 3 * components
                    or not 1 <= width <= 320 or not 1 <= height <= 180):
                return None
        elif marker in (0xdb, 0xc4):
            tables.add(marker)
        elif marker == 0xda:
            if size < 8 or len(tables) != 2 or not 1 <= raw[i + 4] <= components or size != 6 + 2 * raw[i + 4]:
                return None
            following = _END_SCAN.search(raw, end)
            if not following or following.start() == end:
                return None
            end = following.start()
            scans += 1
        elif marker != 0xdd or size != 4:
            return None
        out.extend(raw[i:end])
        i = end
    return None


def _download(source, deadline):
    host, path = source
    remaining = deadline - now()
    if remaining <= 0:
        return None
    conn = HTTPSConnection(host, timeout=min(remaining, 4))
    try:
        conn.request("GET", path, headers={"User-Agent": UA, "Accept": "image/jpeg", "Accept-Encoding": "identity"})
        with conn.getresponse() as response:
            if (response.status != 200 or response.headers.get_content_type() != "image/jpeg"
                    or response.getheader("Content-Encoding", "identity").lower() != "identity"
                    or (response.length or 0) > MAX_JPEG):
                return None
            data = bytearray()
            while len(data) <= MAX_JPEG:
                remaining = deadline - now()
                if remaining <= 0:
                    return None
                if conn.sock is not None:
                    conn.sock.settimeout(remaining)
                block = response.read1(min(16384, MAX_JPEG + 1 - len(data)))
                if not block:
                    break
                data.extend(block)
            if not response.length and now() < deadline:
                return _jpeg(data)
    finally:
        conn.close()
    return None


def cached(key):
    """Retain an existing cover in memory for the duration of a selected film."""
    with _LOCK:
        expires, result = _CACHE.get(key, (0, None))
        if expires > now() and result and result[0] == "image/jpeg":
            return result[1]


def fetch(uri: str) -> tuple[str, bytes] | None:
    """A source must first pass the bridge's entry, trust and opt-in checks."""
    key = public_key(uri)
    if not key:
        return None
    with _LOCK:
        started = now()
        expires, result = _CACHE.get(key, (0, None))
        if expires > started:
            _CACHE.move_to_end(key)
            return result
        ongoing = _PENDING.get(key)
        if ongoing is None:
            # Up to two foreground jobs plus one local-add prefetch.
            if len(_PENDING) >= 3 or not _GATE.allow(started):
                return None
            _PENDING[key] = Future()
    if ongoing is not None:
        # A click during prefetch should see the same image, not a spurious miss.
        try:
            return ongoing.result(timeout=TIMEOUT)
        except TimeoutError:
            return None
    result = None
    try:
        source = public_titles.cover_source(key)
        if source and (data := _download(source, started + TIMEOUT)):
            result = "image/jpeg", data
    except Exception:
        # A missed or malformed poster is a normal fallback. No network details in logs.
        pass
    finally:
        with _LOCK:
            shared = _PENDING.pop(key)
            _CACHE[key] = (now() + (1800 if result else 45), result)
            _CACHE.move_to_end(key)
            if len(_CACHE) > LIMIT:
                _CACHE.popitem(last=False)
        shared.set_result(result)
    return result
