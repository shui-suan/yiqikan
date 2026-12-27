"""Strictly local, opt-in sharing of public video links. Never opens media or resolves a URL."""
from __future__ import annotations

import json
import re

from .common import BridgeError, MAX_TITLE, MAX_URI
from .media import normalize_url


FORMAT = "yiqikan.list"
VERSION = 1
MAX_ITEMS = 200
MAX_BYTES = 65536

# Match the entire original ASCII URL, before any parser can discard credentials,
# duplicate parameters, path traversal, fragments, whitespace or control bytes.
_VIDEO = re.compile(
    r"https?://(?:"
    r"(?:(?:www|m)\.)?bilibili\.com/(?:"
    r"video/(?:[Bb][Vv][0-9A-Za-z]{10}|[Aa][Vv][1-9][0-9]{0,18})/?(?:\?p=[1-9][0-9]{0,5})?"
    r"|bangumi/play/(?:ep|ss)[1-9][0-9]{0,18}/?)"
    r"|live\.bilibili\.com/[1-9][0-9]{0,18}/?"
    r"|(?:youtu\.be/|(?:(?:www|m)\.)?youtube\.com/(?:watch\?v=|(?:shorts|live|embed)/))[-_A-Za-z0-9]{11}"
    r")")
# Some normal watch-page links include timestamps or campaign identifiers.
# Allow their removal, never preserve them or accept them in the list file.
_TRACKING = re.compile(r"(?:spm_id_from|spm|from|vd_source|t|si)=[-._A-Za-z0-9]{1,100}")


def public_url(url):
    """Return a canonical HTTPS watch page or None. Never resolve short links."""
    if not isinstance(url, str) or not url.isascii() or len(url) > MAX_URI:
        return None
    scheme, sep, rest = url.partition("://")
    host, slash, page = rest.partition("/")
    candidate = scheme.lower() + sep + host.lower() + slash + page
    if not _VIDEO.fullmatch(candidate):
        return None
    return normalize_url("https://" + host.lower() + "/" + page)


def allow_original(original, canonical):
    """Check the source before queue normalization irreversibly drops parameters."""
    if not public_url(canonical) or public_url(original) == canonical:
        return True
    if len(original) > MAX_URI:
        return False
    base, _, query = original.partition("?")
    parts = [p for p in query.split("&") if not _TRACKING.fullmatch(p)]
    return public_url(base + ("?" + "&".join(parts) if parts else "")) == canonical


def safe_title(value, fallback="B站视频"):
    """Check the entire string *before* truncating, including the discarded suffix."""
    # Reuse the local ticket policy (NFKC, control characters, paths, URLs,
    # invite codes, credentials and markup). Do not disclose rejected text.
    from .replay_format import ReplayError, _text
    try:
        title = _text(value, 1024)
        return title if len(title) <= MAX_TITLE else _text(title[:MAX_TITLE], MAX_TITLE)
    except ReplayError:
        return fallback


def _size(text):
    try:
        if type(text) is str and len(text) <= MAX_BYTES and len(text.encode("utf-8")) <= MAX_BYTES:
            return
    except UnicodeError:
        pass
    raise BridgeError("INVALID_LIST", "请使用不超过 64 KiB 的 UTF-8 公开片单")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _constant(_):
    raise ValueError


def _pack(items):
    text = json.dumps(dict(format=FORMAT, version=VERSION, items=items), ensure_ascii=False, separators=(",", ":"))
    _size(text)
    return text


def loads(text):
    """Return validated preview rows only. Import never starts a player or fetches a URL."""
    _size(text)
    try:
        if text.startswith("\ufeff"):
            text = text[1:]
        doc = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, OverflowError, RecursionError):
        raise BridgeError("INVALID_LIST", "无法解析公开片单") from None
    if (type(doc) is not dict or doc.keys() != {"format", "version", "items"}
            or doc["format"] != FORMAT or type(doc["version"]) is not int or doc["version"] != VERSION
            or type(doc["items"]) is not list or not 1 <= len(doc["items"]) <= MAX_ITEMS):
        raise BridgeError("INVALID_LIST", "公开片单格式不正确或超出 200 条")
    rows = []
    for item in doc["items"]:
        if type(item) is not dict or item.keys() != {"title", "url"}:
            raise BridgeError("INVALID_LIST", "公开片单只接受标题和播放页网址")
        url, title = public_url(item["url"]), safe_title(item["title"], None)
        if not url or not title or len(item["title"]) > MAX_TITLE:
            raise BridgeError("INVALID_LIST", "片单含有无效标题或不支持的公开网址")
        rows.append(dict(url=url, title=title))
    _pack(rows)  # Normalizing a short host can increase the byte count.
    return rows


def export_list(store, ids=None):
    """Project one consistent personal queue snapshot onto a two-field public list."""
    from .queue_store import checked_ids
    if ids is not None:
        checked_ids(ids, MAX_ITEMS)
    data = store.load()
    if data.get("warning"):
        raise BridgeError("STORAGE_ERROR", data["warning"])
    entries = data["items"]
    if ids is not None:
        index = {item["id"]: item for item in entries}
        if any(key not in index for key in ids):
            raise BridgeError("STALE_QUEUE", "片单已变化，请刷新后重试")
        entries = [index[key] for key in ids]
    rows, seen = [], set()
    for item in entries:
        if item.get("kind") != "url" or item.get("local_no_export"):
            continue
        url = public_url(item.get("uri"))
        if not url or url in seen:
            continue
        if len(rows) == MAX_ITEMS:
            raise BridgeError("INVALID_LIST", "公开片单最多 200 条，请减少选择")
        seen.add(url)
        title = safe_title(item.get("title"), "YouTube 视频" if "youtube.com/" in url else "B站视频")
        rows.append(dict(url=url, title=title))
    if not rows:
        raise BridgeError("INVALID_LIST", "没有可导出的公开视频，请选择公开的哔哩哔哩或 YouTube 播放页")
    return dict(text=_pack(rows), count=len(rows), skipped=len(entries) - len(rows))
