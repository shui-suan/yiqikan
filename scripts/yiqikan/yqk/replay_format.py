"""Closed, local data format for a shareable viewing timeline.

This module never opens a file, resolves a URL, or calls a player. Only the
clock should see the imported document. Text is plain text, not HTML/Markdown.
"""
from __future__ import annotations

import json
import re
import unicodedata

from .history import _SENSITIVE_NOTE


FORMAT = "yiqikan.replay"
VERSION = 1
MAX_BYTES = 65_536
MAX_EVENTS = 200
MAX_SECONDS = 604_800
MAX_ACTIVE_QUIZZES = 4


class ReplayError(ValueError):
    """Only static messages are safe to send to a viewer before a reveal."""


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ReplayError("票根含有重复字段")
        obj[key] = value
    return obj


def _constant(_):
    raise ReplayError("票根包含非法数值")


def _size(text):
    try:
        if type(text) is str and len(text) <= MAX_BYTES and len(text.encode("utf-8")) <= MAX_BYTES:
            return
    except UnicodeError:
        pass
    raise ReplayError("票根须为不超过 64 KiB 的 UTF-8 文本")


# Reuse the personal bookmark export rules. Additionally block markup,
# character references, URI schemes and assignments in imported prose.
_MARKUP = re.compile(
    r"[<>/\\=]|&(?:#|[a-z0-9]+;)|\]\s*\(|(?:java|vb)script\s*:|(?:data|file|blob)\s*:"
    r"|\b(?:https?|ftp|mailto|yqk)\s*:|yqk\s*\d+\s*[-‐‑‒–—−:]",
    re.I)


def _text(value, limit=120):
    if (type(value) is not str or not 1 <= len(value) <= limit
            or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp", "Cf")
                   and c != "\u200d" for c in value)):
        raise ReplayError("票根文字须为长度合规的单行纯文本")
    # Keep the original script and emoji. Never let invisible joiners or
    # variation selectors split a sensitive token during the privacy check.
    check = unicodedata.normalize("NFKC", value)
    check = re.sub("[\u200d\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", check)
    if not check.strip() or _SENSITIVE_NOTE.search(check) or _MARKUP.search(check):
        raise ReplayError("请移除票根中的空白内容、路径、链接、标记或私密信息")
    return value.strip()


def _seconds(value):
    # Check bounds before arithmetic. This also rejects infinities and NaN,
    # JSON booleans and very large integers without first casting to float.
    if type(value) not in (float, int) or not 0 <= value <= MAX_SECONDS:
        raise ReplayError("时间点须在 0 至 604800 秒内")
    return round(value * 1000) / 1000


def _event(item):
    if type(item) is not dict:
        raise ReplayError("票根事件格式不正确")
    kind = item.get("kind")
    fields = {"kind", "at", "text"}
    if kind == "quiz":
        fields.update(("options", "answer", "reveal_at"))
    elif kind == "note" and "unlock_at" in item:
        fields.add("unlock_at")
    elif kind not in ("note", "highlight", "pause_prompt"):
        raise ReplayError("不支持此票根事件")
    if item.keys() != fields:
        raise ReplayError("票根事件字段不正确")

    result = dict(kind=kind, at=_seconds(item["at"]), text=_text(item["text"]))
    for field in ("unlock_at", "reveal_at"):
        if field in fields:
            result[field] = _seconds(item[field])
            if result[field] <= result["at"]:
                raise ReplayError("揭晓或解锁时间须晚于事件时间")
    if kind == "quiz":
        options, answer = item["options"], item["answer"]
        if (type(options) is not list or not 2 <= len(options) <= 6
                or type(answer) is not int or not 0 <= answer < len(options)):
            raise ReplayError("请提供 2 至 6 个选项并指定正确答案")
        result["options"] = [_text(s, 60) for s in options]
        result["answer"] = answer
    return result


def _validated(doc):
    if (type(doc) is not dict or doc.keys() != {"format", "version", "events"}
            or doc["format"] != FORMAT or type(doc["version"]) is not int or doc["version"] != VERSION):
        raise ReplayError("票根格式或版本不支持")
    events = doc["events"]
    if type(events) is not list or not 1 <= len(events) <= MAX_EVENTS:
        raise ReplayError("每张票根应包含 1 至 200 个事件")
    timeline = sorted((_event(e) for e in events), key=lambda e: e["at"])
    # Half-open ranges allow a new question on the previous reveal frame.
    ends = []
    for event in timeline:
        if event["kind"] == "quiz":
            ends = [end for end in ends if end > event["at"]]
            if len(ends) >= MAX_ACTIVE_QUIZZES:
                raise ReplayError("同一时间最多可有 4 道尚未揭晓的猜题")
            ends.append(event["reveal_at"])
    clean = dict(format=FORMAT, version=VERSION, events=timeline)
    text = json.dumps(clean, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    _size(text)
    return clean, text


def loads(text):
    """Reject untrusted input before use, including duplicate object keys."""
    _size(text)
    try:
        doc = json.loads(text[1:] if text.startswith("\ufeff") else text,
                         object_pairs_hook=_pairs, parse_constant=_constant)
    except (RecursionError, OverflowError, ValueError):
        raise ReplayError("无法解析票根，请检查 JSON 格式") from None
    return _validated(doc)[0]


def dumps(doc):
    """Validate outbound documents too. The disk representation has no BOM."""
    return _validated(doc)[1]


def build(events, bookmarks=(), include_notes=False, *, summary=None):
    """Create a fresh document without copying identity, title or file fields."""
    if type(events) is not list or type(bookmarks) not in (list, tuple) or type(include_notes) is not bool:
        raise ReplayError("票根生成参数不正确")
    if len(events) + len(bookmarks) > MAX_EVENTS:
        raise ReplayError("每张票根最多包含 200 个事件")
    timeline = events.copy()
    hidden = 0
    for mark in bookmarks:
        if type(mark) is not dict or type(mark.get("highlight", False)) is not bool:
            raise ReplayError("书签格式不正确")
        high = mark.get("highlight", False)
        label = "高能" if high else "书签"
        if include_notes and mark.get("note"):
            try:
                label = _text(mark["note"])
            except ReplayError:
                hidden += 1  # Suppress the *entire* suspect note, retain just the point.
        timeline.append(dict(kind="highlight" if high else "note", at=mark.get("pos"), text=label))
    doc = _validated(dict(format=FORMAT, version=VERSION, events=timeline))[0]
    if summary is not None and hidden:
        summary["hidden_notes"] = hidden
    return doc
