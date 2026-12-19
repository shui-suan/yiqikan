# -*- coding: utf-8 -*-
"""Plugin "danmaku": loads the Bilibili danmaku of the current video as a
subtitle track (the work itself is done in yqk/danmaku.py)."""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import os

from .. import danmaku
from ..common import BridgeError
from ..queue_store import write_json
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
        self.options = {key: self.cfg.float("danmaku_" + key) for key in self.limits}
        self.options["size"] = self.cfg.int("danmaku_size")
        try:
            with open(self.settings_file, encoding="utf-8") as f:
                self.options.update(self._validate(json.load(f)))
        except (OSError, ValueError, BridgeError):
            pass
        self.token = 0
        self.url = None
        self.count = None
        asyncio.get_running_loop().run_in_executor(None, danmaku.clean_cache, self.cache)
        state = ctx.bridge
        if state.m.get("duration") is not None:      # switched on while something is playing
            self._start(state.m.get("path"))

    async def on_disable(self):
        self.token += 1
        await self.ctx.clear_overlay("danmaku")

    async def on_event(self, event, data):
        if event == "media.loaded":
            self._start(data["path"])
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

    async def on_call(self, action, args):
        if action != "settings":
            return await super().on_call(action, args)
        if self._preset():
            raise BridgeError("PRESET_ACTIVE", "当前使用弹幕预设，请在插件市场里调整或停用")
        options = dict(self.options, **self._validate(args))
        write_json(self.settings_file, options)
        self.options = options
        self._start(self.ctx.bridge.m.get("path"))
        return self.get_ui_state()

    def _preset(self):
        runtime = getattr(self.ctx.bridge, "market", None)
        return runtime.style if runtime else None

    def get_ui_state(self):
        preset = self._preset()
        return {"count": self.count, "settings": dict(preset or self.options), "preset": bool(preset)}

    def _start(self, path):
        self.token += 1
        self.count = None
        if path and is_url(path) and danmaku.is_bilibili(path):
            asyncio.ensure_future(self._fetch(path, self.token))

    async def _fetch(self, url, token):
        cfg = self.cfg
        opts = dict(self._preset() or self.options)
        try:
            res = await asyncio.get_running_loop().run_in_executor(
                None, functools.partial(danmaku.build, url, self.cache, cfg.str("proxy"), **opts))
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
        await self.ctx.set_overlay_track("danmaku", path, "B站弹幕")
        self.count = kept
        if self.cfg.bool("show_notifications"):
            self.ctx.bridge.sys("已加载弹幕%s" % ("（%d 条）" % kept if kept else ""))
        self.ctx.emit_plugin_event("loaded", {"count": kept})
