# -*- coding: utf-8 -*-
"""The side panel: Edge (or Chrome) app windows driven over the DevTools
protocol and docked to mpv's window.

  * room window: our own page (panel/index.html, file://), always next to mpv;
  * browse window: Bilibili / YouTube / comments, opened on demand on the
    outer side of the room window (or the other side of mpv when there is no
    room), hidden again with "收起".

Both windows get the same injected script in an isolated JS world. Only the
room page may send every command; web sites may only add a video, navigate
or hide the browse window.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import re
import secrets
import shutil
import subprocess

from . import winapi
from .cdp import CDP, CDPError

log = logging.getLogger("yiqikan.panel")

WORLD = "yiqikan"
SAFE_FROM_SITES = {"add", "open", "toolbar_hello", "browse_hide"}
HOME_URLS = {"bilibili": "https://www.bilibili.com/", "youtube": "https://www.youtube.com/"}
MIN_BROWSE = 560

MAIN_WORLD_JS = r"""
(function () {
  if (location.href.indexOf('__YQK_PANEL_DIR__') === 0) return;
  var nav = function (u) {
    try { if (u) location.href = new URL(String(u), location.href).href; } catch (e) {}
    return null;
  };
  try { Object.defineProperty(window, 'open', { value: nav, configurable: true, writable: true }); }
  catch (e) { window.open = nav; }
})();
"""


class PanelError(Exception):
    pass


def find_browser(pref="auto"):
    pref = (pref or "auto").strip()
    if pref not in ("auto", "edge", "chrome"):
        if os.path.isfile(pref):
            return pref
        found = shutil.which(pref)
        if found:
            return found
        raise PanelError("找不到浏览器：%s" % pref)
    edge, chrome = [], []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                     os.environ.get("LOCALAPPDATA")):
            if base:
                edge.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
                chrome.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
        try:
            import winreg
            for exe, bucket in (("msedge.exe", edge), ("chrome.exe", chrome)):
                for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        key = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\" + exe)
                        bucket.append(winreg.QueryValue(key, None))
                    except OSError:
                        pass
        except ImportError:
            pass
    else:
        for name in ("microsoft-edge", "microsoft-edge-stable"):
            p = shutil.which(name)
            if p:
                edge.append(p)
        for name in ("google-chrome", "chromium", "chromium-browser"):
            p = shutil.which(name)
            if p:
                chrome.append(p)
    order = chrome + edge if pref == "chrome" else edge + chrome
    for p in order:
        if p and os.path.isfile(p):
            return p
    raise PanelError("找不到 Edge 或 Chrome 浏览器")


def compute_dock(mode, vis, client, work, pw, gap):
    """Where the room window goes. vis = mpv's visible window bounds, client =
    its video area, work = the monitor's work area; all (x, y, w, h).
    Returns ((x, y, w, h), video-margin-ratio-right, side used).

    right / left: next to mpv, outside its window; if that side of the screen
    has no room, try the other side; if neither has room (fullscreen or
    maximised mpv), fall back to inside.
    inside: over the right part of mpv's video area, the video moves left.
    """
    mode = (mode or "right").strip().lower()
    if mode == "outside":
        mode = "right"
    if mode not in ("right", "left", "inside"):
        mode = "right"
    vx, vy, vw, vh = vis
    ax, ay, aw, ah = work
    sides = {"right": ("right", "left"), "left": ("left", "right"), "inside": ()}[mode]
    for side in sides:
        if side == "right" and vx + vw + pw <= ax + aw:
            return (vx + vw, vy, pw, vh), 0.0, "right"
        if side == "left" and vx - pw >= ax:
            return (vx - pw, vy, pw, vh), 0.0, "left"
    cx, cy, cw, ch = client
    w = min(pw, int(cw * 0.6))
    return (cx + cw - w, cy, w, max(120, ch - gap)), (w / float(cw) if cw else 0.0), "inside"


def compute_browse(side, room, vis, client, work, bw, minw=MIN_BROWSE):
    """Where the browse window goes, given where the room window went.
    First choice: further out on the same side as the room window. Then the
    other side of mpv. Last resort: over mpv's video, next to the room."""
    rx, ry, rw, rh = room
    vx, vy, vw, vh = vis
    ax, ay, aw, ah = work
    cx, cy, cw, ch = client
    if side == "right":
        space = ax + aw - (rx + rw)
        if space >= minw:
            w = min(bw, space)
            return (rx + rw, ry, w, rh), "outside"
        space = vx - ax
        if space >= minw:
            w = min(bw, space)
            return (vx - w, vy, w, vh), "other-side"
        w = min(bw, int(cw * 0.85))
        return (cx + cw - w, cy, w, ch), "over-video"
    if side == "left":
        space = rx - ax
        if space >= minw:
            w = min(bw, space)
            return (rx - w, ry, w, rh), "outside"
        space = ax + aw - (vx + vw)
        if space >= minw:
            w = min(bw, space)
            return (vx + vw, vy, w, vh), "other-side"
        w = min(bw, int(cw * 0.85))
        return (cx, cy, w, ch), "over-video"
    # room window is inside mpv: browse sits just left of it, over the video
    w = min(bw, max(200, rx - cx))
    return (rx - w, ry, w, rh), "over-video"


class PanelWindow:
    """One app window (a page target) with the bridge installed."""

    def __init__(self, host, kind, marker):
        self.host = host
        self.kind = kind
        self.marker = marker
        self.target_id = None
        self.session = None
        self.main_frame = None
        self.page_url = ""
        self.iso_ctx = None
        self.contexts = {}
        self.hwnd = None
        self.visible = True
        self.alive = False
        self.titled = False

    async def attach(self, target_id):
        cdp = self.host.cdp
        self.target_id = target_id
        self.main_frame = target_id
        res = await cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        self.session = s = res["sessionId"]
        await cdp.send("Page.enable", session=s)
        await cdp.send("Runtime.enable", session=s)
        await cdp.send("Runtime.addBinding", {"name": self.host.bind, "executionContextName": WORLD}, session=s)
        await cdp.send("Page.addScriptToEvaluateOnNewDocument",
                       {"source": self.host.inject_js, "worldName": WORLD}, session=s)
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": self.host.main_js}, session=s)
        try:
            await cdp.send("Inspector.enable", session=s)
        except CDPError:
            pass
        # Navigation is tracked with Page events. Do not subscribe to request
        # bodies, headers or per-resource URLs just for diagnostic messages.
        self.alive = True

    async def navigate(self, url, timeout=30.0):
        try:
            res = await self.host.cdp.send("Page.navigate", {"url": url}, session=self.session, timeout=timeout)
        except CDPError:
            log.warning("could not navigate %s window", self.kind)
            self.host.toast("打开网页失败或超时，请检查网络后重试")
            return False
        if res.get("errorText"):
            reason = str(res["errorText"])
            if reason == "net::ERR_ABORTED":
                return False
            if not re.fullmatch(r"net::ERR_[A-Z0-9_]{1,60}", reason):
                reason = "加载失败"
            log.warning("could not navigate %s window (%s)", self.kind, reason)
            self.host.toast("打不开网页，请稍后重试（%s）" % reason)
            return False
        return True

    def evaluate(self, expr, context=None):
        params = {"expression": expr}
        if context is not None:
            params["contextId"] = context
        asyncio.ensure_future(self._eval(params))

    async def _eval(self, params):
        try:
            await self.host.cdp.send("Runtime.evaluate", params, session=self.session, timeout=5)
        except CDPError:
            pass

    def on_event(self, method, params):
        if method == "Runtime.bindingCalled":
            self.host._on_binding(self, params)
        elif method == "Inspector.targetCrashed":
            log.warning("%s page crashed, reloading", self.kind)
            url = self.host.panel_url if self.kind == "room" else self.page_url
            if url:
                asyncio.ensure_future(self.navigate(url))
        elif method == "Runtime.executionContextCreated":
            c = params.get("context") or {}
            aux = c.get("auxData") or {}
            self.contexts[c.get("id")] = {"origin": c.get("origin", ""), "name": c.get("name", ""),
                                          "frame": aux.get("frameId")}
            if c.get("name") == WORLD and aux.get("frameId") == self.main_frame:
                self.iso_ctx = c.get("id")
        elif method == "Runtime.executionContextDestroyed":
            cid = params.get("executionContextId")
            self.contexts.pop(cid, None)
            if cid == self.iso_ctx:
                self.iso_ctx = None
        elif method == "Runtime.executionContextsCleared":
            self.contexts.clear()
            self.iso_ctx = None
        elif method == "Page.frameNavigated":
            f = params.get("frame") or {}
            if not f.get("parentId"):
                self.main_frame = f.get("id")
                self.page_url = f.get("url", "") + f.get("urlFragment", "")
        elif method == "Page.navigatedWithinDocument":
            if params.get("frameId") == self.main_frame:
                self.page_url = params.get("url", self.page_url)


class Panel:
    def __init__(self, cfg, script_dir, mpv, on_command, on_closed):
        self.cfg = cfg
        self.script_dir = script_dir
        self.mpv = mpv
        self.on_command = on_command        # callback(cmd: dict, trusted: bool)
        self.on_closed = on_closed          # callback()
        self.on_toast = None                # callback(text)
        self.proc = None
        self.exe = None
        self.profile = None
        self.cdp = None
        self.bind = "__yqk_" + secrets.token_hex(6)
        self.room = PanelWindow(self, "room", "yqk" + secrets.token_hex(4))
        self.browse = None
        self.mpv_hwnd = None
        self.visible = False
        self.started = False
        self.reused = False
        self.follow = False
        self._navigation = None
        self._wanted = None
        self._navigating = False
        self.side = "right"
        self._margin = 0.0
        self._dock = None
        self._hidden_with_mpv = False
        self._closing = False
        self._popups = set()
        panel_dir = pathlib.Path(os.path.join(script_dir, "panel")).resolve()
        self.panel_dir_url = panel_dir.as_uri() + "/"
        self.panel_base = (panel_dir / "index.html").as_uri()
        self.blank_base = (panel_dir / "blank.html").as_uri()
        self.panel_url = self.panel_base + "?m=" + self.room.marker
        with open(str(panel_dir / "inject.js"), encoding="utf-8") as f:
            self.inject_js = (f.read().replace("__YQK_BIND__", self.bind)
                              .replace("__YQK_PANEL_BASE__", self.panel_base))
        self.main_js = MAIN_WORLD_JS.replace("__YQK_PANEL_DIR__", self.panel_dir_url)

    # --------------------------------------------------------------- utils
    @property
    def windows(self):
        return [w for w in (self.room, self.browse) if w is not None]

    @property
    def on_panel_page(self):
        return self.room.page_url.startswith(self.panel_base)

    def toast(self, text):
        if self.on_toast:
            self.on_toast(text)

    def _profile_dir(self):
        custom = self.cfg.str("panel_profile")
        if custom:
            return custom
        # portable_config/yiqikan-browser (keeps Bilibili / YouTube logins)
        return os.path.normpath(os.path.join(self.script_dir, "..", "..", "yiqikan-browser"))

    async def _probe(self, port_file):
        try:
            with open(port_file, encoding="utf-8") as f:
                lines = f.read().split()
            port, path = int(lines[0]), lines[1]
        except (OSError, ValueError, IndexError):
            return None
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1.0)
            w.close()
        except (OSError, asyncio.TimeoutError):
            return None
        return "ws://127.0.0.1:%d%s" % (port, path)

    async def _has_windows(self, ws):
        cdp = CDP()
        try:
            await cdp.connect(ws)
            infos = (await cdp.send("Target.getTargets", timeout=5)).get("targetInfos", [])
            return any(t.get("type") == "page" for t in infos)
        except (CDPError, OSError, asyncio.TimeoutError):
            return True       # unknown: leave it alone
        finally:
            cdp.close()

    async def _shutdown_leftover(self, ws, port_file):
        log.info("closing a leftover background browser")
        cdp = CDP()
        try:
            await cdp.connect(ws)
            await cdp.send("Browser.close", timeout=3)
        except (CDPError, OSError, asyncio.TimeoutError):
            pass
        finally:
            cdp.close()
        for _ in range(50):
            if await self._probe(port_file) is None:
                break
            await asyncio.sleep(0.1)

    def _launch_args(self, url, first):
        args = [self.exe, "--user-data-dir=" + self.profile]
        if first:
            args += ["--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
                     "--disable-sync", "--autoplay-policy=user-gesture-required",
                     "--disable-features=Translate,msEdgeSidebarV2,msHubApps,msUndersideButton,msEdgeShoppingUI",
                     "--window-size=%d,720" % (self.cfg.int("panel_width") or 420)]
            proxy = self.cfg.str("proxy")
            if proxy:
                args.append("--proxy-server=" + proxy)
            args += self.cfg.list("panel_extra_args", " ")
        args.append("--app=" + url)
        return args

    def _spawn(self, args):
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)

    async def _wait_target(self, prefix, timeout):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            infos = (await self.cdp.send("Target.getTargets")).get("targetInfos", [])
            for t in infos:
                if t.get("type") == "page" and t.get("url", "").startswith(prefix):
                    return t["targetId"]
            await asyncio.sleep(0.15)
        return None

    async def _new_app_window(self, url, prefix):
        """Open an app-mode window in the running browser: starting the browser
        again with --app hands the URL over to the running instance. Falls back
        to a normal window if that does not work."""
        try:
            p = self._spawn(self._launch_args(url, first=False))
        except OSError as e:
            log.info("could not start second window process: %s", e)
            p = None
        tid = await self._wait_target(prefix, 6.0)
        if p is not None and p.poll() is None and tid is None:
            p.kill()
        if tid is None:
            log.info("app window hand-over did not work, using a normal window")
            tid = (await self.cdp.send("Target.createTarget", {"url": url, "newWindow": True}))["targetId"]
        return tid

    # ------------------------------------------------------------- startup
    async def start(self):
        self.exe = find_browser(self.cfg.str("panel_browser"))
        self.profile = self._profile_dir()
        os.makedirs(self.profile, exist_ok=True)
        port_file = os.path.join(self.profile, "DevToolsActivePort")
        ws = await self._probe(port_file)
        if ws is not None and not await self._has_windows(ws):
            # Edge kept running in the background with no window left: restart
            # it, otherwise windows would open as normal browser windows
            await self._shutdown_leftover(ws, port_file)
            ws = None
        self.reused = ws is not None
        if ws is None:
            try:
                os.remove(port_file)
            except OSError:
                pass
            log.info("launching %s", os.path.basename(self.exe))
            self.proc = self._spawn(self._launch_args(self.panel_url, first=True))
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 25
            while ws is None:
                if loop.time() > deadline:
                    raise PanelError("浏览器没有启动调试接口（%s）" % self.exe)
                await asyncio.sleep(0.2)
                ws = await self._probe(port_file)
        self.cdp = CDP()
        self.cdp.on_event = self._on_event
        await self.cdp.connect(ws)
        await self.cdp.send("Target.setDiscoverTargets", {"discover": True})
        last = None
        for attempt in range(6):
            try:
                if self.reused:
                    tid = await self._new_app_window(self.panel_url, self.panel_url)
                else:
                    tid = await self._wait_target(self.panel_url, 10.0)
                    if tid is None:
                        raise PanelError("没找到面板窗口")
                await self.room.attach(tid)
                break
            except CDPError as e:
                # right after launch the browser may still swap the first page
                # target; an early attach then fails with "session not found"
                last = e
                log.info("attach attempt %d failed: %s", attempt + 1, e)
                await asyncio.sleep(0.5)
        else:
            raise PanelError("连不上面板页面：%s" % last)
        await self.room.navigate(self.panel_url)      # reload with the bridge in place
        self.started = True
        self.visible = True
        if winapi.IS_WINDOWS:
            self._dock = asyncio.ensure_future(self._dock_loop())
        log.info("panel ready (%s)", "shared browser" if self.reused else "new browser")

    # -------------------------------------------------------------- events
    def _window_for(self, session=None, target=None):
        for w in self.windows:
            if (session and w.session == session) or (target and w.target_id == target):
                return w
        return None

    def _on_event(self, method, params, session):
        if session:
            w = self._window_for(session=session)
            if w is not None:
                w.on_event(method, params)
            return
        if method == "Target.targetCreated":
            info = params.get("targetInfo") or {}
            opener = info.get("openerId")
            if info.get("type") == "page" and opener and self._window_for(target=opener):
                self._popups.add(info.get("targetId"))
                self._maybe_adopt(info)
        elif method == "Target.targetInfoChanged":
            self._maybe_adopt(params.get("targetInfo") or {})
        elif method in ("Target.targetDestroyed", "Target.detachedFromTarget"):
            tid = params.get("targetId")
            sid = params.get("sessionId")
            if self.room.target_id and (tid == self.room.target_id or (sid and sid == self.room.session)):
                if self.started and not self._closing:
                    asyncio.ensure_future(self._lost())
            elif self.browse is not None and (tid == self.browse.target_id or (sid and sid == self.browse.session)):
                log.info("browse window closed")
                self.follow = False
                self.browse = None

    def _maybe_adopt(self, info):
        tid, url = info.get("targetId"), info.get("url", "")
        if tid in self._popups and url and not url.startswith("about:"):
            self._popups.discard(tid)
            asyncio.ensure_future(self._adopt(tid, url))

    async def _adopt(self, tid, url):
        """A site opened a new window anyway: close it, show the URL in the browse window."""
        try:
            await self.cdp.send("Target.closeTarget", {"targetId": tid})
        except CDPError:
            pass
        if url.startswith(("http://", "https://")):
            await self.open_browse(url)

    def _on_binding(self, w, params):
        if params.get("name") != self.bind:
            return
        ctx = w.contexts.get(params.get("executionContextId")) or {}
        if ctx.get("name") != WORLD:
            return
        try:
            cmd = json.loads(params.get("payload") or "")
        except ValueError:
            return
        if not isinstance(cmd, dict) or not isinstance(cmd.get("cmd"), str):
            return
        trusted = (w is self.room and ctx.get("frame") == w.main_frame
                   and ctx.get("origin", "").startswith("file://")
                   and w.page_url.startswith(self.panel_base))
        if not trusted and cmd["cmd"] not in SAFE_FROM_SITES:
            log.warning("ignored a panel command from a web page")
            return
        cmd["_from"] = w.kind
        self.on_command(cmd, trusted)

    async def _lost(self):
        log.info("panel window closed")
        self._cancel_navigation()
        self.started = False
        self.visible = False
        if self._dock:
            self._dock.cancel()
        if self.browse is not None:
            try:
                await self.cdp.send("Target.closeTarget", {"targetId": self.browse.target_id}, timeout=3)
            except CDPError:
                pass
        await self._set_margin(0.0)
        self.on_closed()

    # ------------------------------------------------------------ actions
    def request_open(self, where, current_url=None):
        """Do not hold the bridge queue during a browser launch or page load.

        Finish attaching a new window once. During an actual navigation the
        next Page.navigate can supersede it without waiting for the old URL.
        """
        if self._closing or not self.started:
            return
        self.follow = where == "comments"
        if self._navigating:
            self._cancel_navigation()
        self._wanted = (where, current_url)
        if not self._navigation or self._navigation.done():
            self._navigation = asyncio.create_task(self._navigate())

    def _cancel_navigation(self):
        self._wanted = None
        if self._navigation:
            self._navigation.cancel()
            self._navigation = None
        self._navigating = False

    async def _navigate(self):
        while self._wanted and self.started and not self._closing:
            request, self._wanted = self._wanted, None
            try:
                await self.open(*request)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("could not open panel page: %s", type(exc).__name__)
                self.toast("浏览窗口打开失败，请再试一次")
                self.follow = False

    async def open(self, where, current_url=None):
        if where == "room":
            await self.hide_browse()
        elif where in HOME_URLS:
            self.follow = False
            await self.open_browse(HOME_URLS[where])
        elif where == "comments" and current_url:
            self.follow = True
            await self.open_browse(current_url + "#yqk-comments")
        elif isinstance(where, str) and where.startswith(("http://", "https://")):
            await self.open_browse(where)

    async def open_browse(self, url):
        b = self.browse
        if b is not None and b.alive:
            b.visible = True
            winapi.show(b.hwnd, True)
            await self._show_page(b, url)
            return
        marker = "yqk" + secrets.token_hex(4)
        blank = self.blank_base + "?m=" + marker
        tid = await self._new_app_window(blank, blank)
        b = PanelWindow(self, "browse", marker)
        await b.attach(tid)
        self.browse = b
        if winapi.IS_WINDOWS:
            # find the window while it still shows the marker in its title
            for _ in range(40):
                b.hwnd = winapi.find_window_by_title(marker)
                if b.hwnd:
                    break
                await asyncio.sleep(0.08)
            if b.hwnd and self.mpv_hwnd:
                winapi.make_panel(b.hwnd, self.mpv_hwnd)
        await self._show_page(b, url)

    async def _show_page(self, window, url):
        if self._wanted or self._closing or not self.started:
            return
        task = asyncio.current_task()
        if task is self._navigation:
            self._navigating = True
        try:
            await window.navigate(url)
        finally:
            if task is self._navigation:
                self._navigating = False

    async def hide_browse(self):
        b = self.browse
        if b is None:
            return
        self.follow = False
        b.visible = False
        winapi.show(b.hwnd, False)
        if not winapi.IS_WINDOWS:
            # without window control the best we can do is close it
            try:
                await self.cdp.send("Target.closeTarget", {"targetId": b.target_id}, timeout=3)
            except CDPError:
                pass
            self.browse = None

    def push(self, msg):
        """Send data to the room page; 'mini' goes to the site toolbar."""
        if not self.started or self.cdp is None:
            return
        data = json.dumps(msg, ensure_ascii=False)
        if msg.get("type") == "mini":
            for w in self.windows:
                if w.iso_ctx is not None and not w.page_url.startswith(self.panel_dir_url):
                    w.evaluate("globalThis.__yqkToolbar && globalThis.__yqkToolbar(%s)" % data, w.iso_ctx)
            return
        if self.on_panel_page:
            self.room.evaluate("window.__yqkRecv && window.__yqkRecv(%s)" % data)

    async def toggle(self):
        if not self.started:
            await self.start()
            return True
        self.visible = not self.visible
        self._hidden_with_mpv = False       # the dock loop hides it again if mpv is minimised
        winapi.show(self.room.hwnd, self.visible)
        if self.browse is not None and self.browse.visible:
            winapi.show(self.browse.hwnd, self.visible)
        if not self.visible:
            await self._set_margin(0.0)
        return self.visible

    async def stop(self):
        if self._closing:
            return
        self._closing = True
        self._cancel_navigation()
        self.started = False
        self.follow = False
        close_browser = False
        if self._dock:
            self._dock.cancel()
        await self._set_margin(0.0)
        if self.cdp is not None:
            # The companion that started the profile may leave first. Only
            # close targets owned by this instance while other pages exist.
            owned = {w.target_id for w in self.windows if w.target_id}
            try:
                for target in owned:
                    try:
                        await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=2)
                    except CDPError:
                        pass    # the user may have already closed this target
                targets = await self.cdp.send("Target.getTargets", timeout=2)
                if owned and not any(info.get("type") == "page" and info.get("targetId") not in owned
                                     for info in targets["targetInfos"]):
                    close_browser = True
                    await self.cdp.send("Browser.close", timeout=2)
            except (CDPError, OSError):
                pass
            self.cdp.close()
        if close_browser and self.proc is not None:
            try:
                await asyncio.get_running_loop().run_in_executor(None, self.proc.wait, 2)
            except subprocess.TimeoutExpired:
                log.warning("panel browser still closing")

    # ------------------------------------------------------------ docking
    async def _set_margin(self, value):
        if abs(value - self._margin) < 0.002:
            return
        self._margin = value
        try:
            await self.mpv.set("video-margin-ratio-right", round(value, 4))
        except Exception:
            pass

    def _geometry(self):
        scale = winapi.dpi_scale(self.mpv_hwnd)
        pw = int((self.cfg.int("panel_width") or 420) * scale)
        bw = int((self.cfg.int("browse_width") or 1000) * scale)
        gap = int(self.cfg.int("panel_bottom_gap") * scale)
        vis = winapi.visible_rect(self.mpv_hwnd)
        client = winapi.client_rect(self.mpv_hwnd)
        work = winapi.work_area(self.mpv_hwnd)
        room, margin, side = compute_dock(self.cfg.str("panel_dock"), vis, client, work, pw, gap)
        self.side = side
        browse, _ = compute_browse(side, room, vis, client, work, bw, int(MIN_BROWSE * scale))
        return room, margin, browse

    async def _dock_loop(self):
        loop = asyncio.get_running_loop()
        pid = await self.mpv.get("pid")
        deadline = loop.time() + 20
        while (self.room.hwnd is None or self.mpv_hwnd is None) and loop.time() < deadline:
            self.room.hwnd = self.room.hwnd or winapi.find_window_by_title(self.room.marker)
            self.mpv_hwnd = self.mpv_hwnd or winapi.find_mpv_window(pid)
            await asyncio.sleep(0.2)
        if self.room.hwnd is None or self.mpv_hwnd is None:
            log.warning("could not find windows to dock (panel=%s mpv=%s)", self.room.hwnd, self.mpv_hwnd)
            return
        log.info("dock: mpv windows %s", [winapi.describe(h) for h in winapi.mpv_windows(pid)])
        log.info("dock: using mpv %s, panel %s", winapi.describe(self.mpv_hwnd), winapi.describe(self.room.hwnd))
        winapi.make_panel(self.room.hwnd, self.mpv_hwnd)
        self.room.titled = True
        self.room.evaluate("document.title = '一起看'")
        last = {}
        topmost = None
        last_fg = None
        restores = 0
        n = 0
        while True:
            await asyncio.sleep(0.08)
            n += 1
            try:
                if not winapi.alive(self.mpv_hwnd):
                    self.mpv_hwnd = winapi.find_mpv_window(pid)
                    log.info("dock: mpv window changed to %s", winapi.describe(self.mpv_hwnd))
                    topmost = None
                    last.clear()
                    continue
                if n % 25 == 0 and winapi.minimized(self.mpv_hwnd):
                    # mpv may have more than one window: follow the one in use
                    best = winapi.find_mpv_window(pid)
                    if best and best != self.mpv_hwnd and not winapi.minimized(best):
                        log.info("dock: switching to mpv window %s", winapi.describe(best))
                        self.mpv_hwnd = best
                        last.clear()
                mpv_min = winapi.minimized(self.mpv_hwnd)
                if self.visible and mpv_min != self._hidden_with_mpv:
                    # hide with mpv when it is minimised, come back with it
                    log.info("dock: mpv %s, %s the panel", "minimised" if mpv_min else "restored",
                             "hiding" if mpv_min else "showing")
                    for w in self.windows:
                        if w.hwnd and w.visible:
                            winapi.show(w.hwnd, not mpv_min)
                    self._hidden_with_mpv = mpv_min
                    last.clear()
                    topmost = None
                if not self.visible or mpv_min:
                    continue
                for w in self.windows:
                    if w.hwnd and w.visible and (winapi.minimized(w.hwnd) or not winapi.shown(w.hwnd)):
                        # something minimised or hid the panel; Alt+p is the way to hide it
                        restores += 1
                        if restores <= 5:
                            log.info("dock: %s window was %s, showing it again", w.kind,
                                     "minimised" if winapi.minimized(w.hwnd) else "hidden")
                        winapi.show(w.hwnd, True)
                        last.clear()
                        topmost = None
                room, margin, browse = self._geometry()
                if last.get("room") != room:
                    winapi.move(self.room.hwnd, *room)
                    last["room"] = room
                await self._set_margin(margin)
                b = self.browse
                if b is not None and b.hwnd and b.visible:
                    if last.get("bh") != b.hwnd:
                        topmost = None          # a new window: apply ontop again
                    if last.get("browse") != browse or last.get("bh") != b.hwnd:
                        winapi.move(b.hwnd, *browse)
                        last["browse"], last["bh"] = browse, b.hwnd
                elif b is None or not b.visible:
                    last.pop("browse", None)
                # keep the panel windows above mpv: ontop=yes makes mpv topmost,
                # and clicking mpv would otherwise cover them
                top = winapi.is_topmost(self.mpv_hwnd)
                fg = winapi.foreground()
                if top != topmost or (fg == self.mpv_hwnd and last_fg != fg):
                    for w in self.windows:
                        if w.hwnd and w.visible:
                            winapi.set_topmost(w.hwnd, top)
                    topmost = top
                last_fg = fg
            except Exception:
                log.exception("dock loop")
                await asyncio.sleep(1)
