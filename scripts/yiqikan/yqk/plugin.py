# -*- coding: utf-8 -*-
"""Plugin interface (see BRIDGE_PROTOCOL.md, section 5).

Plugins run inside the bridge's event loop and are called one after another
from the bridge's queue, so they never run at the same time. Every call goes
through Bridge._guard(): an exception is logged and reported once, and the
video keeps playing.

Events a plugin gets in on_event():
  media.opening  {target, origin}   the user opens something for himself
  media.loaded   {path, origin}     origin is None when the bridge did not open it
  mpv.event      raw mpv event; property changes also carry the old value
  notice         {kind, text}       a message shown to the user
  tick.1s        {}
"""
from __future__ import annotations

import importlib
import json
import logging
import os

from .queue_store import file_lock, write_json

log = logging.getLogger("yiqikan.plugin")

# id -> (module, class, name shown to the user)
BUILTIN = {
    "sync": ("yqk.plugins.sync", "SyncPlugin", "同步房间"),
    "danmaku": ("yqk.plugins.danmaku", "DanmakuPlugin", "B站弹幕"),
    "panel": ("yqk.plugins.panel", "PanelPlugin", "旧版面板"),
}


def choices(data_dir):
    """What the user switched on or off by hand; wins over the config file."""
    try:
        with open(os.path.join(data_dir, "plugins.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(v, bool)}
    except (OSError, ValueError, AttributeError):
        return {}


def remember(data_dir, plugin_id, enabled):
    with file_lock(os.path.join(data_dir, "plugins.lock")):
        data = choices(data_dir)
        data[plugin_id] = bool(enabled)
        write_json(os.path.join(data_dir, "plugins.json"), data)


def enabled_at_start(cfg, script_dir, data_dir):
    listed = [x.lower() for x in cfg.list("plugins")]
    chosen = choices(data_dir)
    out = []
    for pid in BUILTIN:
        if pid in chosen:
            if chosen[pid]:
                out.append(pid)
        elif pid in listed:
            try:
                if create(pid).wanted(cfg, script_dir):
                    out.append(pid)
            except Exception:
                log.exception("plugin %s is broken", pid)
    return out


class BridgePlugin:
    plugin_id = ""
    name = ""
    version = "1.0.0"
    help = ()                       # lines for /help
    requires = ()                   # plugins that have to run first

    ctx = None

    async def on_enable(self, ctx):
        self.ctx = ctx

    async def on_disable(self):
        pass

    async def on_event(self, event_type, data):
        pass

    async def on_intercept_command(self, cmd_type, payload, origin):
        """Return True when the plugin took care of the command itself."""
        return False

    async def on_call(self, action, args):
        return {}

    def get_ui_state(self):
        return {}

    def owns_playback(self):
        """True while the plugin decides what plays (a room): the personal
        list then does not move on by itself."""
        return False

    @classmethod
    def wanted(cls, cfg, script_dir):
        """False = stays off unless the user switches it on."""
        return True


class PluginContext:
    """What a plugin gets to work with."""

    def __init__(self, bridge, plugin_id):
        self.plugin_id = plugin_id
        self.origin = "plugin:" + plugin_id
        # Built-in plugins only. Other plugins should stick to the methods below.
        self.bridge = bridge
        self._owner = bridge.plugins.get(plugin_id)

    # 1) read
    def get_playback_state(self):
        return self.bridge.playback_state()

    def get_personal_queue(self):
        return self.bridge.public_queue()

    def get_config(self, key):
        return self.bridge.cfg.str(key)

    # 2) ask for playback control (white list and trusted sites are enforced)
    async def request_control(self, action, payload=None):
        return await self.bridge.command(action, payload or {}, self.origin)

    # 3) output
    def emit_plugin_event(self, name, data):
        self.bridge.emit_entry("plugin.event", {"plugin_id": self.plugin_id, "name": name, "data": data})

    def toast(self, level, text):
        self.bridge.toast(level, text)

    def osd(self, kind, payload):
        self.bridge.lua(kind, payload)

    async def set_overlay_track(self, layer_id, path, title):
        await self.bridge.set_overlay(self.plugin_id + "/" + layer_id, path, title)

    async def clear_overlay(self, layer_id):
        await self.bridge.clear_overlay(self.plugin_id + "/" + layer_id)

    def post(self, fn, *args):
        """Run an async function in the bridge's queue (use this from tasks and
        callbacks instead of touching state directly)."""
        if self._owner is not None and self.bridge.plugins.get(self.plugin_id) is self._owner:
            self.bridge.post_for(self.plugin_id, fn, *args)

    # 4) private storage
    @property
    def data_dir(self):
        d = os.path.join(self.bridge.store.dir, "plugins", self.plugin_id)
        os.makedirs(d, exist_ok=True)
        return d


def create(plugin_id):
    module, cls, _ = BUILTIN[plugin_id]
    return getattr(importlib.import_module(module), cls)()
