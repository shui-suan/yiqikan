"""Coalesce rapid video track changes in the bridge's existing serial queue.

No background readers or URL rewriting. Only track numbers of the current mpv
playlist entry are retained. A single reload via its owner is the last resort. The ticker supplies progress after each change.
"""
from __future__ import annotations

import asyncio
import logging

from .common import BridgeError, now
from .media import is_url
from .mpvipc import MpvError

log = logging.getLogger("yiqikan.quality")

SETTLE = 0.8
CONFIRM = 2.5
STALL = 8.0
IPC_TIMEOUT = 1.5
NETWORK_DELAY = .22
RESTORE_WAIT = 3.0


class QualitySwitch:
    def __init__(self, bridge):
        self.b = bridge
        self._delay = None
        self.reset()

    def reset(self):
        if self._delay is not None:
            self._delay.cancel()
            self._delay = None
        self.entry = self.active = self.queued = self.good = None
        self.recent = None
        self.allowed = set()
        self.network = self.restoring = False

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
        if self._current() and self._delay is not None:
            if vid not in self.allowed:
                raise self.invalid()
            if vid == self.good:
                self.reset()
                return {"queued": False}
            self._defer(vid)
            return {"queued": True}
        if self._current() and self.active is not None:
            if vid not in self.allowed:
                raise self.invalid()
            # Newest intent wins, including a click on the track already switching in.
            self.queued = None if vid == self.active else vid
            return {"queued": self.queued is not None}
        self.reset()
        self.entry = entry
        self.network = is_url(b.m.get("path") or "")
        try:
            await self._select(vid, defer=self.network and NETWORK_DELAY > 0)
        except (Exception, asyncio.CancelledError):
            self.reset()
            raise
        return {"queued": True} if self._delay is not None else {}

    def _defer(self, vid):
        # With delayed-open DASH the first click can tie up the shared
        # demuxer on the wrong server even after vid has changed again.
        if self._delay is not None:
            self._delay.cancel()
        loop = asyncio.get_running_loop()
        self.queued = vid

        async def commit():
            if self._delay is not handle:
                return  # an already posted callback lost a race with reset
            self._delay = self.queued = None
            if not self._current():
                self.reset()
                return
            try:
                await self._select(vid)
            except (BridgeError, MpvError):
                self.reset()
                self.b.toast("warn", "画质切换失败，请重新选择")

        handle = self._delay = loop.call_later(NETWORK_DELAY, self.b.post, commit)

    async def _select(self, vid, *, defer=False):
        # A change of file can happen in mpv before its start-file event reaches
        # the bridge. Check the native playlist id even for delayed requests.
        writing = False

        async def apply():
            nonlocal writing
            b = self.b
            tracks = (await b._qualities())["tracks"]
            self.allowed = {t["id"] for t in tracks}
            if not self._current() or vid not in self.allowed:
                raise self.invalid()
            selected = next((t["id"] for t in tracks if t["selected"]), b.m.get("vid"))
            if self.active is None:
                if selected == vid:
                    self.reset()
                    return
                if type(selected) is int and selected in self.allowed:
                    self.good = selected
                if defer:
                    self._defer(vid)
                    return
            pos = await b.mpv.get("playlist-pos")
            if (type(pos) is not int or pos < 0
                    or await b.mpv.get("playlist/%d/id" % pos) != self.entry or not self._current()):
                raise self.invalid()
            if selected != vid:
                writing = True
                await b.mpv.command("set_property", "vid", vid)

        try:
            await asyncio.wait_for(apply(), IPC_TIMEOUT)
        except asyncio.TimeoutError:
            if not self.network or not writing or not self._current():
                raise BridgeError("PLAYER_UNAVAILABLE", "播放器切换画质超时，请稍后重试")
            # The write may have reached mpv. Observe it, never replay the write.
            self.b.toast("info", "正在等待播放器确认画质")
        if self._current() and self._delay is None:
            self.active = vid
            self.since = now()
            self.baseline = self.b.pos
            self.sample_at = self.advances = 0

    def sought(self):
        # A new seek can itself starve the cache at an unrelated position.
        self.recent = None

    def _watch_recent(self):
        # A few seconds of cached frames can pass CONFIRM even if the next
        # range read is wedged. Keep only track ids and timing, without
        # holding new quality choices or polling mpv for extra properties.
        entry, selected, good, since, allowed = self.recent
        b = self.b
        if (b.entry != entry or b.m.get("vid") != selected or b.loading
                or b.m.get("pause") or b.m.get("eof-reached") or b.seek_stalled
                or now() - since >= STALL):
            self.recent = None
        elif b.m.get("paused-for-cache"):
            self.recent = None
            self.entry, self.active, self.good = entry, selected, good
            self.allowed = allowed
            self.network = True
            # Preserve the original recovery budget, but a late cache pause
            # must last at least four seconds before we change tracks.
            self.since = max(since, now() - STALL / 2)
            self.baseline = b.pos
            self.sample_at = self.advances = 0

    async def tick(self):
        if self.recent:
            self._watch_recent()
        if self.active is None:
            return
        b = self.b
        if not self._current():
            self.reset()
            return
        elapsed = now() - self.since
        if elapsed < SETTLE:
            return
        # A few queued frames can move time-pos once and then freeze without
        # paused-for-cache. Require two separate, recent advances at a plausible
        # speed (the controls support up to 4x). A seek isn't proof of decoding.
        selected = b.m.get("vid") == self.active
        paused = b.m.get("pause")
        if self.network and paused and (not selected or b.m.get("paused-for-cache") or b.seek_stalled):
            self.since, self.baseline = now(), b.pos
            self.sample_at = self.advances = 0
            return
        dt = elapsed - self.sample_at
        if dt >= .2:
            moved = (selected and not b.m.get("paused-for-cache") and b.pos is not None
                     and not b.seek_stalled
                     and self.baseline is not None and 0 < b.pos - self.baseline <= 5 * dt + .5)
            self.advances = self.advances + 1 if moved else 0
            self.baseline, self.sample_at = b.pos, elapsed
        stable = (selected and not b.m.get("paused-for-cache")
                  and self.advances >= 2 and elapsed >= CONFIRM)
        limit = RESTORE_WAIT if self.network and self.restoring else STALL
        try:
            responsive = not self.network or self.advances or (paused and not b.m.get("paused-for-cache"))
            if self.queued is not None and responsive:
                if stable:
                    self.good = self.active
                target, self.queued = self.queued, None
                self.restoring = False
                await self._select(target)
            elif (stable or (selected and paused)) and self.queued is None:
                recent = None
                if self.restoring:
                    b.toast("info", "已恢复到上一个可播放的画质")
                elif self.network and stable and not paused and self.good and self.active != self.good:
                    recent = (self.entry, self.active, self.good, self.since, self.allowed)
                self.reset()
                self.recent = recent
            elif elapsed >= limit:
                # Let the next one-second poll confirm a just-resumed stream.
                if self.advances == 1 and elapsed < limit + 2:
                    return
                if self.network and (self.queued is not None or self.restoring):
                    # A successful vid acknowledgement cannot dislodge a
                    # blocked range read. Reopen at most once, via the owner.
                    entry, target = self.entry, self.queued or self.good
                    self.reset()
                    if not await b.recover_quality(entry, target):
                        b.toast("warn", "当前片源仍在缓冲，请重试或选择其他画质")
                elif not self.restoring and self.good is not None and self.good != self.active:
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
