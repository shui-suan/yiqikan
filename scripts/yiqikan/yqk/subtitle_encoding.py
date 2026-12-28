"""Decode local text captions without rewriting them or changing mpv's global codepage."""
from __future__ import annotations

import codecs
from contextlib import suppress
from dataclasses import dataclass
import os
import re
import stat
import tempfile

from .common import BridgeError
from .local_video import MAX_ENTRIES, _checked

EXTENSIONS = {".srt", ".vtt", ".ass", ".ssa", ".lrc"}
REMOTE_PARSERS = {".srt": "srt", ".ass": "ass", ".ssa": "ass", ".vtt": "webvtt"}
# Preserve mpv's other same-directory formats. Only supported text tracks
# are searched in subdirectories and offered for encoding correction.
_NATIVE = {".idx", ".mks", ".pgs", ".rt", ".sbv", ".scc", ".smi", ".srv3",
           ".sub", ".sup", ".utf", ".utf-8", ".utf8", ".ytt"}
_MAX_FILES = 16
MAX_BYTES = 16 * 1024 * 1024
CODECS = {"UTF-8": "utf-8-sig", "UTF-16LE": "utf-16-le", "UTF-16BE": "utf-16-be",
          "GB18030": "gb18030", "Big5": "cp950", "Shift-JIS": "cp932"}
BOMS = {codecs.BOM_UTF8: "UTF-8", codecs.BOM_UTF16_LE: "UTF-16LE", codecs.BOM_UTF16_BE: "UTF-16BE"}
HINTS = {"auto", *CODECS}


def language_suffix(stem, base):
    """Exact film stem, optionally followed by language or caption labels."""
    if stem == base:
        return ""
    if not stem.startswith(base) or stem[len(base)] not in " ._-([【":
        return None
    suffix = stem[len(base):].strip(" ._-[]()【】")
    # In particular, EP1 must not pick up EP10, EP1.5 or EP1 - 2.
    if not suffix or len(suffix) > 64 or any(c.isdigit() for c in suffix):
        return None
    for tag in re.split(r"[ .&+()\[\]【】]+", suffix):
        if tag != "sdh" and re.fullmatch(r"[a-z]{2,3}(?:[-_][a-z]{2,4})?", tag):
            return tag.replace("_", "-")
    return ""


def _names(folder, base, allowed):
    candidates = []
    with os.scandir(folder) as items:
        for index, item in enumerate(items, 1):
            if index > MAX_ENTRIES:
                return []
            stem, ext = os.path.splitext(item.name.lower())
            if ext in allowed and (lang := language_suffix(stem, base)) is not None:
                candidates.append((stem != base, item.name, lang))
    return sorted(candidates)


def discover(movie):
    """Bounded, non-recursive, off-thread scan. Never follow a link to a folder or file."""
    if not isinstance(movie, str):
        return []
    # The player has already opened this local media file. Preserve mpv's
    # sidecar support for audio and less common video containers too.
    source = _checked(movie, extensions={os.path.splitext(movie)[1].lower()})
    if not source:
        return []
    root, name = os.path.split(source)
    base = os.path.splitext(name)[0].lower()
    found, seen = [], set()
    remaining = 64 * 1024 * 1024
    for folder in (root, os.path.join(root, "Subs"), os.path.join(root, "Subtitles")):
        if folder != root and not _checked(folder, folder=True):
            continue
        allowed = EXTENSIONS | _NATIVE if folder == root else EXTENSIONS
        try:
            candidates = _names(folder, base, allowed)
        except (OSError, ValueError):
            continue
        # mpv opens the companion .sub via .idx. Never probe a sibling
        # implicitly, and never add the pair twice.
        indices = {n[:-4].lower() for _, n, _ in candidates if n.lower().endswith(".idx")}
        for _, filename, language in candidates:
            stem, ext = os.path.splitext(filename.lower())
            if ext == ".sub" and stem in indices:
                continue
            path = _checked(os.path.join(folder, filename), extensions=allowed)
            if not path:
                continue
            try:
                info = os.lstat(path)
                identity = info.st_dev, info.st_ino
                if (identity in seen or getattr(info, "st_file_attributes", 0)
                        & stat.FILE_ATTRIBUTE_OFFLINE):
                    continue
                size = info.st_size
                if ext == ".idx":
                    peer = _checked(path[:-4] + ".sub", extensions=_NATIVE)
                    if not peer:
                        continue
                    size += os.lstat(peer).st_size
            except OSError:
                continue
            if size > remaining or (ext in EXTENSIONS and size > MAX_BYTES):
                continue
            remaining -= size
            seen.add(identity)
            found.append((path, language))
            if len(found) >= _MAX_FILES:
                return found
    return found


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
    automatic: bool = False

    @property
    def converted(self):
        return bool(self.encoding and self.encoding != "UTF-8")

    def close(self):
        if self.folder:
            with suppress(OSError):
                self.folder.cleanup()


def _safe_read(path, extensions, limit):
    if not _checked(path, extensions=extensions):
        raise OSError()
    before = os.lstat(path)
    if before.st_size > limit or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_OFFLINE:
        raise OSError()
    with open(path, "rb") as source:
        if not os.path.samestat(before, os.fstat(source.fileno())):
            raise OSError()
        raw = source.read(limit + 1)
    if (not raw or len(raw) != before.st_size or not _checked(path, extensions=extensions)
            or not os.path.samestat(before, os.lstat(path))):
        raise OSError()
    return raw


def _snapshot(path, raw, name, requested, automatic, peer=None):
    # Even UTF-8 auto-loads use a private snapshot so a post-check rename
    # cannot redirect mpv to another file. VobSub may open its .sub companion.
    folder = tempfile.TemporaryDirectory(prefix="yqk-sub-")
    try:
        base = os.path.join(folder.name, "caption")
        target = base + os.path.splitext(path)[1].lower()
        with open(target, "xb") as out:
            out.write(raw)
        if peer:
            with open(base + ".sub", "xb") as out:
                out.write(peer)
        return Caption(path, target, name, requested, folder, automatic)
    except OSError:
        with suppress(OSError):
            folder.cleanup()
        raise


def prepare_auto(path, requested):
    ext = os.path.splitext(path)[1].lower()
    if ext in EXTENSIONS:
        return prepare(path, requested, automatic=True)
    limit = 64 * 1024 * 1024
    raw = _safe_read(path, _NATIVE, limit)
    if raw.lstrip()[:256].lower().startswith(_DENY):
        raise OSError()
    peer = _safe_read(path[:-4] + ".sub", _NATIVE, limit - len(raw)) if ext == ".idx" else None
    return _snapshot(path, raw, "", "auto", True, peer)


_DENY = (b"#extm3u", b"#ext-x-", b"[playlist]", b"file:", b"http:", b"https:", b"edl://",
         b"# mpv edl", b"ffconcat version", b"[reference]")


def prepare_remote(ext, raw):
    """Never pass a server filename, URL, or raw response to the demuxer."""
    name, text = decode(raw)
    # Unlike manual file selection, only accept a positively identified
    # text format. In particular a playlist / login page is not a subtitle.
    if ext == ".srt":
        valid = re.match(r"\s*(?:\d+[ \t]*\r?\n\s*)?\d{1,3}:\d\d:\d\d[,.]\d{1,3}[ \t]*-->[ \t]*\d{1,3}:",
                         text)
    elif ext in (".ass", ".ssa"):
        valid = (re.match(r"\s*\[Script Info\][ \t]*\r?\n", text, re.I)
                 and re.search(r"^\[Events\][ \t]*\r?\n", text, re.I | re.M)
                 and re.search(r"^Dialogue:", text, re.I | re.M))
    elif ext == ".vtt":
        valid = re.match(r"\s*WEBVTT(?:[ \t]|\r?\n)", text) and "-->" in text
    else:
        valid = False
    if not valid:
        raise ValueError("not a text caption")
    caption = _snapshot("caption" + ext, text.encode("utf-8"), name, "auto", True)
    # There is no local file to display, reopen or use for recoding.
    caption.original = ""
    return caption


def prepare(path, requested, *, automatic=False):
    """Run on a worker. TemporaryDirectory also finalizes on a cancelled read."""
    requested = hint(requested)
    if (not isinstance(path, str) or not os.path.isabs(path) or re.search(r"[\0\ud800-\udfff]", path)
            or os.path.splitext(path)[1].lower() not in EXTENSIONS):
        raise BridgeError("INVALID_SUBTITLE", "请选择 SRT、ASS、SSA、VTT 或 LRC 字幕文件")
    try:
        if automatic:
            raw = _safe_read(path, EXTENSIONS, MAX_BYTES)
        else:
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
        if automatic and text.lstrip()[:256].lower().encode("utf-8").startswith(_DENY):
            raise ValueError("not a subtitle")
    except ValueError:
        raise BridgeError("INVALID_SUBTITLE", "无法按所选编码读取字幕，请检查编码或文件内容") from None
    if name == "UTF-8" and not automatic:
        return Caption(path, path, name, requested)
    try:
        return _snapshot(path, text.encode("utf-8"), name, requested, automatic)
    except OSError:
        raise BridgeError("SUBTITLE_FAILED", "无法创建临时字幕，请检查临时目录和磁盘空间") from None
