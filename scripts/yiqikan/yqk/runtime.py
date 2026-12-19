# -*- coding: utf-8 -*-
"""runtime.json: which bridges are running and how to reach them.

Only programs of the same Windows user can read it; the token in it is what
lets a program talk to the bridge.
"""
from __future__ import annotations

import json
import logging
import os

from .queue_store import file_lock, write_json

log = logging.getLogger("yiqikan.runtime")


def _path(data_dir):
    return os.path.join(data_dir, "runtime.json")


def instances(data_dir):
    """Running bridges, the preferred one first."""
    try:
        with open(_path(data_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
        rows = data.get("instances", [])
        if not isinstance(rows, list):
            return []
        found = [x for x in rows if isinstance(x, dict)
                 and all(isinstance(x.get(k), str) and x[k] for k in ("instance_id", "endpoint", "token"))]
    except (OSError, ValueError, AttributeError, RecursionError):
        return []
    first = data.get("default_instance_id")
    return sorted(found, key=lambda x: (x["instance_id"] != first,
                                        -x["started_at"] if type(x.get("started_at")) in (int, float) else 0))


def _save(data_dir, items, default):
    if not any(x.get("instance_id") == default for x in items):
        default = items[-1]["instance_id"] if items else None
    write_json(_path(data_dir), {"v": 1, "default_instance_id": default, "instances": items})
    if os.name != "nt":
        os.chmod(_path(data_dir), 0o600)


def register(data_dir, info):
    with file_lock(os.path.join(data_dir, "runtime.lock")):
        # A restarted companion owns the same mpv but a new pipe and token.
        pid = info.get("mpv_pid")
        replace = type(pid) is int and pid > 0
        items = [x for x in instances(data_dir) if x.get("instance_id") != info["instance_id"]
                 and not (replace and x.get("mpv_pid") == pid)]
        _save(data_dir, items + [info], info["instance_id"])


def unregister(data_dir, instance_id):
    with file_lock(os.path.join(data_dir, "runtime.lock")):
        items = instances(data_dir)
        left = [x for x in items if x["instance_id"] != instance_id]
        if len(left) != len(items):
            _save(data_dir, left, left[0]["instance_id"] if left else None)


def prefer(data_dir, instance_id):
    """The mpv window used last is the one the browser talks to."""
    items = instances(data_dir)
    if not items or items[0]["instance_id"] == instance_id:
        return
    with file_lock(os.path.join(data_dir, "runtime.lock")):
        _save(data_dir, instances(data_dir), instance_id)
