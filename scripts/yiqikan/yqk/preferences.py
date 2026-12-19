"""Small local JSON objects used by the original built-in plugins.

Keep their unversioned layouts. A read alone must never rewrite a file.
"""
from __future__ import annotations

import json
import logging
import os

from .common import BridgeError
from .queue_store import file_lock, preserve_damaged, read_personal, write_json

MAX_BYTES = 64 * 1024
log = logging.getLogger("yiqikan.settings")


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _read(path):
    raw = read_personal(path, MAX_BYTES)
    if raw is None:
        return {}, None
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
        if not isinstance(data, dict):
            return {}, raw
        # Reject unpaired surrogates and nonfinite numbers before a later save.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError, OverflowError):
        return {}, raw
    if any(type(data.get(k)) is int and data[k] > 1 for k in ("schema", "v")):
        raise BridgeError("STORAGE_ERROR", "本机设置来自更新的版本，已保留原文件")
    return data, None


def load(path):
    try:
        data, damaged = _read(path)
        if damaged is None:
            return data
    except BridgeError:
        pass
    log.warning("%s unavailable, using defaults for now", os.path.basename(path))
    return {}


def update(path, changes, normalize=None):
    """Merge only fields that changed, under the lock shared by all writers."""
    lock = os.path.splitext(path)[0] + ".lock"
    try:
        with file_lock(lock, timeout=.1):
            data, damaged = _read(path)
            if normalize:
                data.update(normalize(data))
            data.update(changes)
            if len(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=1).encode()) > MAX_BYTES:
                raise BridgeError("STORAGE_ERROR", "本机设置过大，已保留原文件")
            if damaged is not None:
                preserve_damaged(path, damaged)
            write_json(path, data)
            return data
    except BridgeError as e:
        if e.code == "STORAGE_ERROR":
            raise
        raise BridgeError("STORAGE_ERROR", "设置文件被占用，请稍后重试") from None
    except (OSError, ValueError, OverflowError, RecursionError):
        raise BridgeError("STORAGE_ERROR", "本机设置保存失败，请检查磁盘空间和写入权限") from None
