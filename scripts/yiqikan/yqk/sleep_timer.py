"""Local sleep and end-of-episode timers. All writes run in the bridge's serial queue."""
from __future__ import annotations

import asyncio
import math

from .common import BridgeError, as_number, as_pos, now
from .media import desktop_label
from .mpvipc import MpvError
from .queue_store import display_row, target_of

GAIN = "volume-gain"
SESSION = "user-data/yiqikan-sleep-gain"
FADE_STEP = .10


class SleepTimer:
    def __init__(self, bridge):
        self.b = bridge
        self.rev = 0
        self._handle = self._published = None
        self._base = self._last = None
        self._floor = -96.
        self._reset()

    def _reset(self):
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        self.entry = self.deadline = None
        self.seconds = self.fade = 0
        self._skip_fade = False

    def close(self):
        self.rev += 1
        self._reset()

    def for_entry(self, entry):
        return self.entry is not None and self.entry == entry

    @property
    def active(self):
        return self.deadline is not None or self.entry is not None

    def state(self):
        remaining = max(0, math.ceil(self.deadline - now())) if self.deadline is not None else None
        return {"rev": self.rev, "active": self.active,
                "mode": "episode" if self.entry is not None else "countdown" if self.active else None,
                "entry": self.entry, "seconds": self.seconds, "remaining_seconds": remaining,
                "fade_seconds": self.fade, "fading": self._base is not None and self.active}

    def _publish(self):
        state = self.state()
        if state != self._published:
            self.b.emit_entry("sleep.updated", state)
            self._published = state
        return state

    async def command(self, action, args):
        b = self.b
        if action == "get" and not args:
            return self.state()
        if "rev" in args and (type(args["rev"]) is not int or args["rev"] != self.rev):
            raise BridgeError("STALE_TIMER", "定时设置已变化，请刷新后重试")
        keys = set(args) - {"rev"}
        if action == "cancel" and not keys:
            if self.active:
                self.close()
                await self._restore()
                return self._publish()
            return self.state()
        mode = args.get("mode")
        if action != "set" or mode not in ("episode", "countdown"):
            raise BridgeError("BAD_REQUEST", "请选择倒计时或播完本集停")
        if mode == "episode":
            entry = args.get("entry")
            if keys != {"mode", "entry"} or type(entry) is not int:
                raise BridgeError("BAD_REQUEST", "请选择当前正在播放的一集")
            if (entry != b.entry or b.loading or b._short_open or not b.frame_ready
                    or not b.m.get("path") or b.m.get("eof-reached")):
                raise BridgeError("STALE_MEDIA", "影片已切换或尚未就绪")
            if b.live_window.live or not as_pos(b.m.get("duration")):
                raise BridgeError("NO_EPISODE", "直播或未知时长的片源请用倒计时")
        else:
            seconds = args.get("seconds")
            if type(seconds) is not int or not 1 <= seconds <= 86400:
                raise BridgeError("BAD_REQUEST", "倒计时请设为 1 秒至 24 小时")
            fade = args.get("fade_seconds", min(15, seconds))
            if (keys - {"mode", "seconds", "fade_seconds"} or type(fade) is not int
                    or not 0 <= fade <= min(60, seconds)):
                raise BridgeError("BAD_REQUEST", "渐弱时长可设为 0 至 60 秒，且不超过倒计时")

            if not getattr(b, "capabilities", {}).get("sleep_fade", True):
                # No gain filter is available. Never approximate a fade by
                # overwriting a user's volume or the Windows mixer.
                fade = 0

        # Validate first; a stale settings window must not cancel a valid timer.
        self.close()
        await self._restore()
        if mode == "episode":
            self.entry = entry
        else:
            self.seconds, self.fade, self.deadline = seconds, fade, now() + seconds
            self._schedule()
        return self._publish()

    def media_changed(self, replacement=None):
        if self.entry is not None:
            self.close()
            self.entry = replacement
            self._publish()
            if replacement is None:
                self.b.toast("info", "影片已切换，已取消播完本集停")

    def _schedule(self):
        left = self.deadline - now()
        # One outstanding callback at most, even across a blocked IPC write.
        interval = FADE_STEP if left <= self.fade and not self._skip_fade else 1.
        delay = min(left, interval, left - self.fade if left > self.fade else interval)
        self._handle = asyncio.get_running_loop().call_later(
            max(.01, delay), self.b.post, self._pulse, self.rev)

    async def _pulse(self, rev):
        if rev != self.rev or self.deadline is None:
            return
        self._handle = None
        left = self.deadline - now()
        if left <= 0:
            await self.finish()
            return
        if left < self.fade and not self._skip_fade:
            await self._attenuate(1. - left / self.fade)
        if now() >= self.deadline:
            await self.finish()
            return
        self._publish()
        self._schedule()

    async def finish(self):
        """Detach before pause and EOF observers. Never issue a room control."""
        b = self.b
        self.close()
        b._cancel_short("定时停播，已取消打开链接")
        if b.loading:
            b.loading["pause_on_load"] = True
        try:
            await b.emit("media.sleep", {})
            paused = await self._write("pause", True)
            if not paused:
                # The first write may have been applied but its IPC reply lost.
                paused = await self._read("pause") is True or await self._write("pause", True)
        finally:
            await self._restore()
        self._publish()
        if paused:
            b.toast("info", "睡前定时已结束，已在本机暂停")
        else:
            b.toast("warn", "定时已结束，播放器未确认暂停，请检查播放状态")

    async def eof(self):
        if self.for_entry(self.b.entry) or self.deadline is not None and now() >= self.deadline:
            await self.finish()
            return True
        return False

    async def _read(self, name):
        try:
            return await asyncio.wait_for(self.b.mpv.get(name), .35)
        except (asyncio.TimeoutError, MpvError):
            return None

    async def _write(self, name, value):
        try:
            return await asyncio.wait_for(self.b.mpv.set(name, value), .35)
        except (asyncio.TimeoutError, MpvError):
            return False

    async def _attenuate(self, portion):
        # Leave volume, mute, the audio preset and system volume alone. Keep
        # a short recovery record only inside this mpv instance. A companion
        # restarting between the two writes can undo either previous gain.
        gain = as_number(await self._read(GAIN))
        if gain is None or not -96 <= gain <= 12:
            self._skip_fade = True
            return
        if self._base is None:
            minimum = as_number(await self._read("volume-gain-min"))
            self._floor = minimum if minimum is not None and -96 <= minimum <= gain else -96.
            self._base = self._last = gain
        elif abs(gain - self._last) > .01:
            # An explicit gain change takes precedence over automatic fading.
            self._base = self._last = None
            self._skip_fade = True
            await self._write(SESSION, None)
            return
        value = round(max(self._floor, self._base - 48 * portion ** 2), 3)
        if not await self._write(SESSION, [self._base, self._last, value]):
            self._skip_fade = True
            return
        if await self._write(GAIN, value):
            self._last = value
        else:
            self._skip_fade = True

    async def recover(self):
        # A companion-only restart must not leave a half-faded mpv. The timer
        # itself is never persisted; never interfere with a newly set timer.
        if not self.active:
            await self._restore(recovering=True)

    async def _restore(self, recovering=False):
        if self._base is None and not recovering:
            return
        record = await self._read(SESSION)
        if (not isinstance(record, list) or len(record) != 3
                or not all(as_number(n) is not None and -96 <= n <= 12 for n in record)
                or not record[2] <= record[1] <= record[0] <= record[2] + 48.01):
            record = None
        if record is None and self._base is not None:
            record = [self._base, self._last, self._last]
        self._base = self._last = None
        if record is None:
            return
        for _ in range(2):
            gain = as_number(await self._read(GAIN))
            if gain is None:
                continue
            if (not any(abs(gain - n) <= .01 for n in record[1:])
                    or abs(gain - record[0]) <= .001 or await self._write(GAIN, record[0])):
                await self._write(SESSION, None)
                return
        # Keep the mpv-local recovery marker on a transient pipe failure.
        self.b.toast("warn", "播放器未确认恢复原有增益，请检查音量")


AUTO_NEXT_MS = 4000


def _following(items, current):
    for i, item in enumerate(items):
        if item["id"] == current:
            return items[i + 1] if i + 1 < len(items) else None


def _identity(item):
    return item["id"], target_of(item), item.get("_dav_key")


class AutoNext:
    def __init__(self, bridge):
        self.b = bridge
        self.timer = self.token = self.item = None

    def listening(self):
        return any(s.desktop and "playback" in s.topics
                   for s in getattr(self.b.control, "sessions", ()))

    def _eligible(self):
        b = self.b
        return (b.end_pref == "next" and b.m.get("eof-reached") and b.m.get("path")
                and type(b.entry) is int and b.frame_ready and not b.live_window.live
                and b.loading is None and not b._short_open and not b.sleep_timer.active
                and not (b._spire and b._spire.phase in ("choosing", "watching"))
                and not b._owned() and self.listening())

    def start(self, origin):
        b = self.b
        if self.timer or not self._eligible():
            return
        item = _following(b.store.load()["items"], b.item_id)
        if not item:
            return
        self.item, self.entry, self.current, self.path = item, b.entry, b.item_id, b.m["path"]
        self.origin, self.token = origin, object()
        self.deadline = now() + AUTO_NEXT_MS / 1000
        # Always re-enter the bridge queue. A cancelled callback may already
        # be in it, even if the same file has since been replayed to EOF.
        self.timer = asyncio.get_running_loop().call_later(
            AUTO_NEXT_MS / 1000, b.post, self._expire, self.token)

    def state(self, local_names):
        if self.timer:
            row = display_row(self.item, self.b.store.privacy, local_names)
            return dict(id=self.item["id"], title=desktop_label(row)[:160], total_ms=AUTO_NEXT_MS,
                        remaining_ms=max(0, min(AUTO_NEXT_MS, math.ceil((self.deadline - now()) * 1000))))

    def cancel(self, notify=True):
        if self.timer:
            self.timer.cancel()
            self.timer = self.token = self.item = self.path = None
            if notify:
                self.b._push_playback()

    def refresh(self, data=None):
        if not self.timer:
            return
        b = self.b
        if (not self._eligible() or (b.entry, b.item_id, b.m["path"]) != (self.entry, self.current, self.path)):
            self.cancel()
        elif data is not None:
            item = _following(data["items"], self.current)
            if not item or _identity(item) != _identity(self.item):
                self.cancel()
            else:
                self.item = item  # asynchronous title enrichment

    async def _still_ended(self):
        b = self.b
        return (await b._native_entry_matches(self.entry, self.path)
                and await b.mpv.get("seeking") is False and await b.mpv.get("eof-reached") is True)

    async def _advance(self):
        b = self.b
        try:
            if not await asyncio.wait_for(self._still_ended(), .75):
                return
            self.refresh(b.store.load())
            if not self.timer:
                return
            item = self.item
        except (MpvError, OSError, asyncio.TimeoutError):
            return
        finally:
            self.cancel()
        # Use the normal queue path, including short-link and trust checks.
        return await b.play(item, self.origin, selected=target_of(item))

    async def _expire(self, token):
        if self.timer and token is self.token:
            await self._advance()

    async def command(self, args):
        if (set(args) != {"op", "entry"} or args["op"] not in ("now", "cancel")
                or type(args["entry"]) is not int):
            raise BridgeError("BAD_REQUEST", "请指定当前影片和连播操作")
        if self.timer and args["entry"] == self.entry == self.b.entry:
            if args["op"] == "cancel":
                self.cancel()
                return {"cancelled": True}
            result = await self._advance()
            if result is not None:
                return result
        raise BridgeError("STALE_MEDIA", "本次连播已结束或片单已变化，请查看当前影片")
