"""Blocking, anonymous metadata lookup for standard public watch pages."""
from __future__ import annotations

from http.client import HTTPSConnection
import json
from urllib.parse import quote, urlsplit

from .common import now
from .danmaku import UA
from .public_list import public_url, safe_title


TIMEOUT = 4
MAX_BYTES = 128 * 1024
_BILI = "https://www.bilibili.com/video/"
_YOUTUBE = "https://www.youtube.com/watch?v="


def public_key(url) -> str:
    """Validate the entire original link before discarding anything."""
    key = public_url(url) or ""
    if key.startswith(_BILI):
        return key
    # public_url also maps short links, live and embedded players to /watch.
    if key.startswith(_YOUTUBE) and urlsplit(url).path.startswith(("/watch", "/shorts/")):
        return key
    return ""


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
            if (res.status != 200 or res.headers.get_content_type() != "application/json"
                    or res.getheader("Content-Encoding", "identity").lower() != "identity"
                    or (res.length or 0) > MAX_BYTES):
                return {}
            body = bytearray()
            while True:
                update_timeout()
                chunk = res.read1(min(16384, MAX_BYTES + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    return {}
            if res.length or now() >= deadline:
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
    if not title or not page:
        return title
    number = int(page.removeprefix("?p="))
    part = data["pages"][number - 1]
    if type(part["page"]) is not int or part["page"] != number:
        return ""
    label = safe_title(part.get("part"), "")
    if not label:
        return ""
    text = label if title == label else f"{label} · {title}"
    return safe_title(f"P{number} · {text}", "")


def fetch_title(key) -> str:
    """Run off the event loop. Never surface remote messages or errors."""
    key = public_key(key)
    try:
        if key.startswith(_BILI):
            return _bili_title(key)
        if key.startswith(_YOUTUBE):
            path = "/oembed?url=" + quote(key, safe="") + "&format=json"
            doc = _read("www.youtube.com", path)
            if doc.get("type") == "video" and doc.get("provider_name") == "YouTube":
                return safe_title(doc.get("title"), "")
    except Exception:
        # Even TLS and JSON error strings may contain sensitive details.
        return ""
    return ""
