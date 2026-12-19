"""Coalesce rapid video track changes in the bridge's existing serial queue.

No background readers or URL rewriting. Only track numbers of the current mpv
playlist entry are retained. The ticker supplies progress after each change.
"""
from __future__ import annotations

import asyncio
import logging

from .common import BridgeError, now
from .mpvipc import MpvError

log = logging.getLogger("yiqikan.quality")

SETTLE = 0.8
CONFIRM = 2.5
STALL = 8.0
IPC_TIMEOUT = 1.5


class QualitySwitch:
    def __init__(self, bridge):
        self.b = bridge
        self.reset()

    def reset(self):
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
        if (type(vid) is not int or type(entry) is not int or entry != b.entry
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
        except (Exception, asyncio.CancelledError):
            self.reset()
            raise
        return {}

    async def _select(self, vid):
        # A change of file can happen in mpv before its start-file event reaches
        # the bridge. Check the native playlist id even for delayed requests.
        async def apply():
            b = self.b
            tracks = (await b._qualities())["tracks"]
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
                await b.mpv.command("set_property", "vid", vid)
            self.active = vid
            self.since = now()
            self.baseline = getattr(b, "pos", None)
        try:
            await asyncio.wait_for(apply(), IPC_TIMEOUT)
        except asyncio.TimeoutError:
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器切换画质超时，请稍后重试")

    async def tick(self):
        if self.active is None:
            return
        b = self.b
        if not self._current():
            self.reset()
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
            elif stable and (b.m.get("pause") or elapsed >= CONFIRM):
                # Some streams decode the first few queued frames, then block.
                # Don't discard the fallback as soon as one timestamp changed.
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
