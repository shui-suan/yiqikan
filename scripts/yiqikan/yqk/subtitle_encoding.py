"""Decode local text captions without rewriting them or changing mpv's global codepage."""
from __future__ import annotations

import codecs
from contextlib import suppress
from dataclasses import dataclass
import os
import re
import tempfile

from .common import BridgeError

EXTENSIONS = {".srt", ".vtt", ".ass", ".ssa", ".lrc"}
MAX_BYTES = 16 * 1024 * 1024
CODECS = {"UTF-8": "utf-8-sig", "UTF-16LE": "utf-16-le", "UTF-16BE": "utf-16-be",
          "GB18030": "gb18030", "Big5": "cp950", "Shift-JIS": "cp932"}
BOMS = {codecs.BOM_UTF8: "UTF-8", codecs.BOM_UTF16_LE: "UTF-16LE", codecs.BOM_UTF16_BE: "UTF-16BE"}
HINTS = {"auto", *CODECS}


def hint(value):
    if isinstance(value, str):
        name = value.lower().replace("_", "-")
        if name == "gbk":
            return "GB18030"
        for option in HINTS:
            if option.lower() == name:
                return option
    raise BridgeError("BAD_REQUEST", "请选择支持的字幕编码")


def _unicode(raw):
    for bom, name in BOMS.items():
        if raw.startswith(bom):
            return name
    # Timestamps in all supported formats provide ASCII pairs even in CJK
    # subtitles. Require several alternating NULs for BOM-less UTF-16.
    sample = raw[:4096]
    odd, even = sample[1::2].count(0), sample[::2].count(0)
    if max(odd, even) >= 6 and max(odd, even) > min(odd, even) * 3:
        return "UTF-16LE" if odd > even else "UTF-16BE"
    return None


# Short GBK and Big5 samples are often valid in both codecs. Count ordinary
# dialogue and punctuation, not the ASCII timestamps or ASS format headers.
_COMMON = frozenset(
    "的一是了我你他她它在有人和这這个個们們就来來去为為什么麼好不对對也会會可以要还還到说說"
    "都而中大小上下来出看想没沒有很得过過里裡着著吧啊吗嗎呢那谁誰怎让讓能多现現时時间間日月年"
    "天今明本語语中国國文世界北京上海香港台湾臺灣简簡繁体體測試测试编码編碼字幕电影電影映画片开始開始"
    "歡迎观看觀聽见見再谢谢謝爱愛朋友家声音聲音音乐樂我们这是第二集旧舊正后後结束結束東西南北"
    "，。！？、：「」『』…（）《》")


def _score(text, name):
    score = 0
    for ch in text[:65536]:
        if ch in _COMMON:
            score += 4
        elif "\u3041" <= ch <= "\u30ff":
            score += 4 if name == "Shift-JIS" else -1
        elif "\ue000" <= ch <= "\uf8ff" or "\uff61" <= ch <= "\uff9f":
            score -= 4
        elif "\U00020000" <= ch <= "\U000323af":
            score += 4
    return score


def decode(raw, requested="auto"):
    """Use strict full-file decoding. Ambiguous legacy input has a manual override."""
    requested = hint(requested)
    name = _unicode(raw) if requested == "auto" else requested
    if name:
        text = raw.decode(CODECS[name])
        if text.startswith("\ufeff"):
            text = text[1:]
    else:
        try:
            text, name = raw.decode("utf-8"), "UTF-8"
        except UnicodeDecodeError:
            text, best = None, None
            for candidate in ("GB18030", "Big5", "Shift-JIS"):
                try:
                    decoded = raw.decode(CODECS[candidate])
                except UnicodeDecodeError:
                    continue
                score = _score(decoded, candidate)
                if best is None or score > best:
                    name, text, best = candidate, decoded, score
    if not text or not text.strip() or re.search(r"[\0-\x07\x0e-\x1f\ufffe\uffff]", text):
        raise ValueError("not a text subtitle")
    return name, text


@dataclass
class Caption:
    original: str
    path: str
    encoding: str
    requested: str
    folder: tempfile.TemporaryDirectory | None = None

    def close(self):
        if self.folder:
            with suppress(OSError):
                self.folder.cleanup()


def prepare(path, requested):
    """Run on a worker. TemporaryDirectory also finalizes on a cancelled read."""
    requested = hint(requested)
    if (not isinstance(path, str) or not os.path.isabs(path) or re.search(r"[\0\ud800-\udfff]", path)
            or os.path.splitext(path)[1].lower() not in EXTENSIONS):
        raise BridgeError("INVALID_SUBTITLE", "请选择 SRT、ASS、SSA、VTT 或 LRC 字幕文件")
    try:
        if not os.path.isfile(path) or not 0 < os.path.getsize(path) <= MAX_BYTES:
            raise OSError()
        with open(path, "rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if not 0 < len(raw) <= MAX_BYTES:
            raise OSError()
    except OSError:
        raise BridgeError("INVALID_SUBTITLE", "字幕无法读取、为空或超过 16 MB") from None
    try:
        name, text = decode(raw, requested)
    except ValueError:
        raise BridgeError("INVALID_SUBTITLE", "无法按所选编码读取字幕，请检查编码或文件内容") from None
    if name == "UTF-8":
        return Caption(path, path, name, requested)
    folder = None
    try:
        folder = tempfile.TemporaryDirectory(prefix="yqk-sub-")
        target = os.path.join(folder.name, "caption" + os.path.splitext(path)[1].lower())
        with open(target, "xb") as out:
            out.write(text.encode("utf-8"))
        return Caption(path, target, name, requested, folder)
    except OSError:
        if folder:
            with suppress(OSError):
                folder.cleanup()
        raise BridgeError("SUBTITLE_FAILED", "无法创建临时字幕，请检查临时目录和磁盘空间") from None
