# -*- coding: utf-8 -*-
"""The bridge: connects entries (mpv's input box, the browser extension) with
the player. It opens videos, keeps the personal list and passes events to the
plugins. Rooms, danmaku and the old side panel are plugins; everything here
works without any of them.

mpv events, requests, timer ticks and plugin callbacks all go through one
queue and are handled in order, so there are no races between handlers. For
the same reason nothing in here may wait for a later mpv event: play() returns
a future that is resolved when mpv reports the result.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import shutil
import time
from collections import deque
from functools import partial

from . import plugin as plugins_
from . import queue_store
from . import comments
from . import components
from . import private_library
from . import subtitles
from .common import (APP_VERSION, BridgeError, as_number, as_pos, fmt_time, item_label, now,
                     live_page, room_title, web_label, without_paths)
from .media import (EXTRACTOR_HINT, confirmed_host, expand_short_url, host_of, is_short_link, is_trusted, is_url,
                    missing_extractor, normalize_url, same_target)
from .history import PAGE as HISTORY_PAGE
from .history import Bookmarks, History, id_of, item_for, key_of, media_id
from .live import LiveWindow, RECOVERY_INTERVAL, expose_variants, failure_hint, probe_before_start
from .media_repair import MediaRepair, classify as repair_hint, FAIL_NOTE, SOFT_FAIL
from .mpvipc import MpvError, sample_position
from .player_adapter import MpvAdapter, capabilities
from .playback_tools import COMMANDS as TOOL_COMMANDS, AudioStall, PlaybackTools
from .shield import Shield
from .quality import QualitySwitch
from .sleep_timer import AutoNext, SleepTimer
from .seek_undo import SeekUndo
from .subtitle_room import SubtitleRoom
from .watch_cache import WatchAttempt
from .queue_store import QueueStore, make_item, public_label, target_of

log = logging.getLogger("yiqikan.core")


def video_rect(dims):
    """mpv 的实际画面相对于窗口的位置。裁切放大时负边距有意义，不能截到零。"""
    if not isinstance(dims, dict):
        return None
    values = [dims.get(k) for k in ("w", "h", "ml", "mt", "mr", "mb")]
    if not all(type(v) in (float, int) and -1e7 <= v <= 1e7 for v in values):
        return None
    w, h, left, top, right, bottom = values
    if min(w, h, w - left - right, h - top - bottom) < 1:
        return None
    return ",".join(f"{v:.8g}" for v in (left / w, top / h,
                                          (w - left - right) / w, (h - top - bottom) / h))


OBSERVED = ["pause", "path", "duration", "file-size", "eof-reached",
            "paused-for-cache", "speed", "media-title", "sub-visibility", "focused",
            "volume", "mute", "brightness", "height", "vid", "secondary-sub-visibility"]
IDLE_MEDIA = {"path": None, "duration": None, "file-size": None, "media-title": None,
              "height": None, "vid": None, "eof-reached": False, "paused-for-cache": False}
SUBSTITUTE_ENTRY = "user-data/yiqikan-substitute-entry"
LOAD_TIMEOUT = 25.0            # the browser pauses its own video after our answer
LINK_TIMEOUT = 8.0
LINK_WORKERS = 4
EXTERNAL = "entry:"            # origins of requests made by the user
IN_MPV = "entry:mpv"           # ... typed or pressed inside mpv

HELP = [
    "直接粘贴网址或文件路径 = 马上播放",
    "/open 网址或文件       马上播放（在房间里也只有你自己看）",
    "/add 网址或文件        加到待播列表，不打断正在放的",
    "/pl                    待播列表（Alt+l）",
    "/sel 序号  /del 序号   播放 / 删除一项",
    "/next  /prev  /clear   下一个 / 上一个 / 清空",
    "/my …                  在房间里时，这样操作自己的待播列表：/my、/my 3、/my add 网址",
    "/seek 1:23 或 +30      跳转",
    "/pause                 暂停 / 继续",
    "/trust                 允许当前不在信任列表里的网站（本次有效）",
    "/plugin [名字 on|off]  查看 / 开关插件",
]


def parse_time(text, current):
    text = text.strip()
    rel = 0
    if text[:1] in "+-":
        rel = 1 if text[0] == "+" else -1
        text = text[1:]
    if not re.match(r"^\d+(?::\d{1,2}){0,2}(?:\.\d+)?$", text):
        return None
    secs = 0.0
    for part in text.split(":"):
        secs = secs * 60 + float(part)
    if rel:
        return max(0.0, (current or 0.0) + rel * secs)
    return secs


def _buffer_end(state, pos, duration):
    """Return the contiguous local buffer, including unseekable read-ahead."""
    ranges = state.get("seekable-ranges") if isinstance(state, dict) else None
    if not isinstance(ranges, list) or len(ranges) > 256:
        return None
    spans = []
    for row in ranges:
        if isinstance(row, dict):
            start, end = as_number(row.get("start")), as_pos(row.get("end"))
            if start is not None and end is not None and start < end:
                spans.append((start, end))
    until = pos
    next_start = None
    for start, end in sorted(spans):
        if start > until:
            next_start = start
            break
        until = max(until, end)
    # Long GOPs can leave the last 15 s readable but not yet seekable. A
    # cache-end alone might belong to an earlier seek. Require actual data,
    # consistent timestamps and a reader near the playhead (decoder lead can
    # exceed a second). Never extend into a separate seekable interval.
    reader = as_pos(state.get("reader-pts"))
    ahead = as_pos(state.get("cache-duration"))
    end = as_pos(state.get("cache-end"))
    if (end is not None and end > until and (next_start is None or end < next_start)
            and reader is not None and abs(reader - pos) <= 2
            and ahead and abs(end - reader - ahead) <= .01
            and (as_number(state.get("fw-bytes")) or 0) > 0):
        until = end
    return min(until, duration) if until > pos else None


class Bridge:
    def __init__(self, ipc_path, cfg, lua_name="yiqikan", script_dir=None, data_dir=None, control=False, adapter=None):
        self.cfg = cfg
        self.mpv = adapter if adapter is not None else MpvAdapter(ipc_path)
        self.engine = self.mpv.engine
        self.capabilities = capabilities(self.engine)
        self.lua_name = lua_name
        self.script_dir = script_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.instance_id = "yqk-" + secrets.token_hex(4)
        # Don't hold the shared playback, room and chat queue for the three
        # seconds a standalone importer can afford to wait for another writer.
        self.store = QueueStore(data_dir, cfg.str("filename_privacy"), lock_timeout=.04)
        self._local_names = ("yiqikan-desktop-" in str(getattr(self.mpv, "path", ""))
                             and cfg.bool("desktop_filenames"))
        self.journal = None
        if "yiqikan-desktop-" in str(getattr(self.mpv, "path", "")):
            from .watch_journal import WatchJournal
            self.journal = WatchJournal(self)
            self.capabilities["diary"] = True
            self.capabilities.update(diary_recap=True, diary_reunion=True, diary_revisit=True)
        self._bookmarks = Bookmarks(self.store.dir, lock_timeout=.04)
        self.history = History(self.store.dir, cfg.str("filename_privacy"), cfg.bool("watch_history"),
                               lock_timeout=.04)
        self.queue = None
        self.m = {k: None for k in OBSERVED}
        self.live_window = LiveWindow()
        self._live_recovery_after = 0.0
        self.pos = self.tick_sample_at = None
        self._buffer_probe = self._buffered_until = None
        self._seek_started = None
        self.frame_ready = False        # the first picture of this file is on screen (playback-restart)
        self.loading = None             # an open that mpv has not confirmed yet
        self.entry = None               # mpv's number for the file it is opening / playing
        self._removed_entries = None    # suppress queued mpv events until the next start-file
        self._share_source = None       # (mpv id, confirmed path, original target), never serialized
        # A late load can outlive its room. Keep only opaque player ids here,
        # independent of the room's short-lived substitute binding.
        self._substitute_entries = deque(maxlen=16)
        self._substitute_pending = None
        self._library = None
        self._needs_title = False
        self._quality = QualitySwitch(self)
        self.sleep_timer = SleepTimer(self)
        self.seek_undo = SeekUndo(self)
        self.playback_tools = PlaybackTools(self)
        self.shield = Shield(self)
        self.repair = MediaRepair(self)
        self.audio_stall = AudioStall(self)
        self.subtitle_room = SubtitleRoom(self)
        self.auto_next = AutoNext(self)
        self._spire = None  # in-memory solo route, independent of any room
        self.replay = None  # lazy, desktop-only local timeline
        self._quality_reopen_after = 0.0
        self.market = None
        self._market_file = os.path.join(self.store.dir, "market", "installed.json")
        self._market_stamp = None
        self._comment_task = None
        self._previews = None
        self._posters = None
        self._comment_feed = None
        self._library_reads = set()
        self._lists = None  # optional local collection previews
        self._titles = None
        if "yiqikan-desktop-" in str(getattr(self.mpv, "path", "")):
            from .queue_titles import QueueTitles
            self._titles = QueueTitles(self)
        self._short_reads = {}       # exact URL -> worker, deadline, number of callbacks
        self._short_open = None
        self._short_item_id = None
        self.end_pref = "next"
        self.follow_pref = "ready"
        self._redirects = {}
        self.item_id = None             # entry of the personal list that is playing
        self._played_id = None
        self._played_retry = None
        self.item_index = None          # its place, for when it gets removed meanwhile
        self.pending_trust = None
        self.session_trusted = set()
        self.plugins = {}               # enabled plugins, in the order they get events
        self.activity = 0               # counts handled events
        self._last_origin = IN_MPV
        self.held_speed = None          # speed to go back to after a long press (control.boost)
        self._reported = set()
        self._hold = {}
        self._saved_open = None
        self._overlays = {}
        self._caption_files = {}
        self._danmaku_visible = None
        self._deno_warned = False
        self._managed_deno = None
        self._queue_stamp = None
        self.control = None
        if control:
            from .control import ControlServer
            self.control = ControlServer(self)

    # =============================================================== plumbing
    async def run(self):
        self.queue = asyncio.Queue()
        self.mpv.on_event = self._receive_mpv
        await self.mpv.connect()
        if self.engine == "mpv":
            self.mpv.send_nowait("request_log_messages", "error")
            if "yiqikan-desktop-" in str(self.mpv.path):
                await self.playback_tools.start()
                if os.environ.get("YQK_DESKTOP_YTDLP"):
                    try:
                        await components.refresh(self, "deno", startup=True)
                    except (BridgeError, OSError):
                        log.warning("optional runtime unavailable")
        # Each observer has its own request ID. Queue the registrations together,
        # then wait for all replies before starting the event consumer.
        observe = OBSERVED + ["aid", "osd-dimensions"] if self.engine == "mpv" else OBSERVED
        await asyncio.gather(*(self.mpv.observe(prop) for prop in observe))
        self.lua("state", {"hello": True, "connected": False})
        consumer = asyncio.ensure_future(self._consume())
        await self._setup()
        ticker = asyncio.ensure_future(self._ticker())
        if self.control:
            try:
                await self.control.start()
            except OSError as e:
                log.error("control channel not available: %s", e)
        await self.mpv.closed.wait()
        self.audio_stall.reset()
        self.auto_next.cancel(notify=False)
        self.sleep_timer.close()
        if self._library:
            await self._library.close()
        if self._lists:
            self._lists.close()
        if self._titles:
            self._titles.close()
        if getattr(self, "_browser_lists", None):
            self._browser_lists.close()
        if self.replay:
            self.replay.clear()
        self._quality.reset()
        log.info("mpv closed, shutting down")
        self._history(end=True)
        ticker.cancel()
        consumer.cancel()
        subtitles.clear(self)
        self._clear_buffer()
        if self._previews:
            await self._previews.close()
        if self._posters:
            await self._posters.close()
        if self.control:
            await self.control.stop()
        for pid in reversed(list(self.plugins)):
            p = self.plugins[pid]
            try:
                await asyncio.wait_for(self._guard(p, p.on_disable), 8)
            except asyncio.TimeoutError:
                log.error("plugin %s did not stop in time", pid)
        self.plugins.clear()

    async def _setup(self):
        from . import winapi
        if self.engine == "mpv" and winapi.blocks_drag_and_drop():
            self.sys("mpv 正在以管理员身份运行：这样从资源管理器往 mpv 里拖文件会没反应，"
                     "建议取消 mpv.exe 的“以管理员身份运行”", "error")
        proxy = self.cfg.str("proxy")
        if proxy and self.engine == "mpv":
            try:
                await self.mpv.command("change-list", "ytdl-raw-options", "append", "proxy=" + proxy)
            except MpvError as e:
                log.info("could not set yt-dlp proxy: %s", e)
        self._queue_stamp = self.store.stamp()
        self._poll_market()
        desktop = "yiqikan-desktop-" in str(getattr(self.mpv, "path", ""))
        for pid in plugins_.enabled_at_start(self.cfg, self.script_dir, self.store.dir, desktop=desktop):
            if pid in self._available_plugins():
                self.post(self.enable_plugin, pid)
        self.post(self._adopt)

    async def _ticker(self):
        while True:
            await asyncio.sleep(1.0)
            self.post(self._on_tick)

    def post(self, fn, *args):
        """Run an async function in the queue."""
        self.queue.put_nowait((None, fn, args))

    def post_for(self, plugin_id, fn, *args):
        owner = self.plugins.get(plugin_id)
        if owner is not None:
            self.queue.put_nowait((owner, fn, args))

    async def _consume(self):
        while True:
            owner, fn, args = await self.queue.get()
            self.activity += 1
            if owner is not None:
                if self.plugins.get(owner.plugin_id) is owner:      # not switched off meanwhile
                    await self._guard(owner, fn, *args)
                continue
            try:
                await fn(*args)
            except MpvError as e:
                log.info("mpv error in %s: %s", getattr(fn, "__name__", fn), e)
            except BridgeError as e:
                self.complain(e)
            except Exception:
                log.exception("error in %s", getattr(fn, "__name__", fn))

    async def _guard(self, plugin, fn, *args):
        """Every call into a plugin: its errors stay its own."""
        try:
            return await fn(*args)
        except MpvError as e:
            log.info("mpv error in plugin %s: %s", plugin.plugin_id, e)
        except BridgeError as e:
            self.complain(e)
        except Exception as e:
            if plugin.plugin_id in self._reported:
                log.error("plugin %s failed again: %r", plugin.plugin_id, e)
            else:
                log.exception("plugin %s failed", plugin.plugin_id)
                self._reported.add(plugin.plugin_id)
                self.sys("插件「%s」出错了，不影响看视频（详情见 yiqikan.log）" % plugin.name, "error")
        return None

    async def emit(self, event, data):
        for p in list(self.plugins.values()):
            await self._guard(p, p.on_event, event, data)

    async def _intercept(self, kind, payload, origin):
        for p in list(self.plugins.values()):
            if kind in ("control.boost", "control.seek", "control.rate", "control.play", "control.pause",
                        "control.toggle_pause", "control.live_edge") and p.plugin_id == "sync":
                # A refused room operation must not fall through to the
                # standalone player and change it while still synchronized.
                try:
                    intercepted = await p.on_intercept_command(kind, payload, origin)
                except BridgeError:
                    raise
                except Exception as e:
                    log.exception("room control failed")
                    raise BridgeError("PLAYER_UNAVAILABLE", "暂时无法调整播放进度或倍速") from e
            else:
                intercepted = await self._guard(p, p.on_intercept_command, kind, payload, origin)
            if intercepted is True:
                return p.plugin_id
        return None

    # ================================================================= output
    def lua(self, name, payload):
        self.mpv.send_nowait("script-message-to", self.lua_name, name,
                             json.dumps(payload, ensure_ascii=False))

    # Entries (the browser) are outside: what goes there has no paths, and no
    # file names if the user hides them. The picture and the log show them.
    def sys(self, text, kind="sys", toast=True):
        """A message for the user: on the picture, in the log and in every
        connected entry. toast: False = not there, or another text for them."""
        log.info("[%s] %s", kind, text)
        self.lua("chat", {"kind": kind, "text": text})
        self.post(self.emit, "notice", {"kind": kind, "text": text})
        if toast:
            self.toast("error" if kind == "error" else "info", toast if isinstance(toast, str) else text)

    def sys_about(self, item, text):
        """The same for a text with an item in it ("%s")."""
        self.sys(text % item_label(item), toast=text % self.public_label(item))

    def public_label(self, item):
        return public_label(item, self.store.privacy)

    def complain(self, e):
        hint = "（输入 /trust 允许它，本次运行有效）" if e.code == "UNTRUSTED_DOMAIN" else ""
        self.sys(e.local + hint, "error", toast=e.message + hint)

    def panel(self, title, lines, dur=8):
        """A text box on the picture."""
        self.lua("panel", {"title": title, "lines": lines, "dur": dur})

    def toast(self, level, text):
        self.emit_entry("ui.toast", {"level": level, "text": without_paths(text)})

    def emit_entry(self, kind, payload):
        if self.control:
            self.control.broadcast(kind, payload)

    def _emit_view(self, kind, build):
        # Keep the private display projection out of public events. Build at
        # most one version per audience, even with both desktop windows open.
        if self._local_names and self.control:
            self.control.broadcast(kind, view=build)
        else:
            self.emit_entry(kind, build(local_names=False))

    # ================================================================ plugins
    def _market(self):
        if self.market is None:
            from .market.runtime import Runtime
            self.market = Runtime(self)
        return self.market

    def _poll_market(self):
        """The second app instance may have installed or revoked a permission.
        Keep JSON parsing off the player queue and do not import the market for
        users who never opened it and have no local installation.
        """
        try:
            f = os.stat(self._market_file)
            stamp = (f.st_mtime_ns, f.st_size, f.st_ino)
        except OSError:
            stamp = None
        # An install and an external deletion may both fit between two ticks.
        missing = stamp is None and self.market and self.market.revision > 0
        retry = self.market and self.market.retry_at is not None and now() >= self.market.retry_at
        if not missing and not retry and stamp == self._market_stamp:
            return False
        try:
            self._market().request("_startup", {})
            self._market_stamp = stamp
        except BridgeError:
            pass  # busy: leave the old stamp so the next tick retries
        except Exception as exc:
            log.warning("market refresh skipped (%s)", type(exc).__name__)
        return True

    async def enable_plugin(self, pid, remember=False):
        if pid not in plugins_.BUILTIN:
            raise BridgeError("PLUGIN_NOT_FOUND", "没有这个插件：%s" % pid)
        if pid in self.plugins:
            if remember:
                plugins_.remember(self.store.dir, pid, True)
            return
        p = None
        try:
            p = plugins_.create(pid)
            for need in p.requires:
                await self.enable_plugin(need)
            self.plugins[pid] = p
            self._reported.discard(pid)
            await p.on_enable(plugins_.PluginContext(self, pid))
        except Exception:
            log.exception("plugin %s did not start", pid)
            if pid in self.plugins:
                # on_enable may already have started a task or attached an
                # overlay. Invalidate callbacks and release those resources.
                await self.disable_plugin(pid)
            raise BridgeError("INTERNAL_ERROR", "插件「%s」启动失败（详情见 yiqikan.log）" % (p.name if p else pid))
        if remember:
            try:
                plugins_.remember(self.store.dir, pid, True)
            except BridgeError:
                await self.disable_plugin(pid)
                raise
        self._push_snapshot()

    async def disable_plugin(self, pid, remember=False):
        if pid not in plugins_.BUILTIN:
            raise BridgeError("PLUGIN_NOT_FOUND", "没有这个插件：%s" % pid)
        if remember:
            try:
                plugins_.remember(self.store.dir, pid, False)
            except BridgeError:
                self.toast("warn", "本次已停用插件，但未能保存设置。下次启动请检查开关。")
        if pid not in self.plugins:
            return
        for other in list(self.plugins.values()):
            if pid in other.requires:
                await self.disable_plugin(other.plugin_id)
        p = self.plugins[pid]
        await self._guard(p, p.on_disable)
        for layer in [x for x in self._overlays if x.startswith(pid + "/")]:
            await self.clear_overlay(layer)
        await self.release_open(pid)
        self.plugins.pop(pid, None)
        self._push_snapshot()

    def _available_plugins(self):
        desktop = "yiqikan-desktop-" in str(getattr(self.mpv, "path", ""))
        available = plugins_.available(self.cfg, desktop=desktop)
        if self.engine != "mpv":
            return {pid: spec for pid, spec in available.items() if pid == "sync"}
        return available

    def plugin_states(self):
        out = []
        for pid, (_, _, name) in self._available_plugins().items():
            p = self.plugins.get(pid)
            entry = {"plugin_id": pid, "name": name, "enabled": p is not None}
            if p is not None:
                entry["version"] = p.version
                try:
                    entry["ui"] = p.get_ui_state()
                except Exception:
                    log.exception("plugin %s ui state", pid)
            out.append(entry)
        return out

    def _owned(self):
        for p in self.plugins.values():
            try:
                if p.owns_playback():
                    return True
            except Exception:
                log.exception("plugin %s", p.plugin_id)
        return False

    # ============================================================ mpv options
    async def hold_open(self, owner, mode="yes"):
        """Keep mpv open at the end of a file and when nothing is loaded, for as
        long as somebody needs it. mode "always" also stops mpv from moving on
        to the next file of its own playlist."""
        if self._saved_open is None:
            self._saved_open = await self.mpv.get("keep-open") or "no"
        self._hold[owner] = mode
        await self.mpv.set("idle", "yes")
        await self.mpv.set("keep-open", "always" if "always" in self._hold.values() else "yes")

    async def release_open(self, owner):
        if self._hold.pop(owner, None) is None:
            return
        if self._hold:
            await self.mpv.set("keep-open", "always" if "always" in self._hold.values() else "yes")
            return
        # idle stays: switching it back to "no" could make mpv quit on the spot
        # when nothing is playing
        saved, self._saved_open = self._saved_open, None
        if isinstance(saved, bool):
            saved = "yes" if saved else "no"
        await self.mpv.set("keep-open", saved)

    async def set_overlay(self, layer, path, title):
        await self.clear_overlay(layer)
        self._overlays[layer] = await subtitles.attach(self.mpv, path, title)
        if (layer == "danmaku/danmaku" and self._overlays[layer].secondary
                and self._danmaku_visible is not None):
            await self.mpv.set("file-local-options/secondary-sub-visibility", self._danmaku_visible)
        self._push_playback()

    def overlay_visibility(self):
        track = self._overlays.get("danmaku/danmaku")
        return track.visibility if track else "sub-visibility"

    async def clear_overlay(self, layer):
        track = self._overlays.pop(layer, None)
        if track is None:
            return
        try:
            await track.remove(self.mpv)
        except MpvError as e:
            log.info("sub-remove: %s", e)
        self._push_playback()

    # ============================================================== mpv events
    def _receive_mpv(self, event):
        # Bound diagnostics to the loading entry. Never enqueue, log or emit
        # raw player stderr; it may contain credentials or signed URLs.
        if event.get("event") == "log-message":
            repair = repair_hint(event)
            if repair:
                self.post(self._on_mpv, {"event": "repair-hint", "flag": repair})
            hint = failure_hint(event)
            if hint:
                self.post(self._on_mpv, {"event": "load-hint", "hint": hint,
                                         "extractor": event.get("prefix") == "ytdl_hook"})
            return
        self.post(self._on_mpv, event)

    async def _on_mpv(self, e):
        name = e.get("event")
        if name == "start-file" or (name == "end-file" and
                                    e.get("playlist_entry_id", self.entry) == self.entry):
            await self.shield.clear(switched=True)
        if name == "repair-hint":
            self.repair.hint(e["flag"])
            return
        if name == "load-hint":
            if not self.frame_ready and (not self.live_window.hint or e["extractor"]):
                self.live_window.hint = e["hint"]
            return
        if name == "paused-scrub":
            if self.replay and e.get("playlist_entry_id") == self.entry:
                self.replay.wake(seek=True)
            return
        if self._removed_entries is not None:
            # stop can complete before the queue has drained even start-file.
            # Neither a late file-loaded nor an EOF may restore or advance it.
            if name == "start-file":
                if e.get("playlist_entry_id") in self._removed_entries:
                    return
                self._removed_entries = None
            elif name == "end-file":
                if e.get("playlist_insert_id") is not None:
                    self._removed_entries.add(e["playlist_insert_id"])
                return
            elif name in ("file-loaded", "playback-restart", "seek"):
                return
            elif name == "property-change" and e.get("name") in IDLE_MEDIA:
                return
        attempt = self.loading and self.loading.get("watch")
        if attempt and await attempt.consume(self, e):
            return
        if (name == "end-file" and e.get("reason") == "error" and e.get("playlist_entry_id") == self.entry
                and await self.repair.terminal(ended=True)):
            return
        if (name == "property-change" and e.get("name") == "eof-reached" and e.get("data") is True
                and not self.m.get("eof-reached") and await self.repair.terminal()):
            return
        if self.replay and self.replay.track:
            if name == "start-file" or (name == "end-file" and e.get("playlist_entry_id", self.entry) == self.entry):
                self.replay.clear()
            elif name == "property-change" and e.get("name") in ("pause", "eof-reached", "paused-for-cache"):
                self.replay.wake()
        if self._previews and name in ("start-file", "end-file"):
            self._previews.clear()
        if name == "property-change":
            prop, value = e.get("name"), e.get("data")
            if prop in ("sid", "secondary-sid"):
                # Local observers requested by the subtitle preset only.
                if self.market:
                    self.market.media_changed(tracks_only=True)
                return
            old = self.m.get(prop)
            self.m[prop] = value
            # keep-open sets pause=True itself when it holds the final frame.
            # An explicit pause command is handled separately, even if already paused.
            if old != value and (prop == "path" or prop in ("pause", "eof-reached") and not value):
                self.auto_next.cancel(notify=False)
            if old != value and prop in ("pause", "path", "aid", "eof-reached", "paused-for-cache"):
                self.audio_stall.reset()
            if prop == "pause":
                self.live_window.pause(value)
                if value is False:
                    self.repair.cancelled = False
            elif prop == "duration" and self.live_window.grew(value):
                await self._mark_live()
            if self._previews and old != value:
                if prop in ("path", "vid"):
                    self._previews.clear()
                elif prop == "paused-for-cache" and value:
                    self._previews.suspend()
            if prop in ("path", "vid", "duration", "eof-reached") and old != value:
                self._clear_buffer()
            if prop in ("path", "media-title"):
                await self._check_title()
                if prop == "media-title" and self._share_source and not self.loading:
                    entry, path, _ = self._share_source
                    if entry == self.entry and path == self.m.get("path") and is_url(path):
                        title = self.m.get("media-title")
                        self.history.learn_title(title)
                        self._late_title(title, path)
            if (prop == "paused-for-cache" and self.live_window.live
                    and self.live_window.buffering(value, self._live_recovery_ready())):
                await self._recover_live()
            # Enter personal playback *before* sync sees EOF and issues any
            # room end policy. Other clients and the server keep their policy.
            stopping = False
            if prop == "eof-reached" and value and self.sleep_timer.active and not self.loading:
                if self._short_open and self.sleep_timer.for_entry(self.entry):
                    self.sleep_timer.media_changed()   # the user already chose a replacement
                else:
                    stopping = await self.sleep_timer.eof()
            await self.emit("mpv.event", dict(e, old=old))
            if prop == "focused":
                if value and self.control:
                    self.control.touch()
                return
            if prop == "path" and not value:
                self.item_id = None
            elif prop == "eof-reached" and value and not old:
                await self._on_eof(stopping)
            elif prop == "vid" and value is False and self.m.get("path"):
                self.frame_ready = True            # sound only: nothing to wait for
            elif prop == "pause" and value and self.m.get("path"):
                self.pos = await sample_position(self.mpv)
                self._history(force=True)
            if prop in ("pause", "paused-for-cache", "vid") and value is False:
                self._mark_personal_played()
            self._push_playback()
            return
        if name == "client-message":
            args = e.get("args") or []
            if len(args) >= 2 and args[0] == "yiqikan-in":
                try:
                    payload = json.loads(args[1])
                except ValueError:
                    return
                if isinstance(payload, dict):
                    await self._on_lua(payload)
            return
        if name == "start-file":
            self.audio_stall.reset()
            self.auto_next.cancel(notify=False)
            subtitles.clear(self)
            self.seek_undo.clear()
            self.playback_tools.loop_entry = None  # mpv restores file-local A/B points itself
            if not self.loading:
                self._cancel_short("换成了别的视频")
            self.item_id = None
            self._share_source = None
            self._needs_title = False
            self.live_window = LiveWindow()
            self.m["media-title"] = None
            self.pos = None
            self._clear_buffer()
            self._seek_started = None
            self._quality.reset()
            self._comment_feed = None
            self.entry = e.get("playlist_entry_id")
            self.repair.start()
            if not self.sleep_timer.for_entry(self.entry):
                self.sleep_timer.media_changed()
            self.frame_ready = False
            self._played_id = None
            self._played_retry = None
            self._push_playback()
        elif name == "seek":
            self.auto_next.cancel()
            self._quality.sought()
            self._seek_started = now()
            if self.replay:
                self.replay.wake(seek=True)
            had_buffer = self._buffered_until is not None or self.audio_stall.stalled
            self.audio_stall.reset()
            self._clear_buffer()
            if had_buffer:
                self._push_playback()
        elif name == "playback-restart":
            self._seek_started = None
            self.frame_ready = True        # also after seeks; the page only waits after start-file
            if self.replay:
                self.replay.wake()
        elif name == "file-loaded":
            if not await self._on_file_loaded():
                return
            await self.subtitle_room.refresh()
            if self.market:
                self.market.media_changed()
        elif name == "end-file":
            self.audio_stall.reset()
            if e.get("playlist_entry_id", self.entry) == self.entry:
                self.auto_next.cancel()
            if (e.get("reason") == "error" and e.get("playlist_entry_id", self.entry) == self.entry
                    and self.live_window.hint and not self.frame_ready):
                e = dict(e, file_error=self.live_window.hint)
            if self.sleep_timer.for_entry(e.get("playlist_entry_id", self.entry)):
                if e.get("reason") == "eof" and not self.loading:
                    await self.sleep_timer.finish()
                else:
                    self.sleep_timer.media_changed()
            await self._on_end_file(e)
        await self.emit("mpv.event", e)
        if name in ("file-loaded", "playback-restart"):
            self.pos = await sample_position(self.mpv)
            self._mark_personal_played()
            self._push_playback()

    async def _check_title(self):
        """mpv reports path and title one after the other. Hidden file names
        must not show up for a moment as the title of the web video after them."""
        if self.store.privacy != "hash" and not is_url(self.m.get("path") or ""):
            return
        title = await self.mpv.get("media-title")
        self.m["media-title"] = title if await self.mpv.get("path") == self.m.get("path") else None

    # Every loadfile gets a number from mpv, and the same number comes with the
    # events of that file. Comparing addresses is not enough: the video that
    # arrives may be another one the user has opened in the meantime, and a
    # collection link changes its address while loading.
    def _entry_now(self, entry):
        while entry in self._redirects:
            entry = self._redirects[entry]
        return entry

    def mark_substitute(self, entry, target):
        if type(entry) is int:
            self._substitute_entries.append(entry)
            # The Python side can restart while mpv keeps the current file.
            # Remember only its mpv id, never the path, room or calibration.
            self.mpv.send_nowait("set_property", SUBSTITUTE_ENTRY, entry)
        else:
            # Older loadfile replies and lost acknowledgements carry no id.
            self._substitute_pending = media_id(key_of(item_for(target)))

    def is_substitute(self):
        if private_library.relay(self.m.get("path")):
            return True
        if self.entry is not None and self.entry in self._substitute_entries:
            return True
        path = self.m.get("path")
        return bool(self._substitute_pending and path and not is_url(path)
                    and self._substitute_pending == media_id(key_of(item_for(path))))

    def is_load(self, ld, path):
        """Is the file that has just been loaded the one `ld` asked for?"""
        if ld.get("entry") is not None and self.entry is not None:
            return self._entry_now(ld["entry"]) == self.entry
        return same_target(path, ld["target"])

    def is_end_of(self, ld, e):
        """Does this end-file event belong to `ld`?"""
        entry = e.get("playlist_entry_id")
        return entry is None or ld.get("entry") is None or self._entry_now(ld["entry"]) == entry

    async def _on_file_loaded(self):
        ld = self.loading
        if ld and self.entry is not None and ld.get("entry") is not None:
            # An already queued file-loaded for the previous entry can run
            # after loadfile has accepted the replacement, before its start.
            if self._entry_now(ld["entry"]) != self.entry and self.entry in ld.get("replaced", ()):
                return False
        path = await self.mpv.get("path")
        self.m["path"] = path
        if self._substitute_pending and self.is_substitute() and type(self.entry) is int:
            self.mark_substitute(self.entry, path)
            self._substitute_pending = None
        await self._check_title()
        self._overlays.clear()             # mpv drops external tracks with the file
        self._danmaku_visible = None
        if is_url(path or ""):
            await self._check_deno(path)
        ld, self.loading = self.loading, None
        origin = None
        if ld is not None:
            if self.is_load(ld, path):
                origin = ld["origin"]
            else:
                self._settle(ld, BridgeError("LOAD_FAILED", "被另一个视频打断了", interrupted=True))
                ld = None
        self._last_origin = origin or IN_MPV
        # Prefer the URL the user requested over a resolved stream URL. A property
        # change alone (including path changes between files) is not confirmation.
        self._poster_private = bool(ld and (ld.get("item") or {}).get("local_no_export"))
        self._share_source = (self.entry, path, ld["target"] if ld else path) if path else None
        await self.live_window.identify(self.mpv, ld["target"] if ld else path)
        if self.live_window.live:
            await self._mark_live()
        elif ld and ld.get("resume_after_probe"):
            await self._resume_after_probe(ld["resume_after_probe"], path)
        await subtitles.restore(self)
        await self.emit("media.loaded", {"path": path, "origin": origin})
        if ld is not None:
            self._remember_item(ld)
            self._settle(ld, {"status": "loaded", "item_id": self.item_id, "driver": self.engine})
        elif not self._owned() and not self.is_substitute():
            self._match_item(path)
        if self._owned():
            self.item_id = None            # a room is in charge of this one
        self.repair.loaded_file(ld)
        if self.m.get("vid") is False:
            self.frame_ready = True
        if self.repair.resuming and not (ld and ld.get("soft_open")):
            if self.journal and self.journal.current:
                self.journal.entry = self.entry
            return True
        if not self.live_window.live and not self.is_substitute():
            self.history.begin(ld["item"] if ld is not None else item_for(path) if path else None,
                               self.m.get("media-title"))
        if self.journal:
            self.journal.begin()
        return True

    def _late_title(self, title, path):
        if not self._needs_title or not self.item_id:
            return
        title = room_title(title, path)
        if not title or title in path:
            return
        try:
            if self.store.fill_title(self.item_id, title):
                self._queue_changed()
            self._needs_title = False
        except (BridgeError, OSError) as exc:
            log.warning("could not save the media title: %s", type(exc).__name__)

    def _remember_item(self, ld):
        self.item_id = None
        self._needs_title = False
        # A relay is never a durable queue target. Only commit the ID of
        # an existing in-memory row after mpv confirms the selected stream.
        if private_library.relay(ld.get("target")):
            if ld.get("selected"):
                try:
                    self.item_id = self.store.add_playing(ld["item"], ld["selected"])
                    self._queue_changed()
                except (BridgeError, OSError):
                    self.sys("片库影片已打开，未能标记为当前播放", "warn")
            return
        if ld["keep"]:
            item = ld["item"]
            if item["kind"] == "url" and not item.get("title"):
                title = room_title(self.m.get("media-title"), item["uri"])
                if title and title not in item["uri"]:
                    item = dict(item, title=title)
                else:
                    self._needs_title = True
            try:
                self.item_id = self.store.add_playing(item, ld.get("selected"))
            except (BridgeError, OSError) as e:
                log.error("queue not updated: %s", type(e).__name__)
                self.sys("待播列表没有保存：" + (e.message if isinstance(e, BridgeError) else "请检查写入权限"), "error")
            self._queue_changed()

    def _match_item(self, path, prefer_current=False):
        """The user opened a file directly in mpv: is it in the personal list?"""
        self.item_id = None
        try:
            data = self.store.load()
            current = data["current_id"]
            it = None
            if prefer_current and current:
                it = next((x for x in data["items"] if x["id"] == current and same_target(path, target_of(x))), None)
            if it is None:
                it = next((x for x in data["items"] if same_target(path, target_of(x))), None)
            if it is not None:
                self.item_id = it["id"]
                if current != self.item_id:
                    self.store.set_current(it["id"])
                self._queue_changed()
        except (BridgeError, OSError) as e:
            log.error("queue not readable: %s", e)

    async def _adopt(self):
        """Something was already playing when the bridge started."""
        if "yiqikan-desktop-" in str(getattr(self.mpv, "path", "")):
            await self.sleep_timer.recover()
        path = await self.mpv.get("path")
        if path and self.loading is None and not self._owned():
            # No start-file / playback-restart event is replayed on IPC reconnect.
            # Read the current item without reloading or broadcasting media.loaded.
            pos = await self.mpv.get("time-pos")
            index = await self.mpv.get("playlist-pos")
            entry = await self.mpv.get("playlist/%d/id" % index) if type(index) is int and index >= 0 else None
            marked = await self.mpv.get(SUBSTITUTE_ENTRY) if type(entry) is int else None
            if await self.mpv.get("path") != path:
                return
            if type(marked) is int and marked == entry:
                self._substitute_entries.append(entry)
            else:
                self._match_item(path, prefer_current=True)
            if self.entry is None and type(entry) is int and type(pos) in (int, float):
                self.entry = entry
                self.m["path"] = path
                self._share_source = (entry, path, path)
                self.pos = pos
                self.frame_ready = True
                await self.live_window.identify(self.mpv, path)
                if self.live_window.live:
                    await self._mark_live()
                elif self.history.enabled and not self.is_substitute():
                    # Only resume an existing record. A deleted record must stay deleted.
                    try:
                        item = item_for(path)
                        if self.history.get(id_of(key_of(item))):
                            self.history.begin(item, self.m.get("media-title"))
                    except (BridgeError, ValueError, OSError):
                        log.info("could not restore previous history entry")
                await self.subtitle_room.adopt()
                if self.market:
                    self.market.media_changed(adopted=True)
                self._push_playback()

    def share_source(self, entry):
        """Return only the source of the confirmed item shown when consent was given."""
        src = self._share_source
        if (type(entry) is not int or not src or entry != self.entry or src[0] != entry
                or self.loading is not None or src[1] != self.m.get("path")):
            raise BridgeError("STALE_MEDIA", "影片已更换或仍在加载，请确认后重新分享")
        return src[2]

    async def _on_end_file(self, e):
        if e.get("playlist_entry_id", self.entry) == self.entry:
            self.repair.end(e.get("reason") == "redirect")
            self._clear_buffer()
            self._seek_started = None
            self.frame_ready = False
            self._share_source = None
            self.live_window = LiveWindow()
            self._quality.reset()
            self._comment_feed = None
            subtitles.clear(self)
            self._overlays.clear()
            self._danmaku_visible = None
        if e.get("reason") == "redirect" and e.get("playlist_insert_id") is not None:
            if len(self._redirects) > 50:
                self._redirects.clear()
            if e.get("playlist_entry_id") in self._substitute_entries:
                self.mark_substitute(e["playlist_insert_id"], None)
            self._redirects[e.get("playlist_entry_id")] = e["playlist_insert_id"]
            return
        if e.get("reason") != "redirect" and self.repair.replacement is None:
            self._history(end=True, ended=e.get("reason") == "eof")
        ld = self.loading
        if ld is None or not self.is_end_of(ld, e):
            return
        if e.get("reason") == "error":
            if ld.get("repair") or self.repair.resuming:
                return await self._load_failed("LOAD_FAILED", FAIL_NOTE if self.repair.retried else SOFT_FAIL)
            if missing_extractor(ld.get("target"), failure=e.get("file_error") or ""):
                return await self._load_failed("MISSING_YTDLP", EXTRACTOR_HINT)
            await self._load_failed("LOAD_FAILED", "加载失败：%%s（%s）" % (e.get("file_error") or "未知错误"))
        elif e.get("playlist_entry_id") is not None:
            self.cancel_open()             # replaced by something the user opened

    async def _load_failed(self, code, text):
        """text: "%s" stands for the video."""
        ld, self.loading = self.loading, None
        if ld is None:
            return
        self.item_id = None
        # A diagnostic can contain a percent sign or a redirected URL of its own.
        if private_library.relay(ld.get("target")):
            text = "无法播放片库影片，请检查连接和格式"
        text = web_label("", text)
        e = BridgeError(code, text.replace("%s", self.public_label(ld["item"]), 1),
                        local=text.replace("%s", item_label(ld["item"]), 1))
        # an entry that waits for the answer shows the error itself
        self.sys(e.local, "error", toast=e.message if ld["origin"] == IN_MPV else False)
        self._settle(ld, e)

    @staticmethod
    def _settle(ld, result):
        if not ld["future"].done():
            ld["future"].set_result(result)

    def cancel_open(self, why="被另一个视频打断了"):
        """Something else is being loaded now."""
        self._cancel_short(why)
        ld, self.loading = self.loading, None
        if ld is not None:
            self._settle(ld, BridgeError("LOAD_FAILED", why, interrupted=True))

    async def _personal_removed(self, item_id):
        """After the store commits: one ID, a tidy batch, or None for the whole list."""
        def removed(uid):
            if isinstance(item_id, frozenset):
                return uid in item_id
            return uid is not None and (item_id is None or item_id == uid)

        if removed(self._short_item_id):
            self._cancel_short("已移入回收站，播放已取消")
        if self.pending_trust:
            item, _, selected = self.pending_trust
            if selected is not None and removed(item["id"]):
                self.pending_trust = None

        ld = self.loading
        if ld is not None:
            if ld["selected"] is None or not removed(ld["item"]["id"]):
                return
            self.loading = None
            self._settle(ld, BridgeError("LOAD_FAILED", "已移入回收站，播放已取消", interrupted=True))
        elif not removed(self.item_id):
            return
        self.item_id = None
        if not self._owned():
            await self.stop_removed(ld)

    async def stop_removed(self, loading=None):
        """Stop an exact, removed selection. Caller checks playback ownership."""
        await self.shield.clear()
        self.audio_stall.reset()
        self.auto_next.cancel()
        retired = {self.entry}
        if loading:
            retired.update(loading.get("replaced", ()))
            retired.add(loading.get("entry"))
        retired.discard(None)
        retired |= {self._entry_now(i) for i in retired}
        try:
            await self.mpv.command("stop", timeout=2.0)
        except MpvError:
            # Deletion is durable. Try to silence the old playback without
            # blocking the room or claiming the player has actually stopped.
            self.mpv.send_nowait("set_property", "pause", True)
            self._push_playback()
            self.toast("warn", "影片已移入回收站，播放器未确认停止，请检查播放状态。")
            return
        self.sleep_timer.media_changed()
        if self.replay:
            self.replay.clear()
        self._removed_entries = retired
        self._history(end=True)
        # Give plugins the confirmed stop once, while the entry still matches.
        await self.emit("mpv.event", {"event": "end-file", "reason": "stop",
                                      "playlist_entry_id": self.entry})
        self.item_id = self.entry = self.pos = None
        self.live_window = LiveWindow()
        if self._previews:
            self._previews.clear()
        self._seek_started = None
        self._played_id = self._played_retry = self._share_source = self._comment_feed = None
        self._needs_title = self.frame_ready = False
        self._clear_buffer()
        self._quality.reset()
        subtitles.clear(self)
        self._overlays.clear()
        self._danmaku_visible = None
        self.m.update(IDLE_MEDIA)
        if self.held_speed is not None:
            await self._control("boost", {})
        self._push_playback()

    async def _on_eof(self, stopping=False):
        if self.live_window.live:
            return  # a closed connection isn't a completed film
        self._history(ended=True)
        if self.item_id is None or self.loading is not None or self._owned():
            return
        # watched to the end: the next time it starts at the beginning
        self.store.update(self.item_id, start_pos=0.0)
        # Leave EOF visible to the desktop until the solo route picks its next film.
        if self._spire is not None and self._spire.phase in ("choosing", "watching"):
            return
        if not stopping and self.end_pref == "next" and not self._short_open:
            if self.auto_next.listening():
                self.auto_next.start(IN_MPV)
            else:
                await self._step(+1, auto=True)

    def _clear_buffer(self):
        self._buffered_until = None
        if self._buffer_probe is not None:
            self._buffer_probe.cancel()
            self._buffer_probe = None

    @property
    def seek_stalled(self):
        # mpv can publish the target time and clear paused-for-cache while
        # still waiting for the first frame. Ignore brief local seeks.
        return (self._seek_started is not None and not self.m.get("eof-reached")
                and now() - self._seek_started >= 0.4)

    def _playback_tick(self):
        # Query once for both local views. Never observe cache state: mpv can
        # publish it many times per second, including every old seek range.
        pos, duration = as_pos(self.pos), as_pos(self.m.get("duration"))
        if (self.live_window.live or not self.control or not self.control.listening("playback")
                or not self.frame_ready or self.loading is not None or self._seek_started is not None
                or self._quality.active is not None or self.m.get("eof-reached")
                or pos is None or not duration or pos >= duration):
            self._clear_buffer()
            self._push_playback()
            return
        if self._buffer_probe is None:
            self._buffer_probe = asyncio.ensure_future(self._read_buffer(pos, duration))

    async def _read_buffer(self, pos, duration):
        # Stay off the playback/room queue. Re-enter it with a scalar only.
        try:
            state = await asyncio.wait_for(self.mpv.get("demuxer-cache-state"), .08)
            end = _buffer_end(state, pos, duration)
        except (MpvError, OSError, asyncio.TimeoutError):
            end = None
        except Exception as exc:
            # An optional measurement must never suppress playback updates.
            log.debug("cache sample unavailable: %s", type(exc).__name__)
            end = None
        self.post(self._publish_buffer, asyncio.current_task(), end)

    async def _publish_buffer(self, probe, end):
        if probe is not self._buffer_probe:
            return  # a queued result from before a seek, track or file change
        self._buffer_probe = None
        self._buffered_until = end if self._quality.active is None else None
        self._push_playback()

    async def _on_tick(self):
        if not self.shield.active and self.shield.owned:
            await self.shield.clear()
        self.auto_next.refresh()
        if getattr(self, "_library", None) and self._library.streams:
            self._library.trim()
        if self.playback_tools.loop_entry is not None and self._owned():
            await self.playback_tools.clear_loop()
        attempt = self.loading and self.loading.get("watch")
        if attempt and attempt.wait_until and now() > attempt.wait_until:
            await attempt.retry(self)
        if self.loading is not None and now() > self.loading["deadline"]:
            try:
                await self.mpv.command("stop")       # must not start playing after we said it failed
            except MpvError:
                pass
            await self._load_failed("LOAD_TIMEOUT", "加载超时：%s")
        if self._lists:
            self._lists.expire()
        if self.store.stamp() != self._queue_stamp:
            self._queue_changed()                    # another process changed the list
        self.tick_sample_at = None
        if self.m.get("path"):
            self.pos = await sample_position(self.mpv)
            if self.pos is not None:
                self.tick_sample_at = now()
            self.audio_stall.tick()
            await self.repair.tick()
            if self.journal:
                self.journal.tick()
            self._playback_tick()
            if not self.m.get("pause") or self.history.retry_due():
                self._history()
            if self._played_retry and now() >= self._played_retry:
                self._played_retry = None
                self._mark_personal_played()
            if self.live_window.live:
                await self._tick_live()
        else:
            self.pos = None
            self._clear_buffer()
        await self._quality.tick()
        if not self._poll_market() and self.market:
            self.market.tick()
        await self.emit("tick.1s", {})

    async def _check_deno(self, url):
        host = host_of(url)
        if self._deno_warned or not (host.endswith("youtube.com") or host == "youtu.be"):
            return
        found = self._managed_deno
        if found is None:
            found = shutil.which("deno")
        if not found and self._managed_deno is None:
            opts = await self.mpv.get("script-opts") or {}
            ytdl = opts.get("ytdl_hook-ytdl_path", "") if isinstance(opts, dict) else ""
            if ytdl:
                d = os.path.dirname(ytdl)
                found = any(os.path.isfile(os.path.join(d, n)) for n in ("deno.exe", "deno"))
        if not found:
            self._deno_warned = True
            self.sys("部分 YouTube 视频需要 Deno，请到插件中心的组件页安装或修复。"
                     if os.environ.get("YQK_DESKTOP_YTDLP") else
                     "部分 YouTube 视频需要 Deno，请按说明安装到 yt-dlp 所在目录。", "error")

    # ================================================================ playing
    def trusted(self, uri):
        if not self.cfg.bool("only_trusted_domains"):
            return is_trusted(uri, [host_of(uri)])
        # a short link that could not be followed may lead anywhere, no matter
        # how well known the shortener is
        listed = [] if is_short_link(uri) else self.cfg.list("trusted_domains", ",;")
        return is_trusted(uri, listed, self.session_trusted)

    def defer_link(self, url, use, report=False):
        """Resolve outside the serial command queue, then re-enter it to commit.

        Blocking DNS can outlast our deadline. Count the actual worker until it
        finishes, even if the client has moved on. Only the live consumer may
        resume an open or change a room, just as for a non-short URL.
        """
        loop = asyncio.get_running_loop()
        # Share only the HEAD request. Each caller still has its own cancellation,
        # room identity, permission checks and result. Never memoize a redirect.
        pending = self._short_reads.get(url)
        if pending is None and len(self._short_reads) < LINK_WORKERS:
            worker = loop.run_in_executor(None, expand_short_url, url)
            deadline, count = loop.time() + LINK_TIMEOUT, 0
        elif pending and pending[1] > loop.time() and pending[2] < 32:
            worker, deadline, count = pending
        else:
            raise BridgeError("BUSY", "正在解析多个短链接，请稍后重试")
        self._short_reads[url] = worker, deadline, count + 1
        reply = loop.create_future()

        def finish(value):
            if not reply.done():
                reply.set_result(value)

        async def resume(full):
            if reply.done():
                return
            try:
                if full is None:
                    raise BridgeError("LOAD_TIMEOUT", "短链接解析超时，请重试或粘贴原视频链接")
                answer = await use(normalize_url(full))
            except BridgeError as exc:
                finish(exc)
                if report:
                    self.complain(exc)
                return
            except Exception as exc:
                log.warning("could not open resolved link: %s", type(exc).__name__)
                error = BridgeError("LOAD_FAILED", "无法打开短链接，请尝试原视频链接")
                finish(error)
                if report:
                    self.complain(error)
                return
            if asyncio.isfuture(answer):        # an mpv load settles on file-loaded/end-file
                answer.add_done_callback(loaded)
            else:
                finish(answer)

        def loaded(job):
            if job.cancelled() or job.exception() is not None:
                finish(BridgeError("LOAD_FAILED", "播放已取消", interrupted=True))
            else:
                finish(job.result())

        def ready(job):
            current = self._short_reads.get(url)
            if current and current[0] is job:
                del self._short_reads[url]
            if job.cancelled():
                timer.cancel()
                finish(BridgeError("LOAD_FAILED", "短链接解析已取消", interrupted=True))
                return
            target = job.result() if job.exception() is None else None
            if not reply.done() and not timer.cancelled():
                timer.cancel()
                self.post(resume, target)

        def expire():
            timer.cancel()
            if not reply.done():
                self.post(resume, None)

        timer = loop.call_at(deadline, expire)
        worker.add_done_callback(ready)
        return reply

    def _cancel_short(self, why):
        pending, self._short_open = self._short_open, None
        self._short_item_id = None
        if pending and not pending.done():
            pending.set_result(BridgeError("LOAD_FAILED", why, interrupted=True))

    async def play(self, item, origin, confirmed=None, keep=True, selected=None):
        """Load an item for this user only. `confirmed` is the site the user has
        agreed to, see confirmed_host(). Returns a future that gives the
        result ({"status": "loaded", ...} or a BridgeError) once mpv knows it.
        Never await that future inside the queue."""
        self.auto_next.cancel()
        if "_dav_key" in item:
            if origin not in ("entry:desktop", IN_MPV) or not self._library:
                raise BridgeError("FORBIDDEN", "私有片库仅可在本机播放")
            return await self._library.play_queued(item)
        if self.engine != "mpv" and item["kind"] != "file":
            raise BridgeError("PLAYER_UNSUPPORTED", "外部播放器只支持本机视频，播放网址请切回 mpv")
        self._cancel_short("换成了别的视频")
        if item["kind"] == "url" and is_short_link(item["uri"]):
            self.pending_trust = None

            async def resolved(full):
                self._short_open = self._short_item_id = None
                if selected is not None:
                    current = self.store.get(item["id"])
                    if not current or target_of(current) != selected:
                        raise BridgeError("STALE_MEDIA", "片单条目已更改，这次播放已取消")
                # A redirect target can contain a private query that canonical
                # playback no longer needs. Do not infer permission to export it.
                return await self._play_target(dict(item, uri=full, local_no_export=True),
                                               origin, confirmed, keep, selected)

            request = self.defer_link(item["uri"], resolved, report=origin == IN_MPV)
            self._short_open = request
            self._short_item_id = item["id"] if selected is not None else None

            def release(done):
                if self._short_open is done:
                    self._short_open = self._short_item_id = None

            request.add_done_callback(release)
            return request
        return await self._play_target(item, origin, confirmed, keep, selected)

    async def retry_media(self, item, source, pos, software, growing):
        """Re-open only a previously approved source. Don't cache a failed extractor result."""
        selected = source if item else None
        item = item or make_item({"input": source})
        return await self._play_target(dict(item, start_pos=pos), IN_MPV, None, selected is not None,
                                       selected, repair=True, force_software=software, growing=growing)

    async def _play_target(self, item, origin, confirmed, keep, selected, *, recover_vid=None,
                           repair=False, force_software=False, growing=False):
        self.auto_next.cancel()
        key = None
        if item["kind"] == "url":
            host = host_of(item["uri"])
            if confirmed != host and not self.trusted(item["uri"]):
                self.pending_trust = (item, keep, selected)
                raise BridgeError("UNTRUSTED_DOMAIN", "看不出短链接 %s 会跳到哪个网站，需要你确认后再播放" % host
                                  if is_short_link(item["uri"]) else
                                  "网站 %s 不在信任列表里，需要你确认后再播放" % host, host=host)
            if missing_extractor(item["uri"]):
                raise BridgeError("MISSING_YTDLP", EXTRACTOR_HINT)
            if recover_vid is None and not live_page(item["uri"]):
                # Duplicate clicks should not kill and re-spawn an extractor.
                # Include consent, bookmark, part and selected queue identity.
                key = (origin, confirmed, keep, selected, item["id"] if selected else None,
                       item["uri"], item.get("start_pos"), item.get("title"),
                       item.get("target_driver"), item.get("client_item_id"))
                ld = self.loading
                if (ld and ld.get("open_key") == key and not self._owned()
                        and not ld["future"].done() and ld["deadline"] > now() + 1):
                    self.pending_trust = None
                    return asyncio.shield(ld["future"])
        elif not os.path.isfile(item["local_path"]):
            raise BridgeError("FILE_NOT_FOUND", "找不到文件：%s" % self.public_label(item),
                              local="找不到文件：%s" % item["name"])
        self.pending_trust = None
        previous = self.loading or {}
        replaced = (*previous.get("replaced", ()), previous.get("entry"), self.entry)[-16:]
        self.cancel_open("换成了别的视频")
        await self.shield.clear()
        self.audio_stall.reset()
        self._clear_buffer()
        self._quality.reset()
        target = target_of(item)
        start = 0.0 if live_page(target) else item.get("start_pos") or 0.0
        await self.emit("media.opening", {"target": target, "origin": origin})
        await self.hold_open("queue")
        self.item_id = None
        self.loading = {"target": target, "item": item, "origin": origin, "keep": keep, "entry": None,
                        "selected": selected, "replaced": replaced, "open_key": key,
                        "future": asyncio.get_running_loop().create_future(), "deadline": now() + LOAD_TIMEOUT}
        ld = self.loading
        try:
            # the start position goes with this one file, so it cannot end up on
            # another one (needs mpv 0.38, like the input box)
            if start > .5 and probe_before_start(target) and not growing:
                # An old bookmark can make a live reader wait minutes for a
                # future timestamp. Do not hand it to the demuxer before we
                # know this entry is a finite replay.
                ld["resume_after_probe"] = start
                start = 0
            options = private_library.options(self, target)
            if start > 0.5:
                options.append("start=%.3f" % start)
            await expose_variants(self.mpv, target, options)
            ld["repair_options"] = tuple(options)
            if repair:
                ld["repair"] = True
            if force_software:
                options.append("hwdec=no")
            if recover_vid is not None:
                options.append("vid=%d" % recover_vid)
            elif not repair and WatchAttempt.eligible(self, target) and self.trusted(target):
                ld["watch"] = WatchAttempt(tuple(options))
                options.append("script-opts-append=yiqikan-watch-cache=use")
            extra = (-1, ",".join(options)) if options else ()
            res = await self.mpv.command("loadfile", target, "replace", *extra)
            if isinstance(res, dict):
                ld["entry"] = res.get("playlist_entry_id")
                if (repair or recover_vid is not None) and self.sleep_timer.for_entry(self.entry):
                    self.sleep_timer.media_changed(ld["entry"])
            await self.mpv.set("pause", False)
        except MpvError as e:
            if repair:
                self.repair.warned = True
                await self._load_failed("LOAD_FAILED", FAIL_NOTE if self.repair.retried else SOFT_FAIL)
            else:
                log.error("loadfile: %s", "private library unavailable" if private_library.relay(target) else e)
                await self._load_failed("LOAD_FAILED", "加载失败：%%s（%s）" % e.reason)
        return ld["future"]

    async def play_text(self, text, origin, **kw):
        return await self.play(make_item({"input": text}), origin, **kw)

    async def play_id(self, item_id, origin, payload=None):
        item = self.store.get(item_id)
        if item is None:
            raise BridgeError("BAD_REQUEST", "待播列表里没有这一项")
        return await self.play(item, origin, confirmed=confirmed_host(payload or {}, item.get("uri") or ""),
                               selected=target_of(item))

    async def _step(self, step, auto=False, origin=IN_MPV):
        data = self.store.load()
        items = data["items"]
        current = self.item_id or data["current_id"]
        if not auto:
            # A second Next during a slow load means skip that episode. Do
            # not commit it as watched or make its late answer authoritative.
            if self._short_item_id:
                current = self._short_item_id
            elif self.loading and self.loading.get("selected") is not None:
                current = self.loading["item"]["id"]
        i = next((n for n, it in enumerate(items) if it["id"] == current), None)
        if i is not None:
            j = i + step
        elif self.item_index is not None:
            # the current one was removed: the next one has moved into its place
            j = self.item_index if step > 0 else self.item_index - 1
        else:
            j = 0
        if not 0 <= j < len(items):
            if not auto:
                raise BridgeError("BAD_REQUEST", "待播列表是空的" if not items
                                  else "已经是最后一个了" if step > 0 else "已经是第一个了")
            return None
        return await self.play(items[j], origin, selected=target_of(items[j]))

    # ================================================================== state
    def _comment_source(self):
        if self.frame_ready and not self.loading and type(self.entry) is int:
            return comments.source(self.m.get("path"))

    def _comments(self, entry, origin, after=0, refresh=False):
        src = self._comment_source()
        if origin != "entry:desktop" or not src or type(entry) is not int or entry != self.entry:
            raise BridgeError("BAD_REQUEST", "影片已切换，请重新查看评论")
        if self._comment_task and not self._comment_task.done():
            raise BridgeError("BUSY", "上一次请求还在进行，请稍后重试")
        if type(after) is not int or after < 0 or type(refresh) is not bool or (refresh and after):
            raise BridgeError("BAD_REQUEST", "评论页码无效")
        feed = self._comment_feed
        if (not feed or feed.entry != entry or feed.src != src or refresh
                or (not after and time.monotonic() >= feed.expires)):
            feed = comments.Feed(entry, src)

        async def read():
            try:
                result = await asyncio.get_running_loop().run_in_executor(None, feed.read, after)
            except BridgeError as exc:
                return exc
            except asyncio.CancelledError:
                return BridgeError("CANCELLED", "评论请求已取消")
            except Exception:
                return BridgeError("UNAVAILABLE", "暂时无法读取评论")
            finally:
                self._comment_task = None
            if self.entry != entry or src != self._comment_source():
                return BridgeError("BAD_REQUEST", "影片已切换，请重新查看评论")
            if not result.get("unavailable"):
                self._comment_feed = feed
            return result

        # Return a future, as for open(). Keep the serialized player queue free.
        self._comment_task = asyncio.ensure_future(read())
        return self._comment_task

    def playback_state(self, *, local_names=False):
        def num(v):
            return round(v, 3) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        path = self.m.get("path")
        buffered = (bool(path) and not self.live_window.live and self.frame_ready
                    and self.loading is None and self._quality.active is None)
        title = self.m.get("media-title")
        src = self._comment_source()
        if not path:
            title = ""
        elif private_library.relay(path):
            title = "私有片库"
        elif self.is_substitute():
            title = "本机替代片源"
        elif is_url(path):
            title = web_label(path, title)
        elif self.store.privacy == "hash":
            title = self.public_label({"kind": "file", "name": os.path.basename(path)})
        elif not isinstance(title, str) or not title:
            title = os.path.basename(path)
        brightness = num(self.m.get("brightness"))
        if self.market and self.market.presets:
            brightness = self.market.presets.baseline("brightness", brightness)
        state = {"title": title[:200], "paused": bool(self.m.get("pause")) if path else True,
                "comments": {"platform": src[0], "entry": self.entry} if src else None,
                "live": bool(path and self.live_window.live),
                "pos": num(self.pos), "dur": None if self.live_window.live else num(self.m.get("duration")),
                "rate": num(self.m.get("speed")) or 1.0,
                "buffered_until": num(self._buffered_until) if buffered else None,
                "volume": num(self.m.get("volume")), "muted": bool(self.m.get("mute")),
                "brightness": brightness, "height": num(self.m.get("height")),
                "vid": num(self.m.get("vid")), "sub_visible": self.m.get(self.overlay_visibility()) is not False,
                "entry": self.entry if path else None, "danmaku_track": "danmaku/danmaku" in self._overlays,
                "buffering": bool(self.m.get("paused-for-cache")) or self.seek_stalled,
                "loading": self.loading is not None,
                "ended": bool(path and self.m.get("eof-reached") and not self.loading),
                "ready": bool(path) and self.frame_ready, "has_video": self.m.get("vid") is not False,
                "item_id": self.item_id, "origin": self._last_origin, "ts": int(time.time())}
        # title is also printed on the shareable cinema ticket. Do not
        # overwrite it with the private label, even for a desktop subscriber.
        if self.audio_stall.stalled:
            state["audio_stalled"] = True
        if self.shield.active and self.shield.entry == self.entry and path:
            state["shield"] = True
        # 画框只有比例，关掉本机文件名显示后仍需按同一画框指点。
        if path and (rect := video_rect(self.m.get("osd-dimensions"))):
            state["video_rect"] = rect
        pending = self.auto_next.state(local_names)
        if pending:
            state["ending_next"] = pending
        if local_names and path and not self.is_substitute() and not is_url(path):
            label = queue_store.local_filename(path)
            if label:
                state.update(local_title=label, kind="file")
        return state

    def public_queue(self):
        return [queue_store.public_item(it, self.store.privacy) for it in self.store.load()["items"]]

    def snapshot(self, *, local_names=False):
        return {"mode": "live", "mpv_running": True, "instance_id": self.instance_id,
                "bridge_version": APP_VERSION, "playback": self.playback_state(local_names=local_names),
                "queue": self.store.page(local_names=local_names),
                "current_id": self.item_id, "driver": self.engine,
                "player": {"engine": self.engine, "capabilities": dict(self.capabilities)},
                "plugins": self.plugin_states(),
                "sleep": self.sleep_timer.state(),
                "appearance": self.market.appearance() if self.market else {
                    "seekbar": None, "wavebar": None, "theme": None},
                "history": self.history.page(local_names=local_names)}

    def _history(self, force=False, ended=False, end=False):
        """Keep the watch history up to date; tell the page only when its list changes."""
        if (end or ended) and getattr(self, "journal", None):
            self.journal.finish(ended=ended, end=end)
        h = self.history
        session = h.session
        if session is None:
            return
        h.track(self.pos, self.m.get("duration"))
        if end:
            changed = h.end(ended)
        elif force or ended or h.due():
            changed = h.note(ended)
        else:
            return
        if changed:
            self._emit_view("history.updated", h.page)
        failures = session.get("failures", 0)
        if not failures:
            session.pop("warned", None)
        elif (not session["dropped"] and not session.get("warned")
              and (end or ended or failures > 1 or not session.get("busy"))):
            session["warned"] = True
            self.toast("warn", "这次观看进度暂未保存，请检查文件占用、磁盘空间和写入权限。")

    def _push_playback(self):
        if self.control and self.control.listening("playback"):
            self._emit_view("playback.updated", self.playback_state)

    def _push_snapshot(self):
        if self.control and self.control.listening("plugins"):
            self._emit_view("state.snapshot", self.snapshot)

    def _mark_personal_played(self):
        # A paused first frame, a buffered load and room-owned playback do not count.
        if (not self.item_id or self.item_id == self._played_id or not self.frame_ready
                or not self.m.get("path") or self.loading or self.m.get("pause") is not False
                or self.m.get("paused-for-cache") or self.m.get("eof-reached")
                or not self.history.enabled or self._owned()):
            return
        try:
            changed = self.store.mark_played(self.item_id)
            self._played_id = self.item_id
            self._played_retry = None
            if changed:
                self._queue_changed()
        except (BridgeError, OSError) as exc:
            if getattr(exc, "code", None) == "STORAGE_BUSY":
                self._played_retry = now() + 2
            log.warning("could not mark the personal queue entry played: %s", type(exc).__name__)

    def _queue_changed(self, title_update=None):
        self._queue_stamp = self.store.stamp()
        data = self.store.load()
        self.auto_next.refresh(data)
        for i, it in enumerate(data["items"]):
            if it["id"] == self.item_id:
                self.item_index = i
        self._emit_view("queue.updated", lambda local_names: dict(
            self.store.page(data=data, local_names=local_names), current_id=self.item_id,
            **({"title_update": title_update} if title_update else {})))

    # ======================================================= requests (entries)
    def poster_service(self):
        if self._posters is None:
            from .posters import Posters
            executable = os.path.abspath(os.path.join(self.script_dir, "..", "..", "..", "mpv.exe"))
            self._posters = Posters((os.environ.get("YQK_DESKTOP_MPV") or executable)
                                    if self.engine == "mpv" else None)
        return self._posters

    async def command(self, kind, payload, origin):
        """One request of BRIDGE_PROTOCOL.md. Returns the answer, or a future
        for it. Raises BridgeError."""
        local_names = origin == "entry:desktop" and getattr(self, "_local_names", False)
        if kind.startswith("diary."):
            if origin != "entry:desktop" or not self.journal:
                raise BridgeError("FORBIDDEN", "票夹仅限本机桌面播放器")
            if kind == "diary.revisit":
                return await self.journal.revisit(payload)
            if kind == "diary.reunion":
                return asyncio.create_task(self.journal.reunion.request(payload))
            return self.journal.request(kind, payload)
        if kind in ("control.next_episode", "control.auto_next") or kind.startswith("library."):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "仅限本机桌面播放器")
            if kind == "control.auto_next":
                return await self.auto_next.command(payload)
            if kind == "control.next_episode":
                from .next_episode import request
                result = request(self, payload)
                if "token" in payload:
                    self.auto_next.cancel()
                return result
            if self.engine != "mpv":
                raise BridgeError("PLAYER_UNSUPPORTED", "私有片库需要使用 mpv")
            if self._library is None:
                self._library = private_library.Session(self)
            result = await self._library.command(kind, payload)
            if kind == "library.play":
                self.auto_next.cancel()
            return result
        if kind == "components.reload":
            if origin != "entry:desktop" or set(payload) != {"id"}:
                raise BridgeError("FORBIDDEN", "仅限桌面宿主刷新组件。")
            return {"active": await components.refresh(self, payload["id"])}
        if kind in ("control.audio_file", "control.secondary_subtitle", "control.screenshot"):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            if self.engine != "mpv":
                raise BridgeError("PLAYER_UNSUPPORTED", "请在当前播放器中操作或切回 mpv")
            if kind == "control.screenshot":
                from .local_inputs import capture
                return await capture(self, payload)
            return await subtitles.control(self, kind, payload, local_names=local_names)
        if kind == "hello":
            return {"mode": "live", "mpv_running": True, "instance_id": self.instance_id,
                    "bridge_version": APP_VERSION, "snapshot": self.snapshot(local_names=local_names)}
        if kind.startswith("browser.series.") and origin == "entry:browser-ext":
            from .browser_series import browser_series
            return browser_series(self, kind, payload)
        if kind in TOOL_COMMANDS:
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            result = await self.playback_tools.command(kind, payload)
            if kind == "control.frame_step":
                self.auto_next.cancel()
            if kind == "control.audio_devices" and "name" in payload:
                self.audio_stall.reset()
                self._push_playback()
            return result
        if getattr(self, "engine", "mpv") != "mpv" and (
                (kind.startswith("control.sub") and (kind not in ("control.subtitles", "control.subtitle")
                                                     or not self.capabilities.get("subtitles"))) or
                (kind.startswith("control.audio_") and not self.capabilities.get("audio_tracks")) or kind in (
                "control.track_preferences", "playback.preview", "control.brightness", "control.quality", "control.live_edge")):
            raise BridgeError("PLAYER_UNSUPPORTED", "当前播放器不提供这项功能，请在播放器中操作或切回 mpv")
        if kind == "control.track_preferences":
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            from .track_preferences import command
            return await command(self, payload)
        if kind in ("control.skip_intro", "control.undo_seek", "control.seek_state"):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            return await self.seek_undo.command(kind, payload)
        if kind.startswith(("bookmark.", "sleep.", "replay.")) or kind in (
                "control.audio_tracks", "control.audio_track", "spire.session"):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            if kind == "spire.session":
                from .spire_client import solo
                result = solo(self, payload)
                self.auto_next.refresh()
                return result
            if kind.startswith("replay."):
                if self.replay is None:
                    from .replay_session import ReplaySession
                    self.replay = ReplaySession(self)
                return await self.replay.command(kind[7:], payload)
            if kind.startswith("bookmark."):
                return await self._bookmark(kind[9:], payload)
            if kind.startswith("sleep."):
                result = await self.sleep_timer.command(kind[6:], payload)
                self.auto_next.refresh()
                return result
            return await subtitles.control(self, kind, payload, local_names=local_names)
        if kind == "plugin.list":
            return {"plugins": self.plugin_states()}
        if kind.startswith("market."):
            if origin != "entry:desktop" or kind.startswith("market._"):
                raise BridgeError("BAD_REQUEST", "请在桌面端插件市场中操作")
            return self._market().request(kind[7:], payload)
        if kind == "queue.poster":
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "请在桌面播放器中读取片单封面")
            return self.poster_service().request(self, payload)
        if kind == "playback.preview":
            if self.live_window.live:
                raise BridgeError("LIVE_STREAM", "直播没有固定时间轴，无法预览历史画面")
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("BAD_REQUEST", "请在桌面播放器中预览画面")
            if self._previews is None:
                from .preview import Previews
                executable = os.path.abspath(os.path.join(self.script_dir, "..", "..", "..", "mpv.exe"))
                self._previews = Previews(os.environ.get("YQK_DESKTOP_MPV") or executable)
            return self._previews.request(self, payload)
        if kind == "comments.list":
            return self._comments(payload.get("entry"), origin, payload.get("after", 0), payload.get("refresh", False))
        if kind in ("control.subtitles", "control.subtitle", "control.subtitle_file"):
            if origin != "entry:desktop":
                raise BridgeError("BAD_REQUEST", "请在桌面播放器中设置字幕")
            if (("encoding" in payload or getattr(self, "engine", "mpv") != "mpv")
                    and "yiqikan-desktop-" not in str(self.mpv.path)):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            return await subtitles.control(self, kind, payload, local_names=local_names)
        if kind == "plugin.toggle":
            pid = payload.get("plugin_id")
            if not isinstance(pid, str) or type(payload.get("enabled")) is not bool:
                raise BridgeError("BAD_REQUEST", "需要插件标识和开关状态")
            if pid not in self._available_plugins():
                raise BridgeError("PLUGIN_NOT_FOUND", "没有这个插件：%s" % pid)
            await (self.enable_plugin if payload.get("enabled") else self.disable_plugin)(pid, remember=True)
            return {"plugins": self.plugin_states()}
        if kind == "plugin.call":
            pid = str(payload.get("plugin_id") or "")
            action = str(payload.get("action") or "")
            method = action[5:] if action.startswith("room.") else action
            call_args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
            invitation = call_args.get("invitation") or call_args.get("invite")
            relay = (method in ("host", "create") and call_args.get("mode") == "relay"
                     or method == "join" and isinstance(invitation, str) and invitation.strip().startswith("YQK4-relay")
                     or method == "invitation" and getattr(self.plugins.get("sync"), "_relay", None) is not None)
            if pid == "sync" and (method in ("substitute", "source_offset", "diagnostics", "nitro",
                                            "ballot", "spire", "coop", "spotlight", "afterglow", "chain",
                                            "discover", "lan_code", "lan_join", "pulse",
                                            "laser", "dub", "spoiler", "auto_wait", "bingo", "intermission", "countdown",
                                            "episode_candidate", "match_episode") or relay or
                                  method in ("host", "create") and isinstance(payload.get("args"), dict)
                                  and "discoverable" in payload["args"]):
                if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                    raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            p = self.plugins.get(pid)
            if p is None:
                raise BridgeError("PLUGIN_NOT_FOUND", "没有这个插件，或者没有启用")
            args = payload.get("args")
            args = args if isinstance(args, dict) else {}
            if pid == "sync" and method in ("join", "lan_join", "host", "create", "connect"):
                self.auto_next.cancel()
            result = await p.on_call(action, args) or {}
            if (pid == "sync" and method in ("add", "share", "share_item")
                    and origin in ("entry:desktop", "entry:browser-ext") and getattr(self, "_titles", None)):
                self._titles.room_request(p, method, args)
            return result
        if kind == "desktop.preferences" and origin == "entry:desktop":
            if not payload or set(payload) - {"end", "follow"}:
                if "yiqikan-desktop-" not in str(self.mpv.path):
                    raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
                result = self.playback_tools.desktop_preferences(payload)
                if payload:
                    self.emit_entry("preferences.updated", result)
                return result
            end, follow = payload.get("end", "stay"), payload.get("follow", "ready")
            if end not in ("stay", "next", "compact") or follow not in ("manual", "always", "ready"):
                raise BridgeError("BAD_REQUEST", "不支持的片尾或跟随设置")
            self.end_pref, self.follow_pref = end, follow
            if end != "next":
                self.auto_next.cancel()
            if "sync" in self.plugins:
                self.plugins["sync"].follow_pref = follow
            return {"end": end, "follow": follow}
        if kind in ("queue.labels", "queue.import_folder", "queue.import_playlist",
                    "link.extract", "link.preview", "link.add") or kind.startswith(("series.", "queue.public.")):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "此操作仅限本机桌面播放器")
            if self._lists is None:
                from .collections_api import Collections
                self._lists = Collections(self)
            return self._lists.command(kind, payload)
        if kind == "queue.library":
            if origin != "entry:desktop":
                raise BridgeError("FORBIDDEN", "只能在本机桌面端检索片单")
            if len(self._library_reads) >= 4:
                raise BridgeError("BUSY", "正在读取片单，请稍后重试")

            epoch = self.store.session_epoch

            async def search():
                try:
                    page = await asyncio.get_running_loop().run_in_executor(
                        None, partial(self.store.search, payload, local_names=local_names))
                    if self.store.session_epoch != epoch:
                        return BridgeError("STALE_QUEUE", "片库已断开，请重新搜索")
                    return page
                except BridgeError as err:
                    return err
                except Exception:
                    return BridgeError("INTERNAL_ERROR", "读取片单失败，请重试")

            task = asyncio.ensure_future(search())
            self._library_reads.add(task)
            task.add_done_callback(self._library_reads.discard)
            return task
        if kind in ("queue.play_next", "queue.tidy"):
            if origin != "entry:desktop" or "yiqikan-desktop-" not in str(self.mpv.path):
                raise BridgeError("FORBIDDEN", "只能从本机桌面播放器整理片单")
            if kind == "queue.play_next":
                res = self.store.play_next(payload, self.item_id)
            else:
                res, removed = self.store.tidy(payload, self.item_id)
                if removed:
                    await self._personal_removed(removed)
            if "rev" in res:
                self._queue_changed()
            return res
        if kind in queue_store.TRASH_REQUESTS:
            if origin != "entry:desktop":
                raise BridgeError("FORBIDDEN", "只能从本机播放器管理回收站")
            res = self.store.trash(kind, payload, local_names=local_names)
            if kind == "queue.trash.restore":
                self._queue_changed()
            return res
        if kind == "queue.list":
            return self.store.page(payload.get("offset"), payload.get("limit"), local_names=local_names,
                                   roll=payload.get("roll"))
        if kind in ("queue.add", "queue.remove", "queue.move", "queue.clear"):
            res = queue_store.handle(self.store, kind, payload)
            if kind in ("queue.remove", "queue.clear"):
                await self._personal_removed(payload["id"] if kind == "queue.remove" else None)
            self._queue_changed()
            if (kind == "queue.add" and origin in ("entry:desktop", "entry:browser-ext")
                    and getattr(self, "_titles", None)):
                self._titles.personal(res["ids"], payload["items"])
            if kind == "queue.remove":
                res["trash_id"] = payload.get("id")
            if kind == "queue.add" and payload.get("select"):
                pending = await self.play_id(res["ids"][0], origin)
                if self._short_open is pending:
                    # A short link can still require consent. Forward that
                    # error, preserving the legacy queue.add response on success.
                    async def selected():
                        result = await pending
                        return result if isinstance(result, BridgeError) else res
                    return asyncio.ensure_future(selected())
            return res
        if kind == "history.list":
            return self.history.page(payload.get("limit", HISTORY_PAGE), local_names=local_names)
        if kind in ("history.remove", "history.clear"):
            res = self.history.remove(payload.get("id")) if kind == "history.remove" else self.history.clear()
            personal = self.history.page(local_names=True) if self._local_names and res["items"] else res
            self._emit_view("history.updated", lambda local_names: personal if local_names else res)
            return personal if local_names else res

        # everything below changes what is playing: plugins may take it over
        if kind == "control.live_edge":
            if origin != "entry:desktop":
                raise BridgeError("FORBIDDEN", "请在本机播放器中回到直播")
            if set(payload) - {"entry", "room_session", "room_item_id"}:
                raise BridgeError("BAD_REQUEST", "回到最新只接受当前播放标识")
            self.share_source(payload.get("entry"))
            if not self.live_window.live:
                raise BridgeError("NOT_LIVE", "当前播放的不是直播")
        boost = kind == "control.boost" and payload.get("rate") is not None
        if ("entry" in payload and (boost or kind in ("control.seek", "control.play", "control.pause",
                                                      "control.toggle_pause", "control.rate", "control.live_edge"))):
            if (type(payload["entry"]) is not int or self.entry != payload["entry"]
                    or self.loading is not None or not self.m.get("path")):
                raise BridgeError("STALE_MEDIA", "影片已更换或正在加载，请稍后重试")
            if payload.get("room_session") is not None and "sync" not in self.plugins:
                raise BridgeError("STALE_ROOM", "已离开房间，这次操作已取消")
        if self.live_window.live and (boost or kind in ("control.seek", "control.rate")):
            raise BridgeError("LIVE_STREAM", "直播不支持跳转和倍速，请使用回到最新")
        if kind in ("control.play", "control.toggle_pause", "control.pause", "control.seek"):
            self.auto_next.cancel()
            self.repair.cancelled = kind in ("control.pause", "control.toggle_pause") and not self.m.get("pause")
        by = await self._intercept(kind, payload, origin)
        if by:
            if kind == "control.seek" and origin == "entry:desktop" and by == "sync":
                self.seek_undo.record_room(self.plugins["sync"])
            if kind == "control.boost":
                return {"boost": payload.get("rate") is not None}
            return {"handled_by": by}
        if (kind == "control.live_edge" or self.live_window.live and self.live_window.stale()
                and self.m.get("pause") and kind in ("control.play", "control.toggle_pause")):
            return await self._go_live(origin)
        if kind == "open":
            if payload.get("driver") == "browser":
                raise BridgeError("PLAYER_UNAVAILABLE", "还不支持在浏览器里放")
            item = make_item(payload)
            return await self.play(item, origin, confirmed=confirmed_host(payload, item.get("uri") or ""),
                                   keep=payload.get("add_to_queue") is not False)
        if kind == "queue.select":
            return await self.play_id(payload.get("id"), origin, payload)
        if kind == "history.resume":
            # like open, from where the user stopped; in a room this is "watching alone"
            if not self.history.enabled:
                raise BridgeError("BAD_REQUEST", "观看历史已关闭")
            item = self.history.to_item(self.history.get(payload.get("id")))
            return await self.play(item, origin, confirmed=confirmed_host(payload, item.get("uri") or ""), keep=False)
        if kind in ("queue.next", "queue.prev"):
            return await self._step(+1 if kind == "queue.next" else -1, origin=origin)
        if kind.startswith("control."):
            result = await self._control(kind[8:], payload)
            if kind == "control.seek" and origin == "entry:desktop":
                self.seek_undo.record_local(self.pos)
            return result
        raise BridgeError("BAD_REQUEST", "不认识的请求：%s" % kind)

    async def _mark_live(self):
        if self.replay:
            self.replay.clear()
        self.sleep_timer.media_changed()
        self.live_window.live = True
        self.live_window.pause(self.m.get("pause"))
        self._clear_buffer()
        if self._previews:
            self._previews.clear()
        self.history.begin(None)
        # Do not carry a film's speed (or a held boost) into a broadcast.
        # The file-local option lets mpv restore it on the next movie.
        if self.held_speed is not None:
            await self._control("boost", {})
        if abs((self.m.get("speed") or 1) - 1) > .001:
            await self.mpv.set("file-local-options/speed", 1.0)

    def _live_recovery_ready(self):
        return (self.frame_ready and self.m.get("pause") is False and not self.m.get("eof-reached")
                and self._share_source is not None and not self._short_open and not self.pending_trust
                and not self.loading and self._quality.active is None and self._quality.queued is None)

    async def _tick_live(self):
        window = self.live_window
        rate = 1.0
        if self._live_recovery_ready():
            if self.m.get("paused-for-cache") is True:
                if now() >= self._live_recovery_after and await window.stalled(self.mpv):
                    await self._recover_live()
                    return
            elif not self.seek_stalled:
                rate = await window.edge_rate(self.mpv, self.pos)
                if rate is None:
                    if now() >= self._live_recovery_after:
                        await self._recover_live()
                        return
                    rate = 1.0
        if rate == window.trim_rate:
            return
        # Check mpv's actual playlist entry after the asynchronous sample.
        # A late correction must never change the next movie's playback rate.
        async def apply():
            if (not self.loading and await self._native_entry_matches(self.entry, self.m.get("path"))
                    and await self.mpv.set("file-local-options/speed", rate)):
                window.trim_rate = rate

        try:
            await asyncio.wait_for(apply(), .35)
        except asyncio.TimeoutError:
            pass

    def claim_live_recovery(self):
        # Bound retries across loadfile (which replaces LiveWindow).
        if now() < self._live_recovery_after or not self._live_recovery_ready():
            return False
        self._live_recovery_after = now() + RECOVERY_INTERVAL
        return True

    async def _recover_live(self):
        if self._owned():
            # Only the room can decide if this is still the active channel.
            await self.emit("media.live_delayed", {})
        elif self.claim_live_recovery():
            await self._go_live(IN_MPV)

    async def _native_entry_matches(self, entry, path):
        if type(entry) is not int or not path:
            return False
        index = await self.mpv.get("playlist-pos")
        return (type(index) is int and index >= 0
                and await self.mpv.get("playlist/%d/id" % index) == entry
                and await self.mpv.get("path") == path)

    def bookmark_media(self, entry):
        # Both ticket formats are bound to the same confirmed playing source.
        source = self.share_source(entry)
        if not source or not (os.path.isabs(source) or is_url(source)):
            raise BridgeError("PLAYER_UNAVAILABLE", "无法识别这部影片")
        return source, media_id(key_of(item_for(source)))

    async def _bookmark(self, action, args):
        """Only the current VOD can be addressed. Never accept a path or room ID."""
        fields = {"list": (), "add": ("pos", "note", "highlight", "end_pos"), "remove": ("id",),
                  "jump": ("id", "loop"), "export": ("include_notes",)}
        if action not in fields or set(args) - {"entry", *fields[action]}:
            raise BridgeError("BAD_REQUEST", "无效的书签操作或参数")
        if action == "export" and type(args.get("include_notes", False)) is not bool:
            raise BridgeError("BAD_REQUEST", "请明确是否附带书签备注")
        if action == "jump" and type(args.get("loop", False)) is not bool:
            raise BridgeError("BAD_REQUEST", "请明确是否循环片段")
        if action in ("jump", "remove") and not isinstance(args.get("id"), str):
            raise BridgeError("BAD_REQUEST", "请选择当前影片的书签")
        entry = args.get("entry")
        if (type(entry) is not int or entry != self.entry or not self.frame_ready
                or self.loading or self._short_open):
            raise BridgeError("STALE_MEDIA", "影片已切换或尚未就绪，请刷新书签")
        if self.live_window.live:
            raise BridgeError("LIVE_STREAM", "直播没有固定时间轴，无法使用书签")
        duration = as_pos(self.m.get("duration"))
        if not duration:
            raise BridgeError("PLAYER_UNAVAILABLE", "影片时长未知，暂时无法使用书签")
        source, key = self.bookmark_media(entry)
        path = self.m.get("path")
        if action == "add":
            end = None
            if "end_pos" in args:
                end = as_pos(args["end_pos"])
                if "pos" not in args or end is None or end > duration or round(end * 1000) / 1000 > duration:
                    raise BridgeError("BAD_REQUEST", "请检查片段起止点和影片长度")
            if "pos" in args:
                point = as_pos(args["pos"])
            else:
                point = as_pos(await sample_position(self.mpv))
                if point is None:
                    raise BridgeError("PLAYER_UNAVAILABLE", "当前播放位置未知，请稍后重试")
            if point is None or point >= duration or round(point * 1000) / 1000 >= duration:
                raise BridgeError("BAD_REQUEST", "书签位置超出当前影片范围")

        # mpv may already be playing the next file while start-file is still queued.
        try:
            valid = await asyncio.wait_for(self._native_entry_matches(entry, path), .5)
        except (asyncio.TimeoutError, MpvError):
            valid = False
        if not valid:
            raise BridgeError("STALE_MEDIA", "播放器未确认当前影片，请稍后重试")

        loop = asyncio.get_running_loop()
        store = self._bookmarks
        if action == "export":
            title = self.m.get("media-title")
            if is_url(source):
                # Demuxers can copy a fragment of a signed link into the title.
                # Only plain addresses and numeric part selectors are eligible.
                if (not isinstance(title, str) or title in source or title in path
                        or any(re.search(r"[@#]|\?(?!p=[0-9]{1,6}$)", url)
                               for url in (source, path))):
                    title = ""
            elif self.store.privacy == "hash" or self.is_substitute():
                title = ""
            else:
                title = os.path.splitext(os.path.basename(source))[0]
            export = partial(store.ticket, key, title, include_notes=args.get("include_notes", False))
            text = await loop.run_in_executor(None, export)
            return {"entry": entry, "filename": "Yiqikan.md", "markdown": text}
        if action == "jump":
            mark = await loop.run_in_executor(None, store.get, key, args["id"])
            if mark["pos"] >= duration:
                raise BridgeError("BAD_REQUEST", "该书签已超出当前影片长度")
            if args.get("loop"):
                end = mark.get("end_pos")
                if end is None or end > duration:
                    raise BridgeError("BAD_REQUEST", "片段无效或超出当前影片长度")
                # A follower can only make a private seek, even as room owner.
                # Reuse the normal local AB checks, not a caller-provided range.
                if not self._owned() and self.capabilities.get("ab_loop"):
                    await self.playback_tools.command("control.ab_loop", dict(entry=entry, a=mark["pos"], b=end))
                    self.auto_next.cancel()
                    return dict(entry=entry, pos=mark["pos"], end_pos=end, loop=True)
            try:
                await self._jump_local(entry, path, mark["pos"])
                self.seek_undo.record_local(self.pos)
            except (MpvError, asyncio.TimeoutError):
                raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认跳转，请稍后重试") from None
            return {"entry": entry, "pos": mark["pos"], **({"loop": False} if args.get("loop") else {})}
        if action == "list":
            return dict(entry=entry, **await loop.run_in_executor(None, store.page, key))
        if action == "add":
            item = await loop.run_in_executor(None, store.add, key, point, args.get("note", ""),
                                              args.get("highlight", False), end)
            result = {"item": item}
        else:
            result = await loop.run_in_executor(None, store.remove, key, args["id"])
        if getattr(self, "journal", None):
            self.journal.bookmarks_changed(key)
        self.emit_entry("bookmark.updated", {"entry": entry})
        return dict(entry=entry, **result)

    async def _jump_local(self, entry, path, seconds):
        # The bridge is serialized. Commit private playback only after mpv
        # accepts the seek, before pending position events can be reported.
        # Never forward a private return point, bookmark or note to the room.
        sync = self.plugins.get("sync")
        if self._owned() and (not sync or not sync.can_jump_privately()):
            raise BridgeError("STALE_ROOM", "房间正在同步，请稍后再跳转")
        if await asyncio.wait_for(self.mpv.get("seekable"), .5) is not True:
            raise BridgeError("NOT_SEEKABLE", "当前片源不支持跳转")
        if not await asyncio.wait_for(self._native_entry_matches(entry, path), .5):
            raise BridgeError("STALE_MEDIA", "影片已切换，未执行跳转")
        self.auto_next.cancel()
        try:
            await self.mpv.command("seek", seconds, "absolute+exact", timeout=1.5)
        except MpvError as error:
            # A lost acknowledgement leaves the result unknown. Do not report
            # a potentially private position even in this case.
            if error.reason == "timeout" and sync and sync.owns_playback():
                await sync.stay_private()
            raise
        if sync and sync.owns_playback():
            await sync.stay_private()

    async def _resume_after_probe(self, start, path):
        entry = self.entry

        async def ready():
            duration = as_pos(await self.mpv.get("duration"))
            return (duration and start < duration and await self._native_entry_matches(entry, path))

        try:
            if (await asyncio.wait_for(ready(), .35) and self.entry == entry
                    and not self.loading and not self.live_window.live):
                await self.mpv.command("seek", round(start, 3), "absolute+exact", timeout=.5)
        except (MpvError, asyncio.TimeoutError):
            # Loading succeeded. A refused resume must not fail the open.
            log.debug("resume unavailable for the newly opened stream")

    async def live_source(self):
        # A native switch can precede its queued start-file notification.
        # Never let a delayed click or a recovered stream cancel that switch.
        entry = self.entry
        source = self.share_source(entry)
        if not self.live_window.live or not is_url(source):
            raise BridgeError("NOT_LIVE", "当前直播源无法重新打开")
        if self._short_open or self.pending_trust:
            raise BridgeError("BUSY", "正在打开其他影片，请稍后重试")

        try:
            valid = await asyncio.wait_for(self._native_entry_matches(entry, self.m.get("path")), 1.5)
        except asyncio.TimeoutError:
            valid = False
        if not valid or self.share_source(entry) != source:
            raise BridgeError("STALE_MEDIA", "直播源已变更或播放器暂时无响应")
        return source

    async def _go_live(self, origin):
        # Reuse the confirmed URL, never a redirect or a user-supplied URL.
        source = await self.live_source()
        item = self.store.get(self.item_id) if self.item_id else None
        keep = bool(item and same_target(target_of(item), source))
        if not keep:
            item = make_item({"input": source})
        return await self._play_target(dict(item, start_pos=0), origin, host_of(source),
                                       keep, source if keep else None)

    async def recover_quality(self, entry, vid):
        """One last resort for a dead network demuxer. Never replay a CDN URL."""
        if (now() < self._quality_reopen_after or type(vid) is not int or vid <= 0
                or self.live_window.live or self.m.get("pause") is not False
                or self.m.get("eof-reached") or self._short_open or self.pending_trust
                or self.loading or not self._share_source or self.entry != entry):
            return False
        source = self.share_source(entry)
        if not is_url(source) or not self.trusted(source):
            return False

        async def verify():
            if not await self._native_entry_matches(entry, self.m.get("path")):
                return False
            if await self.mpv.get("pause") is not False or await self.mpv.get("eof-reached"):
                return False
            return any(t["id"] == vid for t in (await self._qualities())["tracks"])

        try:
            if not await asyncio.wait_for(verify(), 1.5):
                return False
        except asyncio.TimeoutError:
            return False
        pos, duration = as_pos(self.pos), as_pos(self.m.get("duration"))
        if (self.share_source(entry) != source or pos is None or not duration
                or pos + .75 >= duration or self.m.get("pause") is not False):
            return False
        if self._owned():
            self._quality_reopen_after = now() + RECOVERY_INTERVAL
            await self.emit("media.quality_stalled", {"entry": entry, "vid": vid})
            return True
        item = self.store.get(self.item_id) if self.item_id else None
        if self.item_id and (not item or not same_target(target_of(item), source)):
            return False
        keep = item is not None
        item = item or make_item({"input": source})
        self._quality_reopen_after = now() + RECOVERY_INTERVAL
        self.toast("info", "画质仍未恢复，正在从原进度重新连接")
        await self._play_target(dict(item, start_pos=pos), IN_MPV, None, keep,
                                source if keep else None, recover_vid=vid)
        return True

    async def _qualities(self):
        # The desktop gets only track ids and numeric metadata, never track titles,
        # external filenames, the stream URL or yt-dlp's signed segment URLs.
        try:
            tracks = await asyncio.wait_for(self.mpv.get("track-list"), 1.5) or []
        except asyncio.TimeoutError:
            raise BridgeError("PLAYER_UNAVAILABLE", "读取画质超时，请稍后重试")
        result = []
        for t in tracks:
            if not isinstance(t, dict) or t.get("type") != "video" or t.get("image") or t.get("albumart"):
                continue
            if type(t.get("id")) is not int or t["id"] <= 0:
                continue
            row = {"id": t["id"], "selected": bool(t.get("selected"))}
            if t.get("codec") in ("av1", "h264", "hevc", "vp9", "vp8", "mpeg2video", "mpeg4"):
                row["codec"] = t["codec"]
            for key, name in (("demux-h", "height"), ("demux-w", "width"), ("hls-bitrate", "bitrate"),
                              ("demux-fps", "fps")):
                v = t.get(key)
                if type(v) in (int, float) and 0 < v < 10**10:
                    row[name] = round(v)
            if row["selected"] and not row.get("height") and type(self.m.get("height")) is int:
                row["height"] = self.m["height"]
            result.append(row)
        # Same priority as the desktop extractor. For vertical clips use the
        # short edge, so a 1080 × 1920 clip is still in the 1080P group.
        def rank(row):
            h = row.get("height", 0)
            return min(h, row.get("width", h)), row.get("fps", 0), row.get("bitrate", 0)

        result.sort(key=rank, reverse=True)
        path = self.m.get("path")
        bili = is_url(path) and is_trusted(path, ["bilibili.com", "b23.tv"])
        return {"entry": self.entry, "tracks": result[:128], "bilibili": bili}

    async def _restart_ended(self):
        """mpv keep-open pauses on the final frame. Unpausing alone hits EOF again."""
        if (self.engine != "mpv" or self.live_window.live or not self.m.get("eof-reached")
                or self._owned()):
            return False
        # A next-file request or a seek back into this film may already have
        # reached mpv while its property-change events are still in our queue.
        # Do not rewind the next episode or replace the user's seek target.
        if (self.loading is not None or self._short_open or not self.frame_ready
                or not await self._native_entry_matches(self.entry, self.m.get("path"))):
            raise BridgeError("STALE_MEDIA", "影片已更换或正在加载，请稍后重试")
        if await self.mpv.get("seeking") or await self.mpv.get("eof-reached") is not True:
            return False
        await self.mpv.command("seek", 0, "absolute+exact")
        await self.mpv.command("set_property", "pause", False)
        return True

    async def _control(self, what, payload):
        # in a room these look like something the user did in mpv, which is
        # exactly what they are: the sync plugin passes them on
        if what == "boost" and payload.get("rate") is None:
            # letting go never fails, even if the video ended while the key was held
            held, self.held_speed = self.held_speed, None
            if held is not None:
                try:
                    await self.mpv.command("set_property", "speed", held)
                except MpvError as e:
                    log.info("control.boost: %s", e)
            return {"boost": False}
        if not self.m.get("path"):
            raise BridgeError("PLAYER_UNAVAILABLE", "现在没有在放视频")
        try:
            if (what in ("play", "toggle_pause") and payload.get("scope") != "room"
                    and await self._restart_ended()):
                return {}
            if what in ("play", "pause"):
                await self.mpv.command("set_property", "pause", what == "pause")
            elif what == "toggle_pause":
                await self.mpv.command("cycle", "pause")
            elif what == "seek":
                pos = payload.get("pos")
                if payload.get("mode") == "relative":
                    if isinstance(pos, bool) or not isinstance(pos, (int, float)) or abs(pos) > 1e7:
                        raise BridgeError("BAD_REQUEST", "跳转的位置不对")
                    pos = max(0.0, (await self.mpv.get("time-pos") or 0.0) + pos)
                elif as_pos(pos) is None:
                    raise BridgeError("BAD_REQUEST", "跳转的位置不对")
                await self.mpv.command("seek", pos, "absolute")
            elif what == "rate":
                rate = as_pos(payload.get("rate"))
                if rate is None or not 0.25 <= rate <= 4.0:
                    raise BridgeError("BAD_REQUEST", "倍速要在 0.25 到 4 之间")
                self.held_speed = None          # a speed chosen on purpose is what stays afterwards
                await self.mpv.command("set_property", "speed", rate)
            elif what == "boost":
                # Long press: a temporary speed. {"rate": null} lets go and restores the speed from before.
                rate = as_pos(payload.get("rate"))
                if rate is None or not 0.25 <= rate <= 4.0:
                    raise BridgeError("BAD_REQUEST", "倍速要在 0.25 到 4 之间")
                speed = self.m.get("speed")
                await self.mpv.command("set_property", "speed", rate)
                if self.held_speed is None:
                    self.held_speed = speed if type(speed) in (int, float) and speed > 0 else 1.0
                return {"boost": True}
            elif what in ("volume", "brightness"):
                value = payload.get("value")
                low = 0 if what == "volume" else -100
                if type(value) not in (int, float) or not low <= value <= 100:
                    raise BridgeError("BAD_REQUEST", "调节值超出范围")
                if what == "brightness":
                    await self.playback_tools.brightness(round(value))
                else:
                    await self.mpv.command("set_property", what, round(value))
                    self.shield.manual("volume")
                if what == "volume" and value > 0 and self.m.get("mute"):
                    await self.mpv.command("set_property", "mute", False)
            elif what == "mute":
                if type(payload.get("muted")) is not bool:
                    raise BridgeError("BAD_REQUEST", "静音状态无效")
                await self.mpv.command("set_property", "mute", payload["muted"])
            elif what == "qualities":
                return await self._qualities()
            elif what == "quality":
                return await self._quality.request(payload)
            elif what == "sub_visibility":
                if type(payload.get("visible")) is not bool:
                    raise BridgeError("BAD_REQUEST", "字幕显示状态无效")
                if payload.get("overlay") and (payload.get("entry") != self.entry or
                                               "danmaku/danmaku" not in self._overlays):
                    raise BridgeError("STALE_MEDIA", "弹幕轨道已变化，请重新选择")
                prop = self.overlay_visibility()
                if prop == "secondary-sub-visibility":
                    prop = "file-local-options/" + prop
                await self.mpv.command("set_property", prop, payload["visible"])
                if prop.startswith("file-local-options/"):
                    self._danmaku_visible = payload["visible"]
            else:
                raise BridgeError("BAD_REQUEST", "不认识的请求：control.%s" % what)
        except MpvError as e:
            log.info("control.%s: %s", what, e)
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器没有响应（%s）" % e.reason)
        return {}

    # ========================================================= typed in mpv
    async def _on_lua(self, p):
        try:
            if p.get("cmd") == "chat":
                await self.typed(str(p.get("text", "")))
            elif p.get("cmd") == "key":
                await self._key(str(p.get("name", "")))
        except BridgeError as e:
            self.complain(e)

    async def _key(self, name):
        if await self._intercept("lua.key", {"name": name}, IN_MPV):
            return
        if name == "playlist":
            self._show_queue()
        elif name == "panel":
            await self.enable_plugin("panel")
        else:
            self.sys("同步房间插件没有启用（输入 /plugin sync on 启用）", "error")

    async def typed(self, text):
        text = text.strip()
        if not text:
            return
        if text.startswith("/") and not text.startswith("//"):
            parts = text[1:].split(None, 1)
            if parts:
                cmd, arg = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
                if not await self._intercept("lua.command", {"cmd": cmd, "arg": arg}, IN_MPV):
                    await self._command(cmd, arg)
            return
        text = text[1:] if text.startswith("//") else text
        if await self._intercept("lua.chat", {"text": text}, IN_MPV):
            return
        if is_url(text) or os.path.isfile(text.strip('"')):
            await self.play_text(text, IN_MPV)
        else:
            self.sys("粘贴网址或文件路径就能播放。想聊天要先加入房间（Alt+j），/help 查看命令", "error")

    async def _command(self, cmd, arg):
        if cmd in ("help", "h", "?"):
            lines = list(HELP)
            for p in self.plugins.values():
                lines += p.help
            self.panel("yiqikan 命令", lines, 20)
        elif cmd in ("open", "o", "addplay", "qas"):
            if not arg:
                raise BridgeError("BAD_REQUEST", "用法：/%s 网址或文件路径" % cmd)
            await self.play_text(arg, IN_MPV)
        elif cmd in ("pl", "ql", "playlist", "sel", "qs", "select", "del", "qd", "remove",
                     "add", "a", "qa", "next", "n", "prev", "clear"):
            await self._my(cmd, arg)
        elif cmd == "my":
            sub, _, rest = arg.partition(" ")
            if sub.isdigit():
                sub, rest = "sel", sub
            await self._my(sub.lower() or "pl", rest.strip())
        elif cmd in ("seek", "s"):
            target = parse_time(arg, await self.mpv.get("time-pos"))
            if target is None:
                raise BridgeError("BAD_REQUEST", "用法：/seek 1:23:45、/seek 90 或 /seek +30")
            await self.mpv.command("seek", target, "absolute")
        elif cmd in ("pause", "p"):
            await self.mpv.command("cycle", "pause")
        elif cmd == "trust":
            if self.pending_trust is None:
                self.sys("现在没有等待允许的网站")
                return
            item, keep, selected = self.pending_trust
            host = host_of(item["uri"])
            self.session_trusted.add(host)
            self.sys("本次运行允许 %s" % host)
            await self.play(item, IN_MPV, keep=keep, selected=selected)
        elif cmd in ("plugin", "plugins"):
            await self._cmd_plugin(arg.split())
        elif cmd == "panel":
            await self.enable_plugin("panel")
        else:
            raise BridgeError("BAD_REQUEST", "没有这个命令：/%s（/help 查看全部）" % cmd)

    async def _my(self, cmd, arg):
        """The personal list."""
        if cmd in ("pl", "ql", "playlist"):
            self._show_queue()
        elif cmd in ("add", "a", "qa"):
            if not arg:
                raise BridgeError("BAD_REQUEST", "用法：/add 网址或文件路径")
            item = make_item({"input": arg})
            res = self.store.add([item])
            self._queue_changed()
            self.sys_about(item, "已加入待播列表（第 %d 个）：%%s" % res["total"])
        elif cmd in ("sel", "qs", "select"):
            item = self.by_number(arg)
            await self.play(item, IN_MPV, selected=target_of(item))
        elif cmd in ("del", "qd", "remove"):
            item = self.by_number(arg)
            await self.command("queue.remove", {"id": item["id"]}, IN_MPV)
            self.sys_about(item, "已从待播列表删除：%s")
        elif cmd in ("next", "n"):
            await self._step(+1)
        elif cmd == "prev":
            await self._step(-1)
        elif cmd == "clear":
            await self.command("queue.clear", {}, IN_MPV)
            self.sys("待播列表已清空")
        else:
            raise BridgeError("BAD_REQUEST", "用法：/my、/my 序号、/my add 网址、/my del 序号、/my next、/my clear")

    def by_number(self, arg):
        items = self.store.load()["items"]
        if not arg.isdigit() or not 1 <= int(arg) <= len(items):
            raise BridgeError("BAD_REQUEST", "序号不对（/pl 查看列表）")
        return items[int(arg) - 1]

    def _show_queue(self):
        data = self.store.load()
        items, current = data["items"], self.item_id or data["current_id"]
        if not items:
            self.panel("我的待播列表", ["（空）  用 /add 网址或文件 添加，或者在浏览器里右键视频链接加入"])
            return
        idx = next((i for i, it in enumerate(items) if it["id"] == current), 0)
        start = max(0, min(idx - 7, len(items) - 15))
        lines = []
        for i, it in enumerate(items[start:start + 15], start):
            at = it.get("start_pos") or 0
            lines.append("%s %d. %s%s" % ("▶" if it["id"] == self.item_id else "  ", i + 1, item_label(it)[:60],
                                          "  （从 %s 开始）" % fmt_time(at) if at > 0.5 else ""))
        if len(items) > 15:
            lines.append("…共 %d 项" % len(items))
        self.panel("我的待播列表", lines)

    async def _cmd_plugin(self, args):
        if len(args) == 2 and args[1].lower() in ("on", "off"):
            on = args[1].lower() == "on"
            await (self.enable_plugin if on else self.disable_plugin)(args[0].lower(), remember=True)
            self.sys("插件 %s 已%s" % (args[0].lower(), "启用" if on else "关闭"))
            return
        lines = ["%s %s（%s）" % ("[开]" if p["enabled"] else "[关]", p["name"], p["plugin_id"])
                 for p in self.plugin_states()]
        self.panel("插件", lines + ["/plugin 名字 on 或 off 开关，会记住"])
