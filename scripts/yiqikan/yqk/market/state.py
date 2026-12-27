"""Versioned device-local state, separated from the trusted built-in registry."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil

from ..common import BridgeError
from ..queue_store import file_lock, write_json
from . import schema as s

SOURCES = ("catalog", "local")
# Earliest reader that understands each installed kind, including disabled ones.
STATE_FORMAT = {"break": 1, "danmaku": 1, "seekbar": 2, "theme": 3, "wavebar": 4, "avatar": 5,
                "audio": 7, "subtitle": 7, "video": 8}
# v0.12.0 and older treat more than 32 rows as damage unless explicitly
# signalled to leave the entire file read-only. The size ceiling is unchanged.
SPLIT_FORMAT = 6
LATEST_FORMAT = max(SPLIT_FORMAT, *STATE_FORMAT.values())
BLOCKED = {
    "STORAGE_ERROR": "暂时读不到插件存档，已暂停插件并会自动重试。请检查文件占用和读取权限。",
    "NEWER_FORMAT": "该存档需要新版播放器，插件已暂停。原文件已保留。",
}


def empty():
    return {"schema": 1, "revision": 0, "installed": {}}


def make_release(obj, source, overrides=None):
    return {"release": s.release(obj), "source": source, "overrides": dict(overrides or {})}


def metadata(row):
    return row["release"]["manifest"]


def options(row):
    return dict(metadata(row)["defaults"], **row["overrides"])


def validate_release(pid, row):
    if row["source"] not in SOURCES:
        s.invalid()
    obj = s.check_release(row["release"])
    if (obj["id"] != pid or not isinstance(row["overrides"], dict)
            or set(row["overrides"]) - set(obj["defaults"])):
        s.invalid()
    s.settings(obj["kind"], options(row))
    return obj


def validate_row(pid, row):
    s.fields(row, ("release", "source", "overrides", "enabled", "grants", "previous"))
    obj = validate_release(pid, row)
    if type(row["enabled"]) is not bool:
        s.invalid()
    s.permissions(obj["kind"], row["grants"], required=row["enabled"])
    if row["previous"] is not None:
        prev = row["previous"]
        s.fields(prev, ("release", "source", "overrides"))
        old = validate_release(pid, prev)
        if (obj["kind"] != old["kind"] or obj["author"] != old["author"] or
                s.version(old["version"]) >= s.version(obj["version"])):
            s.invalid()
    return obj


def active(state):
    """Only project the settings required by the trusted handlers."""
    result = {}
    for row in state["installed"].values():
        obj = metadata(row)
        if row["enabled"] and s.slot(obj["kind"]) is not None and s.compatible(obj):
            result[obj["kind"]] = options(row)
    return result


def enable(state, pid, on):
    rows = state["installed"]
    row = rows[pid]
    kind = metadata(row)["kind"]
    if on:
        s.require_compatible(metadata(row))
        if set(row["grants"]) != set(s.PERMISSIONS[kind]):
            raise BridgeError("PERMISSION_REQUIRED", "请先在插件详情中允许所需权限")
        # Never layer two handlers on the same control, even across kinds.
        slot = s.slot(kind)
        if slot is not None:
            for other in rows.values():
                if s.slot(metadata(other)["kind"]) == slot:
                    other["enabled"] = False
    row["enabled"] = on


class LocalState:
    def __init__(self, root):
        self.path = Path(root) / "installed.json"
        self.lock = str(self.path.with_suffix(".lock"))
        self._verified = None

    def release_cache(self):
        self._verified = None

    def load(self, *, reuse=False):
        # Never trust a revision, size or mtime for a permission decision.
        # Reuse validation only for byte-identical, fully verified records.
        # A fresh JSON tree prevents one caller from modifying another's read.
        # Startup, repair and every transaction still validate from scratch.
        previous, self._verified = self._verified, None
        try:
            raw = s.read_file(self.path, s.MAX_STATE)
            if reuse and previous == (LATEST_FORMAT, raw):
                self._verified = previous
                return json.loads(raw.decode("utf-8-sig")), None
            state = s.loads(raw, s.MAX_STATE)
            if isinstance(state, dict) and type(state.get("schema")) is int and state["schema"] > LATEST_FORMAT:
                return empty(), "NEWER_FORMAT"
            s.fields(state, ("schema", "revision", "installed"))
            if (type(state["schema"]) is not int or not 1 <= state["schema"] <= LATEST_FORMAT or
                    type(state["revision"]) is not int or not 0 <= state["revision"] < 2**52 or
                    not isinstance(state["installed"], dict)):
                s.invalid()
            limit = s.MAX_INSTALLED + (s.MAX_AVATARS if state["schema"] >= SPLIT_FORMAT else 0)
            if len(state["installed"]) > limit:
                s.invalid()
        except FileNotFoundError:
            return empty(), None
        except OSError:
            return empty(), "STORAGE_ERROR"
        except BridgeError:
            return empty(), "DAMAGED"
        issue = None
        enabled = set()
        remaining = {"avatars": s.MAX_AVATARS, "plugins": s.MAX_INSTALLED}
        for pid, row in list(state["installed"].items()):
            try:
                obj = validate_row(pid, row)
                slot = s.slot(obj["kind"])
                pool = "avatars" if slot is None else "plugins"
                if not remaining[pool]:
                    s.invalid()
                if row["enabled"] and slot is not None:
                    if slot in enabled:
                        s.invalid()
                    enabled.add(slot)
                remaining[pool] -= 1
            except BridgeError:
                issue = "DAMAGED"
                del state["installed"][pid]
        if reuse and not issue:
            self._verified = (LATEST_FORMAT, raw)
        return state, issue

    def transaction(self, operation, revision=None, repair=False):
        with file_lock(self.lock, timeout=.5):
            state, issue = self.load()
            if issue in BLOCKED:
                raise BridgeError(issue, BLOCKED[issue])
            if revision is not None and (type(revision) is not int or state["revision"] != revision):
                raise BridgeError("STALE", "插件状态已在其他窗口更新，请重试")
            if issue and not repair:
                raise BridgeError("DAMAGED", "插件存档有损坏，请先备份修复")
            if repair:
                if not issue:
                    raise BridgeError("STALE", "存档正常，无需修复")
                # Explicit recovery only. Preserve the original file and valid records.
                with self.path.open("rb") as src:
                    if os.fstat(src.fileno()).st_size > 4 * s.MAX_STATE:
                        raise BridgeError("DAMAGED", "插件存档异常过大，需要手动备份")
                    with self.path.with_suffix("." + secrets.token_hex(6) + ".bak").open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
            operation(state)
            state["revision"] = (state["revision"] + 1) % 2**52 or 1
            kinds = [validate_row(pid, row)["kind"] for pid, row in state["installed"].items()]
            avatars = sum(s.slot(kind) is None for kind in kinds)
            if avatars > s.MAX_AVATARS:
                raise BridgeError("LIMIT", "最多安装 %d 套形象，请先卸载不常用的形象" % s.MAX_AVATARS)
            if len(kinds) - avatars > s.MAX_INSTALLED:
                raise BridgeError("LIMIT", "最多安装 %d 个功能和外观插件，形象单独计数" % s.MAX_INSTALLED)
            floor = SPLIT_FORMAT if len(kinds) > s.MAX_INSTALLED else 1
            state["schema"] = max([floor] + [STATE_FORMAT[kind] for kind in kinds])
            if len(json.dumps(state, ensure_ascii=False, indent=1).encode()) >= s.MAX_STATE:
                raise BridgeError("LIMIT", "插件配置过大")
            write_json(str(self.path), state)
            return state
