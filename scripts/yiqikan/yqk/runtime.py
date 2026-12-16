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
        found = [x for x in data.get("instances", []) if isinstance(x, dict) and x.get("endpoint") and x.get("token")]
    except (OSError, ValueError, AttributeError):
        return []
    first = data.get("default_instance_id")
    return sorted(found, key=lambda x: (x.get("instance_id") != first, -(x.get("started_at") or 0)))


def _save(data_dir, items, default):
    if not any(x.get("instance_id") == default for x in items):
        default = items[-1]["instance_id"] if items else None
    write_json(_path(data_dir), {"v": 1, "default_instance_id": default, "instances": items})
    if os.name != "nt":
        os.chmod(_path(data_dir), 0o600)


def register(data_dir, info):
    with file_lock(os.path.join(data_dir, "runtime.lock")):
        items = [x for x in instances(data_dir) if x["instance_id"] != info["instance_id"]]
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
