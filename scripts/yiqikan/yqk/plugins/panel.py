# -*- coding: utf-8 -*-
"""Plugin "panel": the old web side panel (an Edge / Chrome window next to
mpv). Off by default, opened with Alt+p; it will go away once the browser
extension's side panel covers what it does. It works on the room of the sync
plugin, so it needs that one.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import os
import time

from ..common import item_label, web_label
from ..media import is_url
from ..plugin import BridgePlugin

log = logging.getLogger("yiqikan.panel")
IN_MPV = "entry:mpv"
POSITIONS = {"left": "mpv 左边", "right": "mpv 右边", "inside": "mpv 窗口里面", "outside": "mpv 右边"}


class PanelPlugin(BridgePlugin):
    plugin_id = "panel"
    name = "旧版面板"
    version = "1.0.0"
    requires = ("sync",)
    help = ("—— 旧版面板 ——",
            "/panel                显示 / 隐藏面板（Alt+p）；/panel left、right、inside 换位置")

    async def on_enable(self, ctx):
        self.ctx = ctx
        self.bridge = ctx.bridge
        self.cfg, self.mpv, self.m = self.bridge.cfg, self.bridge.mpv, self.bridge.m
        self.lua, self.sys = self.bridge.lua, self.bridge.sys
        self.sync = self.bridge.plugins["sync"]
        self.web = None                 # Panel instance once started
        self.chatlog = collections.deque(maxlen=300)
        self._seen = -1
        self._current = None
        self._starter = None
        self._panel_task = asyncio.ensure_future(self._panel_loop())
        ctx.post(self._panel_toggle)

    async def on_disable(self):
        self._panel_task.cancel()
        web, self.web = self.web, None
        if web is not None:
            try:
                if self._starter and not self._starter.done():
                    # Let the browser attach its window so stop can identify
                    # and close this instance even during startup.
                    await asyncio.wait_for(self._starter, 2)
            except asyncio.TimeoutError:
                log.warning("panel startup interrupted")
            try:
                await asyncio.wait_for(web.stop(), 6)
            except Exception:
                log.exception("panel stop")
        self.lua("state", {"panel": False})

    async def on_event(self, event, data):
        if event == "notice":
            self._log_entry(data["kind"], data["text"], data.get("from"))
        elif event == "tick.1s":
            selected = (self.sync._room_session, self.sync.current)
            if selected != self._current:
                old, self._current = self._current, selected
                if old and old[0] != selected[0] and self.web and self.web.follow:
                    self.web.request_open("room")
                else:
                    self._follow_current()

    async def on_intercept_command(self, kind, payload, origin):
        if kind == "lua.key" and payload["name"] == "panel":
            await self._panel_toggle()
            return True
        if kind != "lua.command" or payload["cmd"] != "panel":
            return False
        side = payload["arg"].lower()
        if side in POSITIONS:
            self.cfg.set("panel_dock", "right" if side == "outside" else side)
            self.sys("面板位置：%s（想一直这样，就在 yiqikan.conf 里写 panel_dock = %s）" % (POSITIONS[side], side))
            if self.web is None or not self.web.started:
                await self._panel_toggle()
        elif not side:
            await self._panel_toggle()
        else:
            self.sys("用法：/panel、/panel left、/panel right、/panel inside", "error")
        return True

    # ------------------------------------------------------------ chat log
    def _log_entry(self, kind, text, sender=None):
        entry = {"kind": kind, "text": text, "ts": int(time.time())}
        if sender:
            entry["from"] = sender
        self.chatlog.append(entry)
        if self.web is not None and self.web.started:
            self.web.push({"type": "chat", "entry": entry})
            if kind == "error":
                self.web.push({"type": "toast", "text": text, "error": True})

    # -------------------------------------------------------------- panel
    async def _panel_toggle(self):
        if self._starter and not self._starter.done():
            return
        from ..panel import Panel
        if self.web is None or not self.web.started:
            self.sys("正在打开面板…")
            web = Panel(self.cfg, self.bridge.script_dir, self.mpv,
                        on_command=lambda cmd, trusted: self.ctx.post(self._on_panel, cmd, trusted),
                        on_closed=lambda: self.ctx.post(self._panel_closed, web))
            web.on_toast = self._toast
            self.web = web
            self._starter = asyncio.create_task(self._start_panel(web))
            return
        visible = await self.web.toggle()
        self.lua("state", {"panel": bool(visible)})

    async def _start_panel(self, web):
        try:
            await web.start()
        except Exception as exc:
            log.warning("panel start failed (%s)", type(exc).__name__)
            if self.web is web:
                self.web = None
                self.sys("无法打开面板，请检查浏览器和面板目录设置，按 Alt+p 重试", "error")
            await web.stop()
            return
        if self.web is web:
            self._seen = -1
            self.lua("state", {"panel": True})

    async def _panel_closed(self, web):
        if self.web is web:
            self.lua("state", {"panel": False})
            self.web = None
        await web.stop()

    async def _panel_loop(self):
        n = 0
        while True:
            await asyncio.sleep(0.25)
            n += 1
            w = self.web
            if w is None or not w.started:
                continue
            if self.bridge.activity == self._seen and n % 4:
                continue
            self._seen = self.bridge.activity
            try:
                pos = await self.mpv.get("time-pos")
                w.push(self._panel_state(pos))
                w.push(self._mini_state())
            except Exception:
                log.exception("panel push")

    def _where(self, name, mm):
        R = self.sync
        if R.current is not None and mm.get("item") == R.current:
            return "在看当前视频"
        if R.current is not None and mm.get("loading") == R.current:
            return "正在加载…"
        if mm.get("file"):
            return "在放别的：%s" % (mm["file"].get("name", "")[:40])
        if R.current is not None:
            return "没有打开当前视频"
        return ""

    def _panel_state(self, pos):
        R = self.sync
        it = R._current_item()
        path = self.m.get("path")
        if it is not None:
            title = item_label(it)
        elif path and self.bridge.is_substitute():
            title = "本机替代片源"
        elif path:
            title = web_label(path, self.m.get("media-title")) if is_url(path) else self.bridge.public_label(
                {"kind": "file", "name": os.path.basename(path)})
        else:
            title = ""
        in_room = R._in_room()
        paused = R.rs["paused"] if (in_room and it is not None) else bool(self.m.get("pause"))
        if in_room and it is not None and R.loaded_item == R.current and isinstance(pos, (int, float)):
            shown = float(pos)
        elif in_room and it is not None:
            shown = R._expected()
        else:
            shown = pos if isinstance(pos, (int, float)) else None
        note = ""
        if it is not None and R.missing == it.get("id"):
            note = "你没有这个文件"
        elif it is not None and R.pending_untrusted and R.pending_untrusted.get("id") == it.get("id"):
            note = "网站不在信任列表，在聊天里输入 /trust"
        elif it is not None and (R.loading is not None or R.lookup.play is not None):
            note = "加载中…"
        host = None
        if R.local_server is not None:
            from .sync import local_addresses
            port = R.local_server.port
            cached = getattr(self, "_addr_cache", None)
            if not cached or time.time() - cached[0] > 30:
                cached = self._addr_cache = (time.time(), local_addresses())
            addrs = []
            for ip in cached[1]:
                if ip.version == 6:
                    addrs.append({"addr": "[%s]:%d" % (ip, port), "kind": "公网 IPv6" if ip.is_global else "局域网 IPv6"})
                else:
                    addrs.append({"addr": "%s:%d" % (ip, port), "kind": "公网 IPv4" if ip.is_global else "局域网"})
            host = {"running": True, "port": port, "password": bool(R.local_server_password), "addrs": addrs}
        return {
            "type": "state",
            "connected": in_room,
            "connecting": R.net is not None and not in_room,
            "server": R.server_label,
            "room": R.room_name,
            "me": R.my_name,
            "ready": R.ready,
            "members": [dict(name=n, ready=bool(mm.get("ready")), where=self._where(n, mm),
                             lag=R.lags.get(n), me=(n == R.my_name),
                             here=R.current is not None and mm.get("item") == R.current,
                             loading=R.current is not None and mm.get("loading") == R.current)
                        for n, mm in sorted(R.members.items())],
            "items": [dict(id=x.get("id"), label=item_label(x), by=x.get("by"), kind=x.get("kind"),
                           current=(x.get("id") == R.current), missing=(x.get("id") == R.missing))
                      for x in R.items],
            "current": R.current,
            "play": {"title": title, "paused": paused, "pos": shown,
                     "dur": self.m.get("duration") if isinstance(self.m.get("duration"), (int, float)) else None,
                     "slowing": R.slowing, "note": note},
            "host": host or {"running": False},
            "form": {"server": self.cfg.str("server"), "room": R.room_name, "name": R.my_name,
                     "port": self.cfg.int("host_port") or 8999},
            "danmaku": {"visible": self.m.get(self.bridge.overlay_visibility()) is not False},
            "lastError": R.last_error,
        }

    def _mini_state(self):
        R = self.sync
        it = R._current_item()
        return {"type": "mini", "connected": R._in_room(), "room": R.room_name,
                "count": len(R.members), "title": item_label(it) if it else "",
                "seats": [{"name": n, "ready": bool(mm.get("ready")),
                           "here": R.current is not None and mm.get("item") == R.current}
                          for n, mm in sorted(R.members.items())]}

    def _toast(self, text):
        R = self.sync
        if self.web is not None:
            self.web.push({"type": "toast", "text": text})
            self.web.push({"type": "mini", "connected": R._in_room(), "room": R.room_name,
                           "count": len(R.members), "toast": text})

    async def _on_panel(self, cmd, trusted):
        c = cmd.get("cmd")
        R = self.sync
        if c == "hello":
            if self.web is not None:
                self.web.push({"type": "chatlog", "entries": list(self.chatlog)})
            return
        if c == "toolbar_hello":
            return
        if c == "add":
            text = str(cmd.get("url") or "").strip()
            if not text or (not trusted and not is_url(text)):
                return
            if not R.entered:
                # not in a room: play it for yourself / keep it in the personal list
                if cmd.get("play"):
                    await self.bridge.play_text(text, IN_MPV)
                else:
                    await self.bridge.command("queue.add", {"items": [{"input": text}]}, IN_MPV)
                    self._toast("已加入你的待播列表")
                return
            it = await R._make_item(text)
            if it is None:
                self._toast("看不懂这个地址")
                return
            play = bool(cmd.get("play"))
            R._publish_item(it, play, message="一起看：%s" if play else "已加入共享播放列表：%s")
            return
        if c == "browse_hide":
            if self.web is not None:
                self.web.request_open("room")
            return
        if c == "open":
            where = cmd.get("where")
            if self.web is None:
                return
            if where == "comments":
                it = R._current_item()
                if it is None or it.get("kind") != "url":
                    self._toast("当前视频没有网页，看不了评论")
                    return
                if not self.bridge.trusted(it["uri"]):
                    self._toast("网站尚未确认，请先确认播放来源")
                    return
                self._current = (R._room_session, R.current)
                self.web.request_open("comments", it["uri"])
            elif where in ("room", "bilibili", "youtube"):
                self.web.request_open(where)
            return
        if not trusted:
            return
        if c == "chat":
            await self.bridge.typed(str(cmd.get("text") or ""))
        elif c in ("select", "remove"):
            try:
                item_id = int(cmd.get("id"))
            except (TypeError, ValueError):
                return
            R._send({"t": "pl_select" if c == "select" else "pl_remove", "id": item_id})
        elif c == "move":
            try:
                R._send({"t": "pl_move", "id": int(cmd.get("id")), "to": int(cmd.get("to"))})
            except (TypeError, ValueError):
                return
        elif c in ("next", "prev"):
            if R.current is not None:
                R._send({"t": "pl_" + c, "from": R.current, "loop": self.cfg.bool("loop_playlist")})
        elif c == "clear":
            R._send({"t": "pl_clear"})
        elif c == "toggle_pause":
            await self.mpv.command("cycle", "pause")
        elif c == "seek":
            try:
                pos = max(0.0, float(cmd.get("pos")))
            except (TypeError, ValueError):
                return
            await self.mpv.command("seek", pos, "absolute")
        elif c == "ready":
            await R._cmd_ready()
        elif c == "connect":
            R.set_identity(cmd.get("room"), cmd.get("name"))
            password = cmd.get("password") if isinstance(cmd.get("password"), str) else None
            R.last_error = ""
            await R._connect(str(cmd.get("server") or "") or None, password)
        elif c == "disconnect":
            await R._disconnect()
        elif c == "server_start":
            R.set_identity(cmd.get("room"), cmd.get("name"))
            try:
                port = int(cmd.get("port") or 0) or None
            except (TypeError, ValueError):
                port = None
            pw = cmd.get("password") if isinstance(cmd.get("password"), str) else None
            await R._server_start(port, pw)
        elif c == "server_stop":
            await R._server_stop()
        elif c == "danmaku_toggle":
            await self.bridge._control("sub_visibility", {
                "visible": self.m.get(self.bridge.overlay_visibility()) is False})

    def _follow_current(self):
        """'评论' was opened: keep the panel on the current video's page."""
        w = self.web
        it = self.sync._current_item()
        if w is None or not w.started or not w.follow:
            return
        if (not self.sync._in_room() or self.sync.private or self.sync.waiting
                or it is None or it.get("kind") != "url" or not self.bridge.trusted(it["uri"])):
            w.request_open("room")
            return
        w.request_open("comments", it["uri"])
