"""Local replay against the moving room clock. No new network messages."""
import asyncio
import math
from dataclasses import dataclass

from ..common import BridgeError, now

TOLERANCE = 0.30
MAX_RATE = 2.0
TARGET_SECONDS = 20.0


def plan(gap, paused, remaining, budget=None, room_rate=1.0):
    """Closing speed is the difference in rates, not the player's rate."""
    pace = 0.0 if paused else room_rate
    if pace >= MAX_RATE:
        return MAX_RATE, None
    low = 1.0 if paused else pace + 0.25
    if budget is None:
        # For a stationary target use the same initial boost as for a moving
        # target, but predict arrival from the full playback rate.
        budget = gap / (1.0 + gap / TARGET_SECONDS) if paused else TARGET_SECONDS
    if not paused:
        budget = min(budget, max(0.1, (remaining - 0.5) / pace))
    rate = min(MAX_RATE, max(low, pace + gap / max(0.1, budget)))
    rate = round(rate * 20) / 20
    return rate, gap / (rate - pace)


@dataclass
class Replay:
    item: int
    entry: object
    restore: float
    rate: float = 0.0
    revision: object = None
    deadline: float = 0.0
    timer: object = None
    suspended: bool = False
    waiting: bool = False
    was_paused: bool = False


class CatchupMixin:
    def _init_catchup(self):
        self._chase = None
        self._review = None
        self._room_clock_at = None
        self._hold = None       # speed before a long press while in a room
        self._trim_rate = None  # local, temporary sync adjustment
        self._start_trim_until = 0.0

    async def _hold_speed(self, rate):
        """control.boost while in a room. A long press means "let me go faster or slower for a
        moment": the room is not touched, so this leaves it the same way "watch alone" does.
        A catch-up waits while the key is held and goes on from wherever that left us."""
        if rate is None:
            if self._hold is None:
                return False            # started outside the room: the bridge restores it
            ch = self._chase
            if ch is None:
                await self._release_hold()
                self._review_sample(await self.mpv.get("time-pos"))
            else:
                # A timer may already be posted. Replace the replay to invalidate
                # it and check the gap now, before another 0.5s at a stale rate.
                if ch.timer is not None:
                    ch.timer.cancel()
                self._hold = None
                replay = self._chase = Replay(ch.item, ch.entry, ch.restore)
                await self._chase_step(replay)
                if self._chase is replay and replay.suspended:
                    self.expect_speed = ch.rate or ch.restore
                    await self.mpv.set("speed", self.expect_speed)
            self._changed()
            return True
        if not self._in_room():
            return False
        if type(rate) not in (int, float) or not 0.25 <= rate <= 4.0:
            raise BridgeError("BAD_REQUEST", "倍速要在 0.25 到 4 之间")
        if self.loading is not None or self.bridge.loading:
            raise BridgeError("BUSY", "影片正在加载，稍后再试")
        if not self.m.get("path"):
            raise BridgeError("PLAYER_UNAVAILABLE", "现在没有在放视频")
        if self._chase and self._chase.waiting:
            await self._end_chase()
        # A temporary room drift correction must never become a personal rate.
        speed = self.user_speed if self.slowing or getattr(self, "_trim_rate", None) else self.m.get("speed")
        if not await self.mpv.set("speed", rate):
            raise BridgeError("PLAYER_UNAVAILABLE", "无法调节播放速度")
        if not self.private:
            self.slowing = False          # the press has already replaced the correction
            self._trim_rate = None
            await self._on_private_open()
            self._set_ready(False)
        if self._hold is None:
            self._hold = speed if type(speed) in (int, float) and speed > 0 else 1.0
        self.expect_speed = rate
        if self._chase and self._review:
            self._review.update(suspended=True)
        self._changed()
        return True

    async def _release_hold(self):
        hold, self._hold = self._hold, None
        if hold is not None:
            self.expect_speed = hold
            await self.mpv.set("speed", hold)

    def _same_video(self):
        if (not self.private or self._room_live() or self._local_live()
                or not self._in_room() or self.loading is not None
                or self.bridge.loading or self.m.get("eof-reached")
                or self._room_clock_at is None or now() - self._room_clock_at > 5):
            return False
        it = self._current_item()
        if not it or not self._playing_item_matches(it, self._key_for_path(self.m.get("path"))):
            return False
        duration = self.m.get("duration")
        return (isinstance(duration, (float, int)) and math.isfinite(duration)
                and 0 < duration and 0 <= self._expected() <= duration + TOLERANCE)

    def _review_sample(self, pos):
        if self._chase:
            return
        self._review = None
        if self._same_video() and pos is not None and math.isfinite(pos):
            gap = self._projected() - pos
            if gap > TOLERANCE:
                rate, eta = plan(gap, self.rs["paused"], self.m["duration"] - self._expected(),
                                 room_rate=self.rs.get("rate", 1.0))
                self._review = self._progress(gap, rate, eta)
            elif gap < -TOLERANCE:
                self._review = self._ahead(-gap)

    def _ahead(self, lead):
        return {"active": bool(self._chase), "waiting": bool(self._chase), "direction": "ahead",
                "gap": round(lead, 1), "rate": 0, "limited": False, "suspended": False,
                "eta": None if self.rs["paused"] else math.ceil(lead / self.rs.get("rate", 1.0)),
                "paused": self.rs["paused"]}

    async def _do_wait_sync(self, args):
        self._need_room()
        pos = await self.mpv.get("time-pos")
        if (self._chase or not self._same_video() or str(args.get("id")) != str(self.current)
                or pos is None or not math.isfinite(pos) or pos - self._projected() <= TOLERANCE):
            raise BridgeError("BAD_REQUEST", "请在同一部影片且个人进度领先时使用")
        await self._stop_private_loop()
        self._chase = Replay(self.current, self.bridge.entry, self.user_speed,
                             waiting=True, was_paused=bool(self.m.get("pause")))
        await self._set_pause(True)
        await self._chase_step(self._chase)
        return self.get_ui_state()

    def _progress(self, gap, rate, eta):
        return {"active": bool(self._chase), "suspended": bool(self._chase and self._chase.suspended),
                "direction": "behind", "waiting": False,
                "gap": round(max(0, gap), 1), "rate": rate, "eta": None if eta is None else math.ceil(max(0, eta)),
                "limited": eta is None or (not self.rs["paused"] and
                            eta * self.rs.get("rate", 1.0) > self.m["duration"] - self._expected()),
                "paused": self.rs["paused"]}

    async def _do_catchup(self, args):
        self._need_room()
        if not self._same_video() or str(self.current) != str(args.get("id")):
            raise BridgeError("BAD_REQUEST", "请在房间同一部影片里回看，或选择立即同步")
        if self._chase is None:
            pos = await self.mpv.get("time-pos")
            if pos is None or not math.isfinite(pos) or self._projected() - pos < -TOLERANCE:
                raise BridgeError("BAD_REQUEST", "当前没有落后，或视频尚未就绪")
            self._review_sample(pos)
            if self._review and self._review["eta"] is None:
                raise BridgeError("BAD_REQUEST", "房间已达追赶上限，请使用立即同步")
            await self._stop_private_loop()
            self._chase = Replay(self.current, self.bridge.entry, self.user_speed)
            await self._chase_step(self._chase, start=True)
        return self.get_ui_state()

    async def _do_cancel_catchup(self, args):
        await self._end_chase()
        self._review_sample(await self.mpv.get("time-pos"))
        return self.get_ui_state()

    async def _stop_private_loop(self):
        if not getattr(self, "_desktop", False):
            return
        tools = getattr(self.bridge, "playback_tools", None)
        if tools is not None and type(tools.loop_entry) is int:
            await tools.clear_loop()

    async def _end_chase(self, reason="", joining=False):
        if joining:
            await self._stop_private_loop()
        ch, self._chase = self._chase, None
        self._review = None
        room_rate = self.rs.get("rate", 1.0)
        if ch is None:
            await self._release_hold()
            if joining and (self.user_speed != room_rate or self.m.get("speed", 1.0) != room_rate):
                self.user_speed = self.expect_speed = room_rate
                self.slowing = False
                await self.mpv.set("speed", room_rate)
            return
        # Cancelling the replay also retires its temporary override. A later
        # key-up must not restore the now-obsolete catch-up rate.
        self._hold = None
        if ch.timer is not None:
            ch.timer.cancel()
        if ch.waiting and not joining and self.bridge.entry == ch.entry:
            await self._set_pause(ch.was_paused)
        self.user_speed = self.expect_speed = room_rate if joining else ch.restore
        await self.mpv.set("speed", self.user_speed)
        if reason:
            self.ctx.toast("info", reason)

    async def _replan_chase(self):
        """Invalidate queued ticks when the room clock changes under a replay."""
        old = self._chase
        if old.timer is not None:
            old.timer.cancel()
        replacement = self._chase = Replay(old.item, old.entry, old.restore, rate=old.rate,
                                           waiting=old.waiting, was_paused=old.was_paused)
        await self._chase_step(replacement)

    async def _chase_step(self, ch, start=False):
        # Serialized with room changes and user actions. An already posted timer
        # may outlive cancellation, so check identity before touching mpv.
        if self._chase is not ch:
            return
        pos = await self.mpv.get("time-pos")
        if not self._same_video() or self.current != ch.item or self.bridge.entry != ch.entry:
            await self._end_chase("房间进度或影片已变化，已停止追赶")
            self._changed()
            return
        t = now()
        if ch.waiting:
            if pos is None or not math.isfinite(pos):
                await self._end_chase("影片尚未就绪，已取消等待")
                self._changed()
                return
            lead = pos - self._projected()
            if lead <= TOLERANCE:
                await self._back()
                self.ctx.toast("info", "已恢复房间同看")
            else:
                self._review = self._ahead(lead)
                delay = 0.1 if lead < 2 and not self.rs["paused"] else 0.5
                ch.timer = asyncio.get_running_loop().call_later(delay, self.ctx.post, self._chase_step, ch)
            self._changed()
            return
        ch.suspended = bool(self._hold is not None or (self.m.get("pause") and not start)
                            or self.m.get("paused-for-cache")
                            or pos is None or not math.isfinite(pos))
        gap = self._projected() - pos if pos is not None and math.isfinite(pos) else None
        if ch.suspended:
            ch.revision = None
            if self._review:
                self._review.update(active=True, suspended=True)
                if gap is not None:
                    self._review.update(gap=round(max(0, gap), 1))
        elif abs(gap) <= TOLERANCE:
            await self._back()
            self.ctx.toast("info", "已追上，恢复房间同看")
            self._changed()
            return
        elif gap < 0:
            await self._end_chase("你已领先房间，继续自己看")
            self._changed()
            return
        else:
            revision = (self.rs["rev"], self.rs["paused"])
            fresh = ch.revision != revision
            rate, eta = plan(gap, self.rs["paused"], self.m["duration"] - self._expected(),
                             None if fresh else ch.deadline - t, self.rs.get("rate", 1.0))
            if eta is None:
                await self._end_chase("房间已达追赶上限，请使用立即同步")
                self._changed()
                return
            if fresh:
                ch.revision, ch.deadline = revision, t + eta
            # Do not keep nudging the audio tempo for a single frame of drift.
            if not fresh and abs(rate - ch.rate) < 0.09:
                rate = ch.rate
                eta = gap / (rate - (0 if self.rs["paused"] else self.rs.get("rate", 1.0)))
            if rate != ch.rate:
                self.expect_speed = rate
                if not await self.mpv.set("speed", rate):
                    await self._end_chase("无法调节播放速度，已停止追赶")
                    self._changed()
                    return
                ch.rate = rate
            self._review = self._progress(gap, rate, eta)
        if start:
            await self._set_pause(False)
        self._changed()
        delay = 0.1 if not ch.suspended and gap <= 2.0 else 0.5
        ch.timer = asyncio.get_running_loop().call_later(delay, self.ctx.post, self._chase_step, ch)
