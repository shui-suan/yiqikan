# -*- coding: utf-8 -*-
"""Reads script-opts/yiqikan.conf (key=value lines, '#' comments)."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("yiqikan.config")

DEFAULTS = {
    # plugins that start with mpv
    "plugins": "sync,danmaku",
    # mpv.exe for the browser extension; auto = next to portable_config, then PATH
    "mpv_path": "auto",
    # connection
    "server": "",
    "password": "",
    "name": "",
    "room": "default",
    "auto_connect": "no",
    # built-in server
    "server_autostart": "no",
    "host_port": "8999",
    "host_password": "",
    # local files
    "media_dirs": "",
    "filename_privacy": "raw",
    # Personal view only. Keep existing portable filename_privacy=hash for sharing.
    "desktop_filenames": "yes",
    # remember where you stopped (history.json next to the personal list, never sent to a room)
    "watch_history": "yes",
    # in a room, a file opened directly in mpv: no = only for yourself (use
    # /share), yes = share it at once. Replaces local_load_action, which is ignored
    "share_opened_files": "no",
    # online videos
    "only_trusted_domains": "yes",
    "trusted_domains": "bilibili.com,b23.tv,youtube.com,youtu.be",
    # synchronisation (same meaning and defaults as Syncplay)
    "slowdown_threshold": "1.5",
    "rewind_threshold": "4.0",
    "fastforward_threshold": "5.0",
    "slow_on_desync": "yes",
    "rewind_on_desync": "yes",
    "fastforward_on_desync": "yes",
    "dont_slow_down_with_me": "no",
    "unpause_action": "if_others_ready",
    "pause_on_leave": "no",
    "ready_at_start": "no",
    "loop_playlist": "no",
    "loop_single": "no",
    "show_notifications": "yes",
    # the old side panel (plugin "panel"); the former switch "panel" is ignored
    "panel_browser": "auto",
    "panel_dock": "right",
    "panel_width": "420",
    "browse_width": "1000",
    "panel_bottom_gap": "64",
    "panel_profile": "",
    "panel_extra_args": "",
    "proxy": "",
    # Bilibili danmaku
    "danmaku": "auto",
    "danmaku_size": "46",
    "danmaku_duration": "9",
    "danmaku_area": "0.75",
    "danmaku_opacity": "0.85",
}

TRUE = {"yes", "true", "1", "on", "y"}


class Config:
    def __init__(self, values=None, path=None):
        self.path = path
        self.values = dict(DEFAULTS)
        if values:
            self.values.update({k: str(v) for k, v in values.items()})

    @classmethod
    def load(cls, path):
        values = {}
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    values[key.strip()] = value.strip()
        else:
            log.info("config %s not found, using defaults", path)
        return cls(values, path)

    def str(self, key):
        return self.values.get(key, DEFAULTS.get(key, ""))

    def bool(self, key):
        return self.str(key).strip().lower() in TRUE

    def float(self, key):
        try:
            return float(self.str(key))
        except ValueError:
            return float(DEFAULTS.get(key, "0") or 0)

    def int(self, key):
        try:
            return int(self.str(key))
        except ValueError:
            return int(DEFAULTS.get(key, "0") or 0)

    def list(self, key, seps=",;|"):
        raw = self.str(key)
        for s in seps[1:]:
            raw = raw.replace(s, seps[0])
        return [x.strip() for x in raw.split(seps[0]) if x.strip()]

    def set(self, key, value):
        self.values[key] = str(value)


def parse_hostport(text, default_port):
    """'host', 'host:port', '[v6]:port' or a bare IPv6 address."""
    text = (text or "").strip()
    if not text:
        return None, None
    if text.startswith("["):
        host, _, rest = text[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    elif text.count(":") == 1:
        host, port = text.split(":")
    else:
        host, port = text, ""
    try:
        port = int(port) if port else default_port
    except ValueError:
        return None, None
    if not host or not (0 < port < 65536):
        return None, None
    return host, port
