"""First-party handlers. A package only supplies bounded numeric parameters."""
from __future__ import annotations

import asyncio
import logging

from ..common import BridgeError, now
from .service import ACTIONS, Market
from .state import BLOCKED, active, empty

log = logging.getLogger("yiqikan.market")


class WatchClock:
    """Count actual play time, not media offsets or time spent paused/asleep."""
    def __init__(self, minutes):
        self.minutes = minutes
        self.elapsed = 0.0
        self.last = None
        self.counting = False

    def sample(self, wall, playing, pos):
        self.counting = False
        previous = self.last
        self.last = (wall, pos) if playing and pos is not None else None
        if not previous or not self.last:
            return False
        dt = wall - previous[0]
        advanced = pos - previous[1]
        if not (0 < dt <= 3.0 and 0 < advanced <= 5 * dt + .5):
            return False
        self.counting = True
        self.elapsed += dt
        if self.elapsed < self.minutes * 60:
            return False
        self.elapsed %= self.minutes * 60
        return True


class Runtime:
    def __init__(self, bridge):
        self.bridge = bridge
        self.service = Market(bridge.store.dir)
        self.lock = asyncio.Lock()
        self.busy = 0
        self.refreshing = False
        self.style = self.clock = self.clock_id = None
        self.presets = None
        self.adopting = False
        self._appearance = dict.fromkeys(("seekbar", "wavebar", "theme"))
        self.revision = -1
        self.issue = None
        self.retry_at = None
        self.last_query = None

    def request(self, action, payload):
        if self.busy >= 8 or (action == "refresh" and self.refreshing):
            raise BridgeError("BUSY", "插件市场正在处理请求，请稍后重试")
        self.busy += 1
        if action == "refresh":
            self.refreshing = True
        return asyncio.ensure_future(self._run(action, payload))

    async def _run(self, action, payload):
        # The bridge protocol can complete a request later. Never hold up mpv,
        # chat or the room clock for a download, file lock, fsync or JSON parse.
        try:
            loop = asyncio.get_running_loop()
            if action == "refresh":
                result, _ = await loop.run_in_executor(None, self.service.dispatch, action, payload)
                self._changed("catalog")
                return result
            async with self.lock:
                if action in ("clock", "reset_clock"):
                    if action == "reset_clock":
                        if (not self.clock or payload.get("id") != self.clock_id or
                                type(payload.get("revision")) is not int or payload["revision"] != self.revision):
                            raise BridgeError("STALE", "休息提醒已变化，请重新查看")
                        self.clock = WatchClock(self.clock.minutes)
                    return self._clock_status()
                previous = self.revision, self.issue
                if action == "_startup":
                    state, issue = await loop.run_in_executor(None, self.service.local.load)
                    result = {}
                else:
                    result, state = await loop.run_in_executor(None, self.service.dispatch, action, payload)
                    issue = result.get("issue")
                self.issue = issue
                self.retry_at = now() + 3 if issue == "STORAGE_ERROR" else None
                if issue and issue != previous[1]:
                    log.warning("plugin records unavailable (%s)", issue)
                self._apply(state)
                if action in ("list", "detail"):
                    result["clock"] = self._clock_status()
                if action in ACTIONS or previous != (self.revision, self.issue):
                    self._changed()
                return result
        except asyncio.CancelledError:
            return BridgeError("CANCELLED", "插件操作已取消")
        except BridgeError as e:
            # A write may be the first operation to encounter an unreadable
            # permission store. Never run the previous settings on that basis.
            if e.code in BLOCKED and action in ACTIONS:
                self.issue = e.code
                self.retry_at = now() + 3 if e.code == "STORAGE_ERROR" else None
                self._apply(empty())
                self._changed()
            return e
        except OSError:
            return BridgeError("STORAGE_ERROR", "插件存档读写失败，请检查磁盘空间和写入权限")
        except Exception as exc:
            # Imported data and user paths never belong in a log or a toast.
            log.warning("market operation failed (%s)", type(exc).__name__)
            return BridgeError("UNAVAILABLE", "插件操作未完成，请稍后重试")
        finally:
            self.busy -= 1
            if action not in ("_startup", "clock", "reset_clock"):
                self.last_query = now()
            if action == "refresh":
                self.refreshing = False

    def _clock_status(self):
        # Desktop only. No room event, media metadata, file write or network I/O.
        if not self.clock:
            return {}
        return dict(id=self.clock_id, elapsed=int(self.clock.elapsed),
                    period=60 * self.clock.minutes, counting=self.clock.counting)

    def _changed(self, reason="state"):
        self.bridge.emit_entry("plugin.event", {"plugin_id": "market", "name": "changed",
                                                "data": {"revision": self.revision,
                                                         "issue": self.issue, "reason": reason}})

    def appearance(self):
        # Never expose a mutable reference to the settings or the package metadata.
        return {kind: dict(values) if values is not None else None
                for kind, values in self._appearance.items()}

    def _player_presets(self):
        if self.presets is None:
            from .playback import PlaybackPresets
            self.presets = PlaybackPresets(self.bridge)
        return self.presets

    def media_changed(self, *, tracks_only=False, adopted=False):
        if getattr(self.bridge, "engine", None) in ("vlc", "mpc-hc", "mpc-be"):
            return
        if adopted and not self.presets:
            # Permissions may have been revoked while mpv was left running.
            # Wait until the initial state read before reconciling its effects.
            self.adopting = True
            if self.revision >= 0:
                self._player_presets().schedule("recover")
                self.adopting = False
        elif self.presets:
            self.presets.media_changed(tracks_only=tracks_only)

    def _apply(self, state):
        effects = active(state)
        if getattr(self.bridge, "engine", None) in ("vlc", "mpc-hc", "mpc-be"):
            # Do not touch stored preferences. Only the panel theme and clock
            # run without an embedded video surface.
            effects = {k: v for k, v in effects.items() if k in ("theme", "break")}
        reminder = effects.get("break")
        clock_id = next((pid for pid, row in state["installed"].items()
                         if row["enabled"] and row["release"]["manifest"]["kind"] == "break"), None)
        if reminder is None:
            self.clock = self.clock_id = None
        elif (not self.clock or self.clock.minutes != reminder["minutes"] or clock_id != self.clock_id):
            self.clock_id = clock_id
            self.clock = WatchClock(reminder["minutes"])
        self.revision = state["revision"]
        if self.presets or self.adopting or effects.keys() & {"audio", "subtitle", "video"}:
            self._player_presets().update(effects.get("audio"), effects.get("subtitle"), effects.get("video"))
            if self.adopting:
                self.presets.schedule("recover")
                self.adopting = False
        # Subscribers replace their whole appearance, including on cold start.
        appearance = {kind: effects.get(kind) for kind in self._appearance}
        if self._appearance != appearance:
            self._appearance = appearance
            self.bridge.emit_entry("appearance.updated", self.appearance())
        if self.style != effects.get("danmaku"):
            self.style = effects.get("danmaku")
            # The danmaku handler owns its overlay, independent of subtitles.
            self.bridge.post_for("danmaku", self._refresh_style, self.style)

    async def _refresh_style(self, style):
        if style != self.style:
            return
        plugin = self.bridge.plugins.get("danmaku")
        if plugin:
            await plugin.on_event("market.style", {})
            self.bridge._push_snapshot()

    def tick(self):
        if not self.busy and self.last_query is not None and now() - self.last_query >= 45:
            self.service.release_cache()
            self.last_query = None
        if not self.clock:
            return
        b = self.bridge
        try:
            playing = (b.frame_ready and b.m.get("vid") is not False and b.m.get("pause") is False
                       and not b.loading and not b.m.get("paused-for-cache") and not b.m.get("eof-reached"))
            if self.clock.sample(now(), playing, b.pos):
                b.toast("info", "已观看 %d 分钟，起身活动一下吧" % self.clock.minutes)
        except Exception as exc:
            self.clock = None
            log.warning("rest reminder paused (%s)", type(exc).__name__)
