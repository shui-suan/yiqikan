"""Transient, desktop-only protection. All calls run on the bridge queue."""
import asyncio
import math

from .common import BridgeError, as_number
from .mpvipc import MpvError


ZOOM = "video-zoom"
VOLUME = "volume"
_ERRORS = (BridgeError, MpvError, asyncio.TimeoutError)


class Shield:
    """Own a setting only while it still has the last value we wrote."""

    def __init__(self, bridge):
        self.b = bridge
        self.entry = None
        self.owned = {}  # property -> (original, last applied)
        self.pending = {}  # unacknowledged write during a transition

    @property
    def active(self):
        return self.entry is not None

    def manual(self, key, before=None):
        # A slider interaction always wins, even if it chose the same value.
        # Let video_view keep its own (pre-shield) reset baseline.
        self.pending.pop(key, None)
        pair = self.owned.pop(key, None)
        if pair and before is not None and math.isclose(before, pair[1], abs_tol=1e-5):
            return pair[0]
        return before

    def reset_zoom(self, actual, original, last):
        # A picture reset under the shield changes what to restore on release.
        # Do not unmask the picture while resetting its other parameters.
        pair = self.owned.get(ZOOM)
        if not pair or not math.isclose(pair[1], actual, abs_tol=1e-5):
            return False
        if math.isclose(pair[0], last, abs_tol=1e-5):
            self.owned[ZOOM] = original, actual
        return True

    async def _number(self, key):
        value = as_number(await self.b.playback_tools._get(key))
        if value is None:
            raise BridgeError("PLAYER_UNAVAILABLE", "无法读取当前缩放或音量")
        return value

    async def _move(self, key, target):
        await self.b.playback_tools._set(key, target, local=key == ZOOM)
        if key == VOLUME:
            self.b.m[VOLUME] = target

    async def _transition(self, enable):
        b = self.b
        goals = {}
        for key in tuple(self.owned):
            original, last = self.owned[key]
            goal = original
            if enable:
                goal = min(original, math.log2(.65)) if key == ZOOM else original * .4
            if math.isclose(last, goal, abs_tol=1e-6):
                self.owned.pop(key)
            else:
                goals[key] = last, goal
        # Keep the transition short and bounded. Do not leave any background
        # tween behind to race the next media, user command or room teardown.
        for progress in (.2, .5, .8, .96, 1.):
            if not self.owned:
                break
            if ZOOM in self.owned:
                await b.playback_tools._check(self.entry, b.m.get("path"))
            for key in tuple(self.owned):
                if not math.isclose(await self._number(key), self.owned[key][1], abs_tol=1e-5):
                    self.owned.pop(key)
                    continue
                start, goal = goals[key]
                target = goal if progress == 1 else start + progress * (goal - start)
                # An IPC timeout may happen before OR after mpv applies the
                # change. Keep both possible native values until acknowledged.
                self.pending[key] = target
                await self._move(key, target)
                self.owned[key] = self.owned[key][0], target
                self.pending.pop(key)
            if progress != 1.:
                await asyncio.sleep(.018)

    async def clear(self, *, switched=False, smooth=False):
        """Release independently, including after a partial enable failure.

        Zoom belongs to file-local-options so mpv itself handles file switches.
        Volume belongs to the player so a switch still needs a guarded restore.
        """
        if not self.active and not self.owned:
            return
        if switched:
            self.owned.pop(ZOOM, None)
            self.pending.pop(ZOOM, None)
        if smooth:
            try:
                await self._transition(False)
            except _ERRORS:
                pass  # fall back to a single guarded restore below
        self.entry = None
        for key in tuple(self.owned):
            original, last = self.owned[key]
            try:
                if key == ZOOM and not await asyncio.wait_for(
                        self.b._native_entry_matches(self.b.entry, self.b.m.get("path")), .6):
                    # A failed native read is indistinguishable from a pending
                    # file switch. Retry until start/end-file drops the lease.
                    continue
                actual = await self._number(key)
                if actual != original and (math.isclose(actual, last, abs_tol=1e-5)
                        or math.isclose(actual, self.pending.get(key, last), abs_tol=1e-5)):
                    await self._move(key, original)
            except _ERRORS:
                # Retry transient IPC failures on the next bridge tick, never
                # apply a stale zoom to a different file.
                continue
            self.pending.pop(key, None)
            self.owned.pop(key)
        self.b._push_playback()

    async def command(self, entry, params):
        b = self.b
        if params.keys() != {"enabled"} or type(params["enabled"]) is not bool:
            raise BridgeError("BAD_REQUEST", "请指定是否启用护盾")
        if type(entry) is not int or entry != b.entry or (self.active and self.entry != entry):
            raise BridgeError("STALE_MEDIA", "影片已切换")
        if not params["enabled"] or (self.owned and not self.active):
            await self.clear(smooth=self.active)
            if self.owned:
                raise BridgeError("PLAYER_UNAVAILABLE", "正在恢复画面与音量，请稍后重试")
        if params["enabled"] and not self.active:
            if b.m.get("vid") is False:
                raise BridgeError("BAD_REQUEST", "请在视频画面中使用护盾")
            await b.playback_tools._check(entry, b.m.get("path"))
            zoom, volume = await asyncio.gather(self._number(ZOOM), self._number(VOLUME))
            self.entry = entry
            self.owned = {ZOOM: (zoom, zoom), VOLUME: (volume, volume)}
            try:
                await self._transition(True)
                await b.playback_tools._check(entry, b.m.get("path"))
            except _ERRORS:
                await self.clear()
                raise
            b._push_playback()
        return {"entry": entry, "shield": self.active}
