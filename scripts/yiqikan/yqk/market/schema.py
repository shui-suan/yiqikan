"""The entire data language accepted by the declarative plugin host.

No entry points, expressions, markup, file names or URLs. Both the repository
builder and the local installer validate the same closed set of fields.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
import os
import re
import unicodedata

from .. import avatar
from ..common import BridgeError

API = 1
MAX_PACKAGE = 8192
MAX_AVATAR_PACKAGE = 58 * 1024
MAX_INDEX = 512 * 1024
MAX_RELEASES = 256
MAX_INSTALLED = 32  # Non-collection packages, and the total limit for older clients.
MAX_AVATARS = 32
MAX_STATE = 1024 * 1024
ID = re.compile(r"[a-z][a-z0-9-]{1,23}\.[a-z][a-z0-9-]{1,30}")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}")
PERMISSIONS = {
    "break": ("playback.clock", "ui.notice"),
    "danmaku": ("danmaku.style",),
    "seekbar": ("ui.seekbar",),
    "wavebar": ("ui.seekbar",),
    "theme": ("ui.theme",),
    "avatar": ("hall.avatar",),
    "video": ("video.color",),
    "audio": ("audio.filter",),
    "subtitle": ("subtitle.style",),
}
LIMITS = {
    "avatar": {},
    "video": {k: (-30, 30) for k in ("brightness", "contrast", "saturation", "gamma")},
    "break": {"minutes": (1, 180)},
    "audio": {"compression": (0, 1), "voice": (-4, 4), "bass": (-6, 6), "ceiling": (-12, 0)},
    "subtitle": {"size": (24, 72), "outline": (0, 5), "position": (75, 100), "background": (0, 1)},
    "danmaku": {"size": (20, 80), "duration": (4, 20), "area": (.1, 1), "opacity": (.1, 1)},
    "seekbar": {"hue": (0, 360), "mine": (0, 360), "tint": (0, 1),
                "height": (4, 10), "slant": (0, 45), "trail": (0, 1.5)},
    "wavebar": {"hue": (0, 360), "mine": (0, 360), "tint": (0, 1),
                "sway": (0, 1), "speed": (.2, 2.5), "tangle": (0, 1), "trail": (0, 1.5)},
    "theme": {"hue": (0, 360), "vivid": (0, 1), "base": (0, 360), "wash": (0, 1)},
}
FIELDS = {"schema", "id", "version", "name", "author", "description", "changes", "api",
          "kind", "permissions", "defaults"}


# Placement belongs to the trusted host. A package cannot claim a second
# slot, select its own install quota or opt out of an exclusive control.
# (browse section, activation behavior, exclusive slot or None)
PLACEMENT = {
    "break": ("features", "feature", "break"),
    "danmaku": ("appearance", "slot", "danmaku"),
    "seekbar": ("appearance", "slot", "seekbar"),
    "wavebar": ("appearance", "slot", "seekbar"),
    "theme": ("appearance", "slot", "theme"),
    "avatar": ("avatars", "collection", None),
    "video": ("appearance", "slot", "video"),
    "audio": ("appearance", "slot", "audio"),
    "subtitle": ("appearance", "slot", "subtitle"),
}
SECTIONS = tuple(dict.fromkeys(section for section, _, _ in PLACEMENT.values()))


def slot(kind):
    """Only entries with the same non-null slot displace one another."""
    return PLACEMENT[kind][2]


def placement(kind):
    section, activation, exclusive = PLACEMENT[kind]
    return dict(section=section, activation=activation, slot=exclusive)


def invalid(message="插件格式不正确"):
    raise BridgeError("INVALID_PACKAGE", message)


def _pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            invalid("插件包含重复字段")
        obj[key] = value
    return obj


def _constant(_):
    invalid("数值不合法")


_SYNTAX = re.compile(r'[\[\]{}"\\]')


def _bounded_depth(data):
    # Cap nesting before constructing objects. Walk only structural characters:
    # embedded avatar images can be hundreds of KiB of ordinary base64 text.
    depth = 0
    quoted = False
    escaped = -1
    for token in _SYNTAX.finditer(data):
        if token.start() == escaped:
            continue
        char = token[0]
        if quoted and char == "\\":
            escaped = token.start() + 1
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            if char in "[{":
                depth += 1
                if depth > 12:
                    invalid("插件数据层级过深")
            elif char in "]}":
                depth -= 1
                if depth < 0:
                    invalid()


def read_file(path, limit):
    """Bound both the bytes accepted and the temporary allocation for small files."""
    with path.open("rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size > limit:
            invalid("文件超过大小限制")
        raw = f.read(size + 1)
        if len(raw) != size:
            invalid("读取期间文件发生变化，请重试")
        return raw


def loads(raw, limit=MAX_PACKAGE):
    try:
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if not isinstance(raw, bytes) or not raw or len(raw) > limit:
            invalid("文件为空或超过大小限制")
        text_value = raw.decode("utf-8-sig")
        _bounded_depth(text_value)
        return json.loads(text_value, object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, RecursionError, OverflowError):
        invalid("需要有效的 UTF-8 JSON 文件")


def package(raw):
    obj = loads(raw, MAX_AVATAR_PACKAGE)
    if not isinstance(obj, dict) or obj.get("kind") != "avatar":
        if len(raw.encode("utf-8") if isinstance(raw, str) else raw) > MAX_PACKAGE:
            invalid("普通插件包不能超过 8 KiB")
    return manifest(obj)


@lru_cache(maxsize=32)
def _checked_art(png):
    # Stored releases and withdrawn permissions are rechecked on every
    # transaction. Reuse only a successful decode of these exact bytes.
    return avatar.inspect(png)["art"]


def art_id(obj):
    png = obj.get("png")
    if not isinstance(png, str):
        invalid("需要 PNG 形象图")
    return _checked_art(png)


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(manifest):
    return hashlib.sha256(encode(manifest)).hexdigest()


def fields(obj, required):
    if not isinstance(obj, dict) or set(obj) != set(required):
        invalid("字段不完整或包含不支持的字段")


def text(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or any(unicodedata.category(c).startswith("C") or c in "<>\u2028\u2029" for c in value)):
        invalid("名称、作者或说明包含无效字符或长度不合法")
    return value


def identifier(pid):
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        invalid("插件标识格式应为 author.plugin")
    return pid


def version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        invalid("版本号应为三段数字，例如 1.0.0")
    return tuple(map(int, value.split(".")))


def settings(kind, options):
    bounds = LIMITS[kind]
    fields(options, bounds)
    for key, value in options.items():
        lo, hi = bounds[key]
        if (type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value)
                or ((kind == "video" or key in ("minutes", "size")) and type(value) is not int)):
            invalid("设置的类型或范围不正确")
    return dict(options)


def permissions(kind, names, required=False):
    allowed = PERMISSIONS[kind]
    if (not isinstance(names, list) or len(names) > len(allowed)
            or any(name not in allowed for name in names) or len(names) != len(set(names))
            or (required and len(names) != len(allowed))):
        invalid("权限与插件类型不匹配")
    return [key for key in allowed if key in names]


def _metadata(obj):
    is_avatar = isinstance(obj, dict) and obj.get("kind") == "avatar"
    fields(obj, FIELDS | {"png"} if is_avatar else FIELDS)
    if type(obj["schema"]) is not int or obj["schema"] != 1:
        invalid("无法识别的插件格式版本")
    identifier(obj["id"])
    version(obj["version"])
    for key, count in (("name", 40), ("author", 48), ("description", 240), ("changes", 240)):
        text(obj[key], count)
    api = obj["api"]
    fields(api, ("min", "max"))
    if any(type(n) is not int for n in api.values()) or not 1 <= api["min"] <= api["max"] <= 9999:
        invalid("兼容版本范围不合法")
    if not isinstance(obj["kind"], str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", obj["kind"]):
        invalid("无效的插件类型")
    try:
        length = len(encode(obj))
    except (ValueError, OverflowError):
        invalid()
    if length > (MAX_AVATAR_PACKAGE if is_avatar else MAX_PACKAGE):
        invalid("插件过大")


def _behavior(obj):
    kind = obj["kind"]
    if kind not in PERMISSIONS:
        invalid("当前版本不支持这种插件类型")
    permissions(kind, obj["permissions"], required=True)
    settings(kind, obj["defaults"])
    if kind == "avatar":
        art_id(obj)


def manifest(obj):
    _metadata(obj)
    _behavior(obj)
    return obj


def compatible(obj):
    return obj["api"]["min"] <= API <= obj["api"]["max"]


def require_compatible(obj):
    if not compatible(obj):
        raise BridgeError("INCOMPATIBLE", "插件不兼容当前播放器的插件接口")


def release(obj):
    obj = manifest(obj)
    return {"sha256": digest(obj), "manifest": obj}


def _envelope(row):
    fields(row, ("sha256", "manifest"))
    obj = row["manifest"]
    _metadata(obj)
    if not isinstance(obj["defaults"], dict) or not isinstance(obj["permissions"], list):
        invalid()
    if digest(obj) != row["sha256"]:
        invalid("插件校验失败，内容与索引不一致")
    return obj


def check_release(row):
    obj = _envelope(row)
    _behavior(obj)
    return obj


def _readable(obj):
    # Future APIs can change the parameters of a known kind. Only the feed
    # reader skips unknown shapes. Keep recognizable incompatible listings.
    if obj["kind"] not in PERMISSIONS:
        return False
    try:
        _behavior(obj)
    except BridgeError:
        if obj["api"]["min"] > API:
            return False
        raise
    return True


def catalog(rows, *, skip_unknown=False):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RELEASES:
        invalid("索引条目数量不合法")
    result = {}
    for row in rows:
        obj = _envelope(row) if skip_unknown else check_release(row)
        key = obj["id"]
        versions = result.setdefault(key, {})
        if obj["version"] in versions:
            invalid("同一插件有重复版本")
        if versions:
            first = next(iter(versions.values()))
            if any(first[k] != obj[k] for k in ("kind", "author")):
                invalid("同一插件的作者和类型必须一致")
        versions[obj["version"]] = obj
    if skip_unknown:
        # Only the feed reader can opt in. Check the entire envelope, hashes
        # and namespace collisions before discarding unsupported entries.
        supported = {}
        for key, group in result.items():
            versions = {ver: obj for ver, obj in group.items() if _readable(obj)}
            if versions:
                supported[key] = versions
        result = supported
        if not result:
            invalid("索引中没有当前播放器支持的插件类型")
    return result


def parse_index(raw, *, skip_unknown=False):
    doc = loads(raw, MAX_INDEX)
    fields(doc, ("schema", "releases"))
    if type(doc["schema"]) is not int or doc["schema"] != 1:
        invalid("无法识别的索引版本")
    return catalog(doc["releases"], skip_unknown=skip_unknown)


def build_index(packages):
    rows = [release(obj) for obj in packages]
    catalog(rows)
    rows.sort(key=lambda r: (r["manifest"]["id"], version(r["manifest"]["version"])))
    data = (json.dumps({"schema": 1, "releases": rows}, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    parse_index(data)
    return data
