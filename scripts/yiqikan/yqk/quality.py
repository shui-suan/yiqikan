"""Coalesce rapid video track changes in the bridge's existing serial queue.

The desktop's Bilibili DASH sources use a file-local track choice on a fresh
demuxer. Signed URLs stay in mpv. A replacement is not a new user playback.
"""
from __future__ import annotations

import asyncio
import logging
import math

from .common import BridgeError, now
from .mpvipc import MpvError

log = logging.getLogger("yiqikan.quality")

SETTLE = 0.8
STALL = 8.0
IPC_TIMEOUT = 1.5
RELOAD_TIMEOUT = 12


class QualitySwitch:
    def __init__(self, bridge):
        self.b = bridge
        self.transition = None
        self.reset()

    def reset(self):
        if self.transition:
            self.b.m["paused-for-cache"] = False
        self.transition = None
        self.entry = self.active = self.queued = self.good = None
        self.allowed = set()
        self.restoring = False

    def _current(self):
        b = self.b
        return (self.entry is not None and b.entry == self.entry and not b.loading
                and b.m.get("path") and not b.m.get("eof-reached"))

    @staticmethod
    def invalid():
        return BridgeError("BAD_REQUEST", "影片或可用清晰度已变化，请重新选择")

    async def request(self, payload):
        b = self.b
        vid, entry = payload.get("id"), payload.get("entry")
        if (type(vid) is not int or type(entry) is not int
                or (entry != b.entry and not (self.transition and entry == self.transition["old"]))
                or b.loading or b.m.get("eof-reached")):
            raise self.invalid()
        if self._current() and self.active is not None:
            if vid not in self.allowed:
                raise self.invalid()
            # Newest intent wins, including a click on the track already switching in.
            self.queued = None if vid == self.active else vid
            return {"queued": self.queued is not None}
        self.reset()
        self.entry = entry
        try:
            await self._select(vid)
        except Exception:
            self.reset()
            raise
        return {}

    async def _select(self, vid):
        # A change of file can happen in mpv before its start-file event reaches
        # the bridge. Check the native playlist id even for delayed requests.
        async def apply():
            b = self.b
            info = await b._qualities()
            tracks = info["tracks"]
            self.allowed = {t["id"] for t in tracks}
            if not self._current() or vid not in self.allowed:
                raise self.invalid()
            pos = await b.mpv.get("playlist-pos")
            if type(pos) is not int or await b.mpv.get("playlist/%d/id" % pos) != self.entry:
                raise self.invalid()
            selected = next((t["id"] for t in tracks if t["selected"]), b.m.get("vid"))
            if self.active is None:
                if selected == vid:
                    self.reset()
                    return
                if type(selected) is int and selected in self.allowed:
                    self.good = selected
            if selected != vid:
                if (info.get("bilibili") and b.m["path"].startswith("https://www.bilibili.com/")
                        and (await b.mpv.get("file-format") or "").startswith("multi")):
                    start = await b.mpv.get("time-pos")
                    if type(start) not in (int, float) or not math.isfinite(start) or start < 0:
                        raise self.invalid()
                    await self._reopen(vid, start)
                else:
                    await b.mpv.command("set_property", "vid", vid)
            self.active = vid
            self.since = now()
            self.baseline = getattr(b, "pos", None)
        try:
            await asyncio.wait_for(apply(), IPC_TIMEOUT)
        except asyncio.TimeoutError:
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器切换画质超时，请稍后重试")

    async def _reopen(self, vid, start, retry=False):
        """Replace only the active source and remember both native entry IDs."""
        b = self.b
        old = b.entry
        path = b.m["path"]
        if not retry:
            index = await b.mpv.get("playlist-pos")
            if type(index) is not int or await b.mpv.get("playlist/%d/id" % index) != old:
                raise self.invalid()
        # The Lua hook only reuses the current EDL if this marker, its
        # previous playlist id and the original page URL all match.
        opts = "start=%.3f,vid=%d" % (start, vid)
        if not retry:
            opts += ",script-opts-append=yiqikan-keep-edl=%d" % old
        try:
            result = await b.mpv.command("loadfile", path, "replace", -1, opts)
        except MpvError as exc:
            raise MpvError(exc.reason) from None
        entry = result.get("playlist_entry_id") if isinstance(result, dict) else None
        if type(entry) is not int:
            raise self.invalid()
        self.transition = {"old": old, "target": entry, "path": path, "start": start,
                           "deadline": now() + RELOAD_TIMEOUT, "retry": retry}
        self.active = vid
        self.entry = b.entry = entry
        b.m["paused-for-cache"] = True
        b._push_playback()

    async def _recover(self, failed=False):
        b = self.b
        step = self.transition
        if not step["retry"] and self.good and not b.loading and b.entry == step["target"]:
            try:
                # Refresh the extractor once, also for expired signed media.
                index = await b.mpv.get("playlist-pos")
                if (type(index) is not int or (index < 0 and not failed)
                        or (index >= 0 and await b.mpv.get("playlist/%d/id" % index) != b.entry)):
                    self.reset()
                    return False
                self.restoring = True
                self.queued = None
                await self._reopen(self.good, step["start"], retry=True)
                b.toast("info", "画质加载超时，正在重新解析并恢复上一个画质")
                return True
            except (MpvError, BridgeError):
                pass
        self.reset()
        if failed:
            b.m["path"] = None
            b.item_id = None
            b.frame_ready = False
        b.toast("warn", "画质加载失败，请重新打开影片")
        b._push_playback()
        return False

    async def consume(self, event):
        """Hide the demuxer lifecycle from playlist, history and room logic.

        Real user controls still pass through. A different native entry wins
        immediately, so a late completion cannot take over the next movie.
        """
        b, step = self.b, self.transition
        if not step:
            return False
        kind, eid = event.get("event"), event.get("playlist_entry_id")
        if kind == "end-file" and eid == step["old"]:
            return True
        if kind == "start-file":
            if eid == step["target"]:
                return True
            self.reset()
        elif kind == "end-file" and eid == step["target"]:
            if event.get("reason") == "error":
                return await self._recover(failed=True)
            self.reset()
        elif kind == "property-change":
            return event.get("name") in {"path", "duration", "file-size", "media-title",
                                         "paused-for-cache", "eof-reached", "height", "vid"}
        elif kind == "file-loaded":
            if await b.mpv.get("path") != step["path"]:
                self.reset()
                return False
            # mpv drops external subtitle tracks on reload. Reuse the local
            # overlay instead of fetching comments for the same movie again.
            for layer, path in list(b._overlays.items()):
                try:
                    await b.set_overlay(layer, path, "B站弹幕")
                except MpvError:
                    b.toast("warn", "弹幕恢复失败，可在弹幕设置中重试")
            return True
        elif kind == "playback-restart":
            if (await b.mpv.get("path") != step["path"]
                    or await b.mpv.get("vid") != self.active):
                return True
            self.transition = None
            b.m["vid"] = self.active
            for key in ("height", "duration", "file-size", "paused-for-cache"):
                b.m[key] = await b.mpv.get(key)
            self.since = now()
            self.baseline = step["start"]
            await b.emit("media.quality", {})
        return False

    async def tick(self):
        if self.active is None:
            return
        b = self.b
        if not self._current():
            self.reset()
            return
        if self.transition:
            if now() > self.transition["deadline"]:
                await self._recover()
            return
        elapsed = now() - self.since
        if elapsed < SETTLE:
            return
        advanced = b.pos is not None and self.baseline is not None and b.pos > self.baseline + .1
        if b.pos is not None and (self.baseline is None or b.pos < self.baseline):
            self.baseline = b.pos
        stable = (b.m.get("vid") == self.active and not b.m.get("paused-for-cache")
                  and (b.m.get("pause") or advanced))
        try:
            if self.queued is not None:
                if stable:
                    self.good = self.active
                target, self.queued = self.queued, None
                self.restoring = False
                await self._select(target)
            elif stable:
                if self.restoring:
                    b.toast("info", "已恢复到上一个可播放的画质")
                self.reset()
            elif elapsed >= STALL:
                if not self.restoring and self.good is not None and self.good != self.active:
                    self.restoring = True
                    await self._select(self.good)
                    b.toast("info", "画质切换超时，正在恢复上一个画质")
                else:
                    self.reset()
                    b.toast("warn", "当前片源仍在缓冲，请重试或选择其他画质")
        except (MpvError, BridgeError):
            self.reset()
            b.toast("warn", "画质已变化，请重新选择")
        except Exception:
            self.reset()
            log.exception("quality check failed")
            b.toast("warn", "无法切换画质，请稍后重试")
