# -*- coding: utf-8 -*-
"""Plugin "danmaku": loads the Bilibili danmaku of the current video as a
subtitle track (the work itself is done in yqk/danmaku.py)."""
from __future__ import annotations

import asyncio
import functools
import logging
import os

from .. import danmaku, preferences
from ..common import BridgeError
from ..media import is_url
from ..plugin import BridgePlugin

log = logging.getLogger("yiqikan.danmaku")


def old_script(script_dir):
    """The user's former bilibili_danmaku.lua, next to our own folder."""
    return os.path.isfile(os.path.join(os.path.dirname(script_dir), "bilibili_danmaku.lua"))


class DanmakuPlugin(BridgePlugin):
    plugin_id = "danmaku"
    name = "B站弹幕"
    version = "1.0.0"
    help = ("—— 弹幕 ——", "B站视频会自动加载弹幕，按 v 显示 / 隐藏")

    @classmethod
    def wanted(cls, cfg, script_dir):
        mode = cfg.str("danmaku").lower()
        if mode == "auto" and old_script(script_dir):
            log.info("bilibili_danmaku.lua found, danmaku left to it")
            return False
        return mode != "no"

    async def on_enable(self, ctx):
        self.ctx = ctx
        self.cfg = ctx.bridge.cfg
        self.cache = os.path.normpath(os.path.join(ctx.bridge.script_dir, "..", "..", "yiqikan-cache", "danmaku"))
        self.settings_file = os.path.join(ctx.data_dir, "settings.json")
        self.defaults = {key: self.cfg.float("danmaku_" + key) for key in self.limits}
        self.defaults["size"] = self.cfg.int("danmaku_size")
        self.options = self._settings(preferences.load(self.settings_file))
        self.token = 0
        self.url = self.source = self.gate = None
        self.count = None
        asyncio.get_running_loop().run_in_executor(None, danmaku.clean_cache, self.cache)
        state = ctx.bridge
        if state.m.get("duration") is not None:      # switched on while something is playing
            self._start(state.m.get("path"))

    async def on_disable(self):
        self._start(None)
        await self.ctx.clear_overlay("danmaku")

    async def on_event(self, event, data):
        if event == "media.loaded":
            self._start(data["path"])
        elif event == "mpv.event" and data.get("event") == "end-file":
            if data.get("playlist_entry_id", self.ctx.bridge.entry) == self.ctx.bridge.entry:
                self._start(None)
        elif event == "market.style":
            await self.ctx.clear_overlay("danmaku")
            self._start(self.ctx.bridge.m.get("path"))

    limits = {"size": (20, 80), "duration": (4, 20), "area": (0.1, 1), "opacity": (0.1, 1)}

    @classmethod
    def _validate(cls, args):
        if not isinstance(args, dict) or not args or not set(args) <= cls.limits.keys():
            raise BridgeError("BAD_REQUEST", "弹幕参数无效")
        for key, val in args.items():
            low, high = cls.limits[key]
            if type(val) not in (float, int) or not low <= val <= high or (key == "size" and type(val) is not int):
                raise BridgeError("BAD_REQUEST", "弹幕参数超出范围")
        return args

    def _settings(self, data):
        result = dict(self.defaults)
        for key in self.limits:
            if key in data:
                try:
                    result.update(self._validate({key: data[key]}))
                except BridgeError:
                    continue
        return result

    async def on_call(self, action, args):
        if action != "settings":
            return await super().on_call(action, args)
        if self._preset():
            raise BridgeError("PRESET_ACTIVE", "当前使用弹幕预设，请在插件市场里调整或停用")
        stored = preferences.update(self.settings_file, self._validate(args), normalize=self._settings)
        self.options = self._settings(stored)
        self._start(self.ctx.bridge.m.get("path"))
        ui = self.get_ui_state()
        self.ctx.emit_plugin_event("settings", ui)
        return ui

    def _preset(self):
        runtime = getattr(self.ctx.bridge, "market", None)
        return runtime.style if runtime else None

    def get_ui_state(self):
        preset = self._preset()
        return {"count": self.count, "settings": dict(preset or self.options), "preset": bool(preset)}

    def _start(self, path):
        self.token += 1
        self.count = None
        if not path or not is_url(path) or not danmaku.is_bilibili(path):
            self.url = self.source = self.gate = None
            return
        if self.url != path:
            self.url = path
            self.source = danmaku.SessionSource()
            self.gate = asyncio.Lock()
        asyncio.ensure_future(self._fetch(path, self.token, self.gate))

    async def _fetch(self, url, token, gate):
        # Coalesce changes while an earlier render is in flight. A different
        # episode gets its own gate and never waits for the old server request.
        async with gate:
            if token != self.token:
                return
            opts = dict(self._preset() or self.options)
            try:
                render = functools.partial(danmaku.build, url, self.cache, self.cfg.str("proxy"),
                                           source=self.source, **opts)
                res = await asyncio.get_running_loop().run_in_executor(None, render)
            except Exception as e:
                log.info("danmaku unavailable (%s)", type(e).__name__)
                res = e
        self.ctx.post(self._done, token, res)

    async def _done(self, token, res):
        if token != self.token:             # another video meanwhile
            return
        if isinstance(res, Exception):
            self.ctx.bridge.sys("弹幕加载失败，请稍后重试", "error")
            return
        path, _title, kept, _dropped = res
        try:
            await self.ctx.set_overlay_track("danmaku", path, "B站弹幕")
        except BridgeError as exc:
            self.ctx.bridge.sys(exc.message, "error")
            return
        self.count = kept
        if self.cfg.bool("show_notifications"):
            self.ctx.bridge.sys("已加载弹幕%s" % ("（%d 条）" % kept if kept else ""))
        self.ctx.emit_plugin_event("loaded", {"count": kept})
