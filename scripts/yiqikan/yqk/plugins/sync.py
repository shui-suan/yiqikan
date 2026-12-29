# -*- coding: utf-8 -*-
"""Plugin "sync": watch together in a room (protocol in PROTOCOL.md).

The room has its own list. The personal list of the bridge is never touched
and never sent: something gets into the room only when the user shares it
(/share) or adds it to the room (/add while in a room). A file opened directly
in mpv stays private too, unless the user has set share_opened_files = yes.

While the user watches something of his own in a room (`private`), nothing
about it is reported to the others.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import secrets
import socket
from typing import NamedTuple

from ..common import (DEFAULT_PORT, BridgeError, RateLimit, as_number, as_pos, fmt_time, item_key, item_label, now,
                      live_page, report_label, room_title)
from ..config import parse_hostport
from ..diagnostics import SyncDiagnostics
from ..ballot import read_state as read_ballot
from .. import social, spoiler
from ..spire_map import read_state as read_spire
from .. import coop_map, map_signals, private_library, spotlight
from ..live import expose_variants, probe_before_start
from ..media import (EXTRACTOR_HINT, FileFinder, host_of, is_short_link, is_url, missing_extractor,
                     normalize_url, privacy_name, same_target)
from ..mpvipc import MpvError, sample_position
from ..netclient import NetClient, clock_stamp
from ..plugin import BridgePlugin
from ..queue_store import public_item
from .catchup import CatchupMixin
from .room_api import RoomApi
from .room_lookup import RoomLookup

log = logging.getLogger("yiqikan.sync")

SLOWDOWN_RATE = 0.95          # same as Syncplay
SLOWDOWN_RESET = 0.1
FASTFORWARD_EXTRA = 0.25
ALONE = "这个只有你自己在看，没有分享到房间。/share 分享给大家，/back 回到房间的视频"


class Landing(NamedTuple):
    revision: int
    target: float
    checked_at: float
    gap: float = 0.0


class PendingSeek(NamedTuple):
    target: float
    until: float
    recheck: bool


def local_addresses():
    found = []
    for fam, probe in ((socket.AF_INET, "8.8.8.8"), (socket.AF_INET6, "2001:4860:4860::8888")):
        try:
            s = socket.socket(fam, socket.SOCK_DGRAM)
            try:
                s.connect((probe, 53))   # UDP connect sends nothing
                found.append(s.getsockname()[0])
            finally:
                s.close()
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            found.append(info[4][0])
    except OSError:
        pass
    out, seen = [], set()
    for a in found:
        a = str(a).split("%")[0]
        if a in seen:
            continue
        seen.add(a)
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        out.append(ip)
    return out


class SyncPlugin(CatchupMixin, RoomApi, BridgePlugin):
    plugin_id = "sync"
    name = "同步房间"
    version = "1.0.0"
    help = (
        "—— 房间 ——",
        "/connect [地址:端口]   连接服务器（不写地址就用配置里的）；/disconnect 断开",
        "/room 房间名           换房间",
        "/ready                切换准备状态（Alt+r）；/users 成员状态（Alt+u）",
        "/share [序号]          把正在放的（或待播列表里第几个）分享到房间",
        "/back                 自己看完了，回到房间正在放的视频",
        "在房间里，直接输入文字 = 聊天（//开头发送以 / 开头的聊天）",
        "在房间里，/add /sel /del /next /prev /clear /pl 操作的是房间的片单",
        "/rescan               重新扫描媒体文件夹",
        "/noslow               切换“别人不要为我放慢”",
        "/name 新名字           改名（会重新连接）",
        "/server start [端口] [密码]  在本机开服务器；/server stop 关闭；/server 查看地址",
    )

    # ========================================================== plugin interface
    def __init__(self):
        self.lookup = RoomLookup(self)
        self._diagnostics = SyncDiagnostics()
        self._landing = None
        self._last_index = 0
        self._room_features({})
        self._substitute = None
        self.source_offset = 0.0

    async def on_enable(self, ctx):
        self.ctx = ctx
        bridge = self.bridge = ctx.bridge
        cfg = self.cfg = bridge.cfg
        self.mpv = bridge.mpv
        self.m = bridge.m               # mpv properties, kept up to date by the bridge
        self.lua, self.sys, self.panel = bridge.lua, bridge.sys, bridge.panel
        self.sid = secrets.token_hex(8)
        self.net = None
        self.net_task = None
        self.server_label = ""
        self.my_name = cfg.str("name") or os.environ.get("USERNAME") or os.environ.get("USER") or "me"
        self.room_name = cfg.str("room") or "default"
        self.joined = False
        self.entered = False            # got into this room at least once
        self._reported_stall = None      # last buffering report, scoped to one room and mpv entry
        self._room_session = None       # local boundary for open share dialogs in either window
        self._play_link = None
        self.private = False            # watching something of his own
        self._was_connected = False
        self.last_error = ""
        self.members = {}
        self.items = []
        self.current = None
        self.rs = {"paused": True, "pos": 0.0, "at_local": now(), "rev": 0, "by": None, "ref": None}
        self.lags = {}
        self.ready = False
        self.loaded_item = None
        self._review_source = None      # room item id and mpv entry retained during personal replay
        self._between_files = False
        self.synced = False
        self.loading = None
        self.after_load = False
        self.own_seek = None
        self.user_seeking = None
        self.pending_ctl = None
        self.expect_pause = None
        self.expect_speed = None
        speed = self.m.get("speed")
        self.user_speed = speed if isinstance(speed, (int, float)) else 1.0
        self.slowing = False
        self.pending_untrusted = None
        self.missing = None
        self.finder = FileFinder(cfg.list("media_dirs", ";|"), cfg.str("filename_privacy"))
        self.local_server = None
        self.local_server_password = ""
        self.privacy = cfg.str("filename_privacy")
        self._issued = []
        self._conn_args = (None, None)
        self._init_catchup()
        self._api_init()
        if cfg.bool("server_autostart"):
            ctx.post(self._server_start)
        if cfg.bool("auto_connect"):
            ctx.post(self._connect)

    async def on_disable(self):
        await self._release_hold()
        self._entered_room(BridgeError("CANCELLED", "同步插件已关闭"))
        await self._leave_room()

    async def on_event(self, event, data):
        if event == "mpv.event":
            await self._on_mpv(data)
        elif event == "media.loaded":
            await self._on_file_loaded(data["path"], data["origin"])
            self._changed()
        elif event == "media.opening":
            self._clear_substitute()
            await self._on_private_open()
        elif event == "media.sleep":
            if self._desktop and self.net is not None:
                await self.stay_private()
        elif event == "media.quality_stalled":
            item = self._current_item()
            if (self._desktop and self._can_recover() and not self._room_live()
                    and not self.rs["paused"] and item and item["kind"] == "url"
                    and self.bridge.share_source(data["entry"]) == item["uri"]):
                self.bridge.toast("info", "正在重新连接本机画质，朋友的播放不受影响")
                await self._load_room_target(item, item["uri"], recover_vid=data["vid"])
                self._changed()
        elif event == "media.live_delayed":
            if (self._desktop and self._can_recover() and self._room_live()
                    and not self.rs["paused"] and self.bridge.claim_live_recovery()):
                await self._live_edge()
        elif event == "tick.1s":
            await self._on_tick()

    async def on_intercept_command(self, kind, payload, origin):
        if "room_session" in payload and kind.startswith("control.") and not (
                kind == "control.boost" and payload.get("rate") is None):
            joined = self._in_room()
            session = self._room_session if joined else None
            item = str(self.current) if joined and self.current is not None else None
            if payload["room_session"] != session or payload.get("room_item_id") != item:
                raise BridgeError("STALE_ROOM", "房间或放映内容已改变，这次操作已取消")
        if kind == "control.live_edge":
            if self.loading is not None or self._between_files:
                raise BridgeError("STALE_MEDIA", "房间正在换片，请稍后重试")
            if self._on_current():
                if "room_session" not in payload:
                    raise BridgeError("STALE_ROOM", "请使用当前房间的直播操作")
                if self.rs["paused"]:
                    raise BridgeError("LIVE_PAUSED", "房间已暂停，继续播放后会回到最新")
                await self._live_edge()
                return True
            if self.owns_playback():
                raise BridgeError("NOT_IN_ROOM", "房间连接中，请稍后重试")
            return False
        if kind == "control.boost":
            return await self._hold_speed(payload.get("rate"))
        if kind in ("control.seek", "control.rate", "control.play", "control.pause", "control.toggle_pause"):
            scope = payload.get("scope")
            if scope not in (None, "personal", "room"):
                raise BridgeError("BAD_REQUEST", "操作范围无效")
            if scope == "room":
                self._require_control()
                if self.current is None or not (self._on_current() or self._same_video()):
                    raise BridgeError("BAD_REQUEST", "请先加入同看")
            if kind == "control.rate":
                rate = as_pos(payload.get("rate"))
                if rate is None or not 0.25 <= rate <= (2 if scope == "room" else 4):
                    raise BridgeError("BAD_REQUEST", "不支持这个播放速度")
            if kind == "control.seek":
                value = payload.get("pos")
                if type(value) not in (int, float) or not -1e7 <= value <= 1e7 or (
                        payload.get("mode") != "relative" and value < 0):
                    raise BridgeError("BAD_REQUEST", "跳转的位置不对")
            shared = scope == "room" or (scope is None and kind != "control.rate"
                                        and self._on_current() and self._can_control())
            if shared:
                if kind == "control.seek":
                    self._room_seek(payload)
                elif kind == "control.rate":
                    if not self.owner:
                        raise BridgeError("BAD_REQUEST", "请先升级房间服务器")
                    self._send_ctl("rate", self._room_position(), rate=rate)
                else:
                    play = kind == "control.play" or kind == "control.toggle_pause" and self.rs["paused"]
                    if not self._send_ctl("play" if play else "pause", self._room_position()):
                        raise BridgeError("NOT_IN_ROOM", "连接已断开")
                return True
            if (self._chase or self._hold is not None) and (kind in ("control.rate", "control.seek")
                    or self._chase and self._chase.waiting):
                await self._end_chase()
                self._changed()
            if self._on_current():
                await self._on_private_open()
                self._set_ready(False)
                self._changed()
        if kind == "lua.command":
            return await self._command(payload["cmd"], payload["arg"])
        if kind == "lua.chat":
            if not self.entered:
                return False
            if spoiler.reserved(payload["text"]):
                raise BridgeError("UNSUPPORTED", "请用桌面端发送防剧透胶囊")
            self._send({"t": "chat", "text": payload["text"]})
            return True
        if kind == "lua.key":
            return await self._key(payload["name"])
        return False

    def owns_playback(self):
        # also while reconnecting: the room decides what comes next
        return self.net is not None and (not self.private or self._chase is not None)

    def notify(self, text):
        if self.cfg.bool("show_notifications"):
            self.sys(text)
        else:
            log.info("[notice] %s", text)

    def set_identity(self, room, name):
        room, name = str(room or "").strip(), str(name or "").strip()
        if room:
            self.room_name = room[:64]
        if name:
            self.my_name = name[:32]

    # ============================================================ state utils
    def _in_room(self):
        return self.net is not None and self.net.connected and self.joined

    def _on_current(self):
        return (self._in_room() and not self.private and self.current is not None
                and self.loaded_item == self.current and self.loading is None)

    def _current_item(self):
        i = self._index_of(self.current)
        return self.items[i] if i >= 0 else None

    def _index_of(self, item_id):
        if item_id is None:
            return -1
        # Re-check against the live list: a move, restore or reconnect can
        # replace both the row and its metadata without changing the ID.
        i = self._last_index
        if i < len(self.items) and self.items[i].get("id") == item_id:
            return i
        for i, it in enumerate(self.items):
            if it.get("id") == item_id:
                self._last_index = i
                return i
        return -1

    def _local_live(self):
        window = getattr(getattr(self, "bridge", None), "live_window", None)
        return window is not None and window.live is True

    def _room_live(self):
        # A private stream never changes another viewer's clock, even when
        # the room is reconnecting or the previous item is still unloading.
        return bool(self.rs.get("live") or self._local_live() and self._on_current())

    def _room_position(self):
        """Public clock. Network controls and pending_ctl always use this axis."""
        rs = self.rs
        if self._room_live():
            return 0.0
        if rs["paused"]:
            return rs["pos"]
        return rs["pos"] + max(0.0, now() - rs["at_local"]) * rs.get("rate", 1.0)

    def _expected(self):
        """Where this copy should be, including personal replay and catch-up."""
        return max(0.0, self._projected())

    def _projected(self):
        """Unclipped target, retaining the wait before this cut's first frame."""
        return self._room_position() + self.source_offset

    def _to_room(self, pos):
        return min(1e7, max(0.0, pos - self.source_offset))

    def _reset_source_offset(self):
        self.source_offset = 0.0

    async def _forget_calibration(self):
        """Do not let a reconnect with a reused id silently adopt a private cut."""
        if self._substitute:
            self.loaded_item = self._review_source = None
            self.synced = self.after_load = False
            if self.loading and self.loading.get("substitute"):
                self.loading = None
                await self.mpv.set("start", "none")
        self._clear_substitute()

    async def _do_source_offset(self, args):
        """Align this local file only. A slate samples the same instant on both clocks."""
        self._check_session(args)
        if not self._current_item() or args.get("room_item_id") != str(self.current):
            raise BridgeError("STALE_ROOM", "房间放映内容已变更")
        if self._room_live() or self._local_live():
            raise BridgeError("LIVE_STREAM", "直播不支持片源校准")
        entry = args.get("entry")
        if (not self._desktop or type(entry) is not int or entry != self.bridge.entry
                or self._between_files or self.after_load or not self.bridge.frame_ready
                or self.loading or self.bridge.loading or self.waiting or self.lookup.play is not None
                or self.bridge.is_substitute() is True and not same_target(
                    self.m.get("path"), self._substitute_path(self._current_item()))
                or not (self._on_current() or self.private and self._review_source == (self.current, entry))):
            raise BridgeError("STALE_MEDIA", "请先加载当前房间影片，再进行本机校准")
        if (self._room_clock_at is None or now() - self._room_clock_at > 5
                or self.pending_ctl and self.pending_ctl[1] > now()
                or self.m.get("paused-for-cache") or self.bridge.seek_stalled is True
                or self.bridge._quality.active is not None):
            raise BridgeError("BUSY", "房间或影片正在同步，请稍后重试")
        keys = set(args) - {"room_session", "room_item_id", "entry"}
        if len(keys) != 1 or not keys <= {"offset", "step", "reset", "calibrate"}:
            raise BridgeError("BAD_REQUEST", "请指定一种片源校准方式")
        mode = keys.pop()
        delta = 0.0
        if mode in ("offset", "step"):
            delta = as_number(args[mode])
            if delta is None or not -600 <= delta <= 600 or (mode == "step" and abs(delta) < .001):
                raise BridgeError("BAD_REQUEST", "请使用有效的秒数，最小步进 1 毫秒")
            if mode == "step":
                delta += self.source_offset
        elif args[mode] is not True:
            raise BridgeError("BAD_REQUEST", "请明确确认片源校准操作")
        duration = as_pos(self.m.get("duration"))
        if not duration:
            raise BridgeError("PLAYER_UNAVAILABLE", "当前影片时长未知，无法校准")
        issued = False
        try:
            if await asyncio.wait_for(self.mpv.get("seekable"), .5) is not True:
                raise BridgeError("NOT_SEEKABLE", "当前片源不支持跳转")
            if not await asyncio.wait_for(self.bridge._native_entry_matches(entry, self.m.get("path")), .5):
                raise BridgeError("STALE_MEDIA", "影片已切换，请重新校准")
            if mode == "calibrate":
                if await asyncio.wait_for(self.mpv.get("seeking"), .5) is not False:
                    raise BridgeError("BUSY", "请等画面稳定后再打板")
                pos = as_pos(await sample_position(self.mpv))
                if pos is None or pos >= duration:
                    raise BridgeError("PLAYER_UNAVAILABLE", "无法读取当前画面，请稍后重试")
                delta = pos - self._room_position()
            delta = round(delta, 3)
            if abs(delta) > 600:
                raise BridgeError("BAD_REQUEST", "片源偏移范围为正负 600 秒")
            self._check_session(args)
            if mode != "calibrate":
                target = round(min(max(0.0, duration - .001), max(0.0, self._room_position() + delta)), 3)
                # The normal sync deadband would otherwise swallow 10–100 ms adjustments.
                issued = True
                await self.mpv.command("seek", target, "absolute+exact", timeout=1.5)
                self.own_seek = PendingSeek(target, now() + 6.0, True)
        except (asyncio.TimeoutError, MpvError) as error:
            if issued and (isinstance(error, asyncio.TimeoutError) or error.reason == "timeout"):
                # mpv may already have jumped. Never report an unconfirmed local PTS.
                await self.stay_private()
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认片源校准，请稍后重试") from None
        await self._end_chase(joining=True)
        self.source_offset = delta
        self._landing = None
        self.private = self.synced = self._follow_selection = False
        self.loaded_item = self.current
        self._review_source = None
        await self._apply_desktop("resume")
        return self.get_ui_state()

    def _take_state(self, st):
        try:
            rate = as_pos(st.get("rate"))
            item = self._current_item() if getattr(self, "current", None) is not None else None
            live = bool(item and item.get("kind") == "url" and
                        (st.get("live") is True or live_page(item.get("uri"))))
            self.rs = {"live": live, "rate": rate if not live and rate and 0.25 <= rate <= 2 else 1.0,
                       "paused": bool(st.get("paused")), "pos": float(st.get("pos") or 0.0),
                       "ended": not live and st.get("ended") is True and st.get("paused") is True,
                       "at_local": self.net.to_local(st.get("at")) if self.net else now(),
                       "rev": int(st.get("rev") or 0), "by": st.get("by"), "ref": st.get("ref")}
        except (TypeError, ValueError):
            return
        if self._countdown and (self._launch_rev != self.rs["rev"] or not self.rs["paused"]):
            self._countdown = None
        self._room_clock_at = now()
        self._take_nitro(st.get("nitro"))
        if live:
            self._reset_source_offset()

    def _key_for_path(self, path):
        if not path:
            return None
        if is_url(path):
            return ("url", normalize_url(path))
        return ("file", privacy_name(os.path.basename(path), self.privacy).lower())

    def _playing_item_matches(self, it, key):
        substitute = self._substitute_path(it)
        if substitute:
            return same_target(self.m.get("path"), substitute)
        if getattr(self.bridge, "is_substitute", lambda: False)() is True:
            return False  # a detached alternate file can never match by basename
        if key != item_key(it):
            return False
        size = self.m.get("file-size")
        return it["kind"] == "url" or it.get("size") is None or size is None or it["size"] == size

    def _item_for_path(self, path):
        key = self._key_for_path(path)
        return next((it for it in self.items if self._playing_item_matches(it, key)), None)

    # ========================================================= mpv commands
    async def _set_pause(self, value, *, verify=False):
        value = bool(value)
        if bool(self.m.get("pause")) == value:
            if not verify:
                return
            # Leaving a keep-open EOF can acknowledge unpause on the old
            # file while starting the new one paused, with no change event.
            # Check only on a handoff, not on every clock heartbeat.
            try:
                actual = await asyncio.wait_for(self.mpv.get("pause"), .35)
            except asyncio.TimeoutError:
                return
            if type(actual) is not bool or actual == value:
                return
            self.m["pause"] = actual
        self.expect_pause = (value, now() + 3.0)
        if await self.mpv.set("pause", value):
            self.m["pause"] = value
        else:
            self.expect_pause = None  # let the next room heartbeat retry

    async def _set_slow(self, on):
        if not on and getattr(self, "_trim_rate", None) is not None:
            self._trim_rate = None
            self.expect_speed = self.user_speed
            await self.mpv.set("speed", self.user_speed)
        if on == self.slowing:
            return
        self.slowing = on
        target = self.user_speed * (SLOWDOWN_RATE if on else 1.0)
        self.expect_speed = target
        await self.mpv.set("speed", target)

    async def _seek(self, target, *, recheck=False):
        self._landing = None
        target = max(0.0, target)
        self.own_seek = PendingSeek(target, now() + 6.0, recheck)
        try:
            await self.mpv.command("seek", round(target, 3), "absolute")
        except MpvError:
            self.own_seek = None
            return False
        return True

    def _set_ready(self, value):
        if value == self.ready:
            return
        self.ready = value
        if self._in_room():
            self.net.send({"t": "ready", "ready": value})

    def _send_ctl(self, op, pos, **extra):
        """Send a play-state change; until the server confirms it with a newer
        revision, older sync messages are ignored so they cannot undo it."""
        if self._room_live() and op in ("seek", "rate"):
            raise BridgeError("LIVE_STREAM", "直播不支持跳转和倍速")
        if not self.net.send({"t": "ctl", "op": op, "pos": pos, "item": self.current,
                              "rev": self.rs["rev"], **extra}):
            return False
        self.pending_ctl = (self.rs["rev"], now() + 3.0, pos)
        return True

    def _room_seek(self, payload):
        """Send the intent once. Only the ordered server reply seeks mpv."""
        pos = payload.get("pos")
        extra = {}
        # Private file length must neither cap the shared clock nor cross the wire.
        duration = (as_pos((self._current_item() or {}).get("dur"))
                    if self.source_offset or self._substitute_path(self._current_item())
                    else as_pos(self.m.get("duration")))
        if payload.get("mode") == "relative":
            if type(pos) not in (int, float) or not -1e7 <= pos <= 1e7:
                raise BridgeError("BAD_REQUEST", "跳转的位置不对")
            extra["delta"] = pos
            if duration:
                extra["duration"] = duration
            pending = self.pending_ctl
            base = pending[2] if pending and pending[1] > now() else self._room_position()
            pos = max(0.0, base + pos)
        elif as_pos(pos) is None:
            raise BridgeError("BAD_REQUEST", "跳转的位置不对")
        else:
            pos = self._to_room(pos)
        if not self._send_ctl("seek", min(duration or 1e7, pos), **extra):
            raise BridgeError("NOT_IN_ROOM", "连接已断开，未改变房间进度")

    def _send(self, msg):
        if self._in_room():
            return self.net.send(msg)
        self.sys("还没加入房间：按 Alt+j 或输入 /connect", "error")
        return False

    # ============================================================ mpv events
    async def _on_mpv(self, e):
        name = e.get("event")
        if name == "start-file":
            self._between_files = True
            self._review_source = None
        elif name == "property-change":
            await self._on_prop(e.get("name"), e.get("data"), e.get("old"))
        elif name == "seek":
            # On desktop all real UI seeks arrive via control.seek. mpv also
            # emits seek/restart while changing decoders or refilling cache.
            if getattr(self, "_desktop", False) or self._room_live():
                return
            if self._chase or self._hold is not None:
                await self._end_chase()
                self._changed()
            # a seek we did not ask for has started: hold drift correction until
            # it finishes, otherwise a sync message could undo the user's seek
            if self.own_seek is None or now() > self.own_seek.until:
                self.user_seeking = now()
                self.seek_revision = self.rs["rev"]
        elif name == "playback-restart":
            await self._on_restart()
        elif name == "end-file":
            await self._end_chase()
            await self._on_end_file(e)

    async def _on_prop(self, name, value, old):
        if name == "pause":
            exp, self.expect_pause = self.expect_pause, None
            if exp and exp[0] == bool(value) and now() < exp[1]:
                return
            if old is None or bool(old) == bool(value):
                return
            if not getattr(self, "_desktop", False):
                await self._user_pause(bool(value))
        elif name == "paused-for-cache":
            if value:
                if not old and self._desktop and self._on_current() and not self._between_files:
                    self._diagnostics.stalls += 1
                self.synced = False
            elif old and value is False and self._desktop and self._can_recover():
                await self._apply_desktop("recovered")
        elif name == "speed":
            exp, self.expect_speed = self.expect_speed, None
            if not isinstance(value, (int, float)):
                return
            if exp is not None and abs(exp - value) < 1e-6:
                return
            if self._hold is not None or self._on_current() and getattr(self, "_desktop", False):
                return
            # A manual speed change in standalone mpv cancels start alignment.
            self._trim_rate = None
            if self._chase and abs(value - self._chase.rate) > 1e-6:
                # A direct key binding or external mpv control chose a speed.
                self._chase.restore = value
                await self._end_chase()
                self._changed()
            self.user_speed = value / (SLOWDOWN_RATE if self.slowing else 1.0)
        elif name == "eof-reached":
            if value:
                await self._on_eof()
        elif name == "duration" and self._local_live() and self._on_current() and not self.rs.get("live"):
            self._reset_source_offset()
            if not self._between_files and not self.after_load:
                self._changed()
        elif name == "media-title":
            self._maybe_title()

    def can_jump_privately(self):
        return (self._desktop and not self._between_files and self.loading is None
                and (self._on_current() or self.private and self._chase is not None))

    async def stay_private(self):
        # Reuse personal viewing, including its reconnect and chase rules.
        # No room pause, seek, playlist operation or change of end preference.
        await self._on_private_open()
        self._set_ready(False)
        self._changed()

    def _finish_here(self):
        timer = getattr(self.bridge, "sleep_timer", None)
        return self._desktop and timer is not None and timer.for_entry(self.bridge.entry)

    async def _on_private_open(self):
        """The bridge opens something this user asked for. It is his own business
        until he shares it."""
        if self._countdown and self._countdown["by"] == self.my_name and self._in_room():
            self.net.send(dict(t="countdown", item=self.current, rev=self._launch_rev,
                               op="cancel", id=self._countdown["id"]))
        nitro = getattr(self, "_nitro", None)
        if nitro and nitro["count"] and self._on_current():
            self.net.send({"t": "nitro", "item": self.current, "round": nitro["round"],
                           "held": False, "rev": self.rs["rev"]})
        self._landing = None
        self.lookup.cancel_play()
        await self._end_chase()
        if self.loading is not None:
            self.loading = None
            await self.mpv.set("start", "none")     # was meant for the room's video
        self.after_load = False
        if self.loaded_item is not None and self.bridge.entry is not None:
            self._review_source = (self.loaded_item, self.bridge.entry)
        self.loaded_item = None
        self.synced = False
        self.private = True
        self.waiting = False
        self._follow_selection = False
        self.pending_untrusted = None
        self.user_seeking = self.pending_ctl = self.own_seek = None
        await self._set_slow(False)
        self._changed()

    async def _on_file_loaded(self, path, origin):
        self._between_files = False
        await self._end_chase()
        if origin is not None:
            self._clear_substitute()
            it = self._current_item()
            if (not self._desktop and it is not None and self._in_room()
                    and self._playing_item_matches(it, self._key_for_path(path))):
                # the very video the room is watching: that is joining in
                self.private = False
                self.loaded_item = it["id"]
                self.after_load = True
            elif self._in_room():
                self.sys(ALONE)
            return
        ld = self.loading
        if ld is not None and self.bridge.is_load(ld, path):
            if ld.get("substitute") and not same_target(path, self._substitute_path(self._current_item())):
                await self._room_load_failed("替代片源已改变")
                return
            self.loading = None
            await self.mpv.set("start", "none")
            self.loaded_item = ld["id"] if ld["id"] == self.current else None
            self.synced = False
            self.after_load = True
            self._maybe_title()
            return
        if self._was_issued(path) or self.bridge.is_substitute() is True:
            # a file we asked for earlier finished loading after the room had
            # already moved on: not a user action
            if ld is None:
                await self._ensure_loaded()
            return
        if ld is not None:
            self.loading = None
            await self.mpv.set("start", "none")
        await self._user_load(path)

    def _was_issued(self, path):
        t = now()
        self._issued = [(p, ts) for p, ts in self._issued if t - ts < 20]
        return any(same_target(path, p) for p, _ in self._issued)

    async def _on_end_file(self, e):
        if e.get("reason") == "error" and self.loading is not None and self.bridge.is_end_of(self.loading, e):
            await self._room_load_failed(e.get("file_error") or "未知错误")

    async def _room_load_failed(self, reason):
        failed, self.loading = self.loading, None
        await self.mpv.set("start", "none")
        if failed and failed["id"] == self.current and not self.private:
            if missing_extractor(failed.get("target"), failure=reason):
                reason = EXTRACTOR_HINT
            if failed.get("substitute"):
                self._clear_substitute()
                self.missing = self.current
                reason = "本机替代片源不可用，请重新选择"
            self._failed = {"id": self.current}
            self._changed()
            self.sys("房间影片加载失败（%s）" % reason, "error")

    async def _on_restart(self):
        seeking, self.user_seeking = self.user_seeking, None
        pos = await sample_position(self.mpv)
        if self.private and not self._chase:
            self._review_sample(pos)
            self._changed()
        if self.after_load:
            self.after_load = False
            await self._apply("load")
            return
        own, self.own_seek = self.own_seek, None
        if own and self._desktop:
            # time-pos can move to the requested PTS seconds before the first
            # frame arrives. Recheck an explicit seek once, never recursively.
            if own.recheck and pos is not None and self._can_recover():
                await self._apply_desktop("landed", pos)
            self._report_recovery(pos)
            return
        if own and now() < own.until:
            return
        # playback-restart is also sent after buffering and changing tracks.
        # Only an actual user seek on this revision can move everyone else.
        if seeking is None:
            self._report_recovery(pos)
            return
        if self.seek_revision != self.rs["rev"]:
            await self._apply("seek")
            return
        if not self._on_current() or self._room_live() or not self.synced or pos is None:
            return
        if abs(pos - self._expected()) < 0.5:
            return
        self._send_ctl("seek", self._to_room(pos))

    async def _on_eof(self):
        if self._spoilers:
            self._spoilers.sample(self)
        if not self._on_current() or self._room_live() or self.rs["paused"]:
            return
        if self.source_offset or self._substitute_path(self._current_item()):
            return  # the end of a different cut cannot finish the room
        if self._desktop:
            if self.owner:
                # Test14 servers serialize endings and use the owner's policy,
                # even when the owner is temporarily watching privately.
                self._report(await self.mpv.get("time-pos"))
                return
            if self.bridge.end_pref != "next":
                self._send_ctl("pause", self._room_position())
                return
        if self.cfg.bool("loop_single"):
            self._send_ctl("seek", 0.0)
            return
        idx = self._index_of(self.current)
        loop = self.cfg.bool("loop_playlist")
        if idx < len(self.items) - 1 or loop:
            self.net.send({"t": "pl_next", "from": self.current, "loop": loop, "autoplay": self._desktop})
        elif self._desktop:
            self._send_ctl("pause", self._room_position())

    def _maybe_title(self):
        it = self._current_item()
        if (not it or it.get("title") or it.get("kind") != "url" or self._between_files
                or self._substitute_path(it)
                or not self._on_current() or not same_target(self.m.get("path"), it.get("uri"))):
            return
        title = room_title(self.m.get("media-title"), it["uri"])
        # Demuxer metadata can be a path, a signed playback URL or an earlier
        # title reported while a different file is opening.
        if not title or title in it["uri"]:
            return
        self.net.send({"t": "pl_title", "id": it["id"], "title": title})

    # ------------------------------------------------------ user actions
    async def _user_pause(self, paused):
        if not self._on_current():
            return
        pos = await self.mpv.get("time-pos")
        pos = max(0.0, pos or 0.0)
        if paused:
            dur = self.m.get("duration")
            if self.m.get("eof-reached") or (isinstance(dur, (int, float)) and pos >= dur - 0.6):
                return      # keep-open pauses at the end of a file; not a user pause
            self._set_ready(False)
            self._send_ctl("pause", self._to_room(pos))
            return
        was_ready = self.ready
        self._set_ready(True)
        if not self.rs["paused"]:
            await self._apply("resume")
            return
        action = self.cfg.str("unpause_action").lower()
        # people still loading the current item count as not ready; people who
        # do not have the file at all do not block (same as Syncplay)
        waiting = [n for n, mm in self.members.items()
                   if n != self.my_name and not mm.get("ready")
                   and self.current in (mm.get("item"), mm.get("loading"))]
        if action == "always":
            ok = True
        elif action == "if_already_ready":
            ok = was_ready
        else:   # if_others_ready (Syncplay default): already ready, or everyone else is
            ok = was_ready or not waiting
        if ok:
            self._send_ctl("play", self._to_room(pos))
            return
        await self._set_pause(True)
        if waiting and action != "if_already_ready":
            self.sys("你已准备好，还在等：%s。再按一次播放就直接开始" % "、".join(waiting))
        else:
            self.sys("你已准备好。再按一次播放就开始")

    async def _user_load(self, path):
        self.lookup.cancel_play()
        self._clear_substitute()
        self.synced = False
        self.loaded_item = None
        if self.bridge.is_substitute() is True:
            self.private = True
            return
        if not path:
            return
        if not self._in_room():
            self.private = True         # also when it happens while reconnecting
            return
        self.private = False
        if not is_url(path):
            self.finder.note_path(path)
        item = self._item_for_path(path)
        share = not self._desktop and self.cfg.bool("share_opened_files")
        if item is not None and (share or item["id"] == self.current):
            self.loaded_item = item["id"]
            if item["id"] != self.current:
                self.net.send({"t": "pl_select", "id": item["id"]})
            else:
                self.after_load = True
            return
        if not share:
            self.private = True
            self.sys(ALONE)
            return
        # only this one: whatever else waits in mpv's own playlist stays private
        item = await self._make_item(path, with_duration=True)
        if item is not None:
            self._publish_item(item, True, entry=self.bridge.entry)

    async def _make_item(self, text, with_duration=False):
        text = text.strip().strip('"')
        if not text:
            return None
        if private_library.relay(text):
            raise BridgeError("FORBIDDEN", "片库地址仅限本机使用")
        if is_url(text):
            return {"kind": "url", "uri": normalize_url(text)}
        name = os.path.basename(text.rstrip("\\/"))
        if not name:
            return None
        it = {"kind": "file", "name": privacy_name(name, self.privacy)}
        if os.path.isfile(text):
            try:
                it["size"] = os.path.getsize(text)
            except OSError:
                pass
            self.finder.note_path(text)
            if self._episode_capable:
                from ..episode_match import episode_hint
                from ..local_video import long_local_path
                source = long_local_path(text)
                it.update(episode_hint(os.path.basename(source), self._series_tokens, folder=os.path.dirname(source)))
        if with_duration and isinstance(self.m.get("duration"), (int, float)):
            it["dur"] = round(self.m["duration"], 3)
        return it

    async def _share(self, item_id=None, play=True, queue_only=False, to=None, *, entry=None):
        """Put one personal entry, or what is playing right now, into the room."""
        if not self._in_room():
            raise BridgeError("REJECTED_BY_PLUGIN", "还没加入房间：按 Alt+j 或输入 /connect")
        if item_id is None and self.bridge.is_substitute() is True:
            raise BridgeError("FORBIDDEN", "替代片源仅供本机同看，不可直接分享")
        if item_id is not None:
            it = self.bridge.store.get(item_id)
            if it is None:
                raise BridgeError("BAD_REQUEST", "待播列表里没有这一项")
            if "_dav_key" in it:
                raise BridgeError("FORBIDDEN", "请从私有片库选择影片并确认分享占位名")
            item = await self._make_item(it["uri"] if it["kind"] == "url" else it["local_path"])
            title = room_title(public_item(it, self.privacy).get("title"), it.get("uri"))
            if title:
                item["title"] = title
        elif entry is not None:
            if self.loading is not None or self._between_files:
                raise BridgeError("STALE_MEDIA", "正在换片，请确认后重新分享")
            item = await self._make_item(self.bridge.share_source(entry), with_duration=True)
        elif self.m.get("path"):
            item = await self._make_item(self.m["path"], with_duration=True)
        else:
            raise BridgeError("BAD_REQUEST", "现在没有在放视频")
        return self._publish_item(item, play, queue_only, to, item_id=item_id, entry=entry,
                                  message="已分享到房间：%s")

    def _publish_item(self, item, play, queue_only=False, to=None, *, item_id=None, entry=None, message=None):
        """The private lookup never owns the bridge queue or survives a room change."""
        self._need_room()
        if play:
            self._require_control()
            self._play_link = None

        def publish(value):
            self._tell({"t": "pl_add", "items": [value], "select": play, "queue_only": queue_only, "to": to})
            if play:
                self._follow_selection = item_key(value)
            label = item_label(value)
            if message:
                self.sys(message % label)
            return {"label": label}

        if item["kind"] != "url" or not is_short_link(item["uri"]):
            return publish(item)

        session, current = self._room_session, self.current
        token = object()
        if play:
            self._play_link = token

        async def resolved(full):
            if self.bridge.plugins.get("sync") is not self:
                raise BridgeError("STALE_ROOM", "同步插件已停用，本次分享已取消")
            self._check_session({"room_session": session})
            if play:
                self._require_control()
                if self._play_link is not token or current != self.current:
                    raise BridgeError("STALE_MEDIA", "已选择其他影片，这次播放已取消")
                self._play_link = None
            if item_id is not None:
                row = self.bridge.store.get(item_id)
                if not row or row.get("uri") != item["uri"]:
                    raise BridgeError("STALE_MEDIA", "个人片单已更改，这次分享已取消")
            if entry is not None:
                self.bridge.share_source(entry)
            return publish(dict(item, uri=full))

        return self.bridge.defer_link(item["uri"], resolved, report=not self._desktop)

    async def _back(self):
        if not self._in_room() or self.current is None:
            self.sys("房间现在没有在放视频", "error")
            return
        await self._end_chase(joining=True)
        self.private = False
        self.waiting = False
        self.user_seeking = None
        self._follow_selection = False
        await self._ensure_loaded()

    # ===================================================== applying room state
    async def _align_start(self, cause, diff):
        """Smooth out one round trip between a local mpv key and its echo.

        The initiating player has already unpaused, while peers start only
        when the room's play message arrives. Large or ongoing drift stays
        with the user's normal correction settings.
        """
        t = now()
        if cause == "play":
            self._start_trim_until = t + 5.0
        elif cause != "sync" or self._trim_rate is None:
            return False
        rate = self.rs.get("rate", 1.0)
        if (t < self._start_trim_until and 0.045 < abs(diff) <= 0.7
                and not self.slowing and self.cfg.bool("slow_on_desync")
                and abs(self.user_speed - rate) < 0.001):
            limit = 0.08 * rate
            target = round(rate - max(-limit, min(limit, diff * 0.65)), 3)
            if self._trim_rate != target:
                self._trim_rate = self.expect_speed = target
                await self.mpv.set("speed", target)
            return True
        if self._trim_rate is not None:
            await self._set_slow(False)
        return False

    async def _ensure_loaded(self, confirmed_uri=None):
        item = self._current_item()
        if item is None or self.waiting or (self.private and self._desktop):
            return
        if self.loaded_item == item["id"]:
            return
        if self.loading is not None and self.loading["id"] == item["id"]:
            return
        if self.lookup.play is not None:
            return self.lookup.play
        self._failed = None
        self.missing = None
        self.pending_untrusted = None
        if self.loading is None and self._playing_item_matches(item, self._key_for_path(self.m.get("path"))):
            self.loaded_item = item["id"]
            self.synced = False
            self.private = False
            await self._apply("load")
            return
        substitute = self._substitute_path(item)
        if substitute:
            await self._load_room_target(item, substitute)
            return
        if item["kind"] == "url":
            uri = item["uri"]
            if confirmed_uri != uri and not self.bridge.trusted(uri):
                self.pending_untrusted = dict(item, confirmation=secrets.token_hex(12))
                await self._set_pause(True)
                self._changed()
                if not self._desktop:
                    self.sys("房间在放不在信任列表里的网站：%s 。输入 /trust 允许它（本次运行有效）" % host_of(uri), "error")
                return
            await self._load_room_target(item, uri)
            return
        return self.lookup.start(item, self._found_room_file, playback=True)

    async def _found_room_file(self, item, target, expired):
        if not target:
            self.missing = item["id"]
            self._suggest_episode(item)
            await self._set_pause(True)
            self.sys("查找文件超时，请检查媒体文件夹后重试" if expired else
                     "找不到文件：%s 。把它放进媒体文件夹（media_dirs）后输入 /rescan" % item_label(item), "error")
            return {"found": False}
        await self._load_room_target(item, target)
        return {"found": True}

    async def _load_room_target(self, item, target, *, recover_vid=None, force_software=False):
        self.missing = None
        self.pending_untrusted = None
        if missing_extractor(target):
            # Never resume the previous film on a failed room switch.
            self.bridge.cancel_open("房间换了视频")
            self.loaded_item = None
            self.synced = self.private = False
            self.loading = {"id": item["id"]}
            await self._set_pause(True)
            return await self._room_load_failed(EXTRACTOR_HINT)
        # A late join must open the player's live edge, never the room's
        # elapsed time. For an unclassified manifest let mpv probe first:
        # a fixed VOD will still be aligned by _apply on playback-restart.
        exp = self._expected()
        if exp > .5 and item["kind"] == "url" and (live_page(target) or probe_before_start(target)):
            # Even a current server can still have an elapsed movie clock
            # when the person who opened the channel has an older client.
            exp = 0
        await self._set_pause(self.rs["paused"])
        await self.mpv.set("start", ("%.3f" % exp) if exp > 0.5 else "none")
        self.loading = {"target": target, "id": item["id"], "deadline": now() + 120}
        substitute = same_target(target, self._substitute_path(item))
        if substitute:
            self.loading["substitute"] = True
        else:
            self._issued.append((target, now()))
        self.private = False
        self.bridge.cancel_open("房间换了视频")
        self.loaded_item = None
        self.synced = False
        try:
            options = ["vid=%d" % recover_vid] if recover_vid is not None else []
            if force_software:
                options.append("hwdec=no")
            if substitute:
                options.extend(private_library.options(self.bridge, target))
            await expose_variants(self.mpv, target, options)
            extra = (-1, ",".join(options)) if options else ()
            res = await self.mpv.command("loadfile", target, "replace", *extra)
            if isinstance(res, dict):
                self.loading["entry"] = res.get("playlist_entry_id")
                if recover_vid is not None and self._finish_here():
                    self.bridge.sleep_timer.media_changed(self.loading["entry"])
            if substitute:
                self.bridge.mark_substitute(self.loading.get("entry"), target)
        except MpvError as e:
            if substitute and e.reason == "timeout":
                self.bridge.mark_substitute(None, target)
            log.error("loadfile: %s", "substitute unavailable" if substitute else e.reason)
            await self._room_load_failed(e.reason)

    async def _live_edge(self):
        item = self._current_item()
        if (not self._on_current() or not self._room_live() or not item or item["kind"] != "url"
                or self._between_files or self.pending_untrusted or self.bridge.loading
                or not same_target(item["uri"], await self.bridge.live_source())):
            raise BridgeError("STALE_MEDIA", "当前直播已变更，请重新加入同看")
        self.pending_ctl = self.own_seek = self.user_seeking = None
        await self._load_room_target(item, item["uri"])
        if self.loading is None:
            raise BridgeError("LOAD_FAILED", "直播重新连接失败，请稍后重试")
        self._changed()

    async def _apply_live(self, cause):
        # Only transport controls are shared. Each demuxer chooses its own
        # live edge. Keep the room paused across late joins and reconnects.
        self._reset_source_offset()
        if self._between_files:
            return
        if not self.bridge.live_window.live:
            await self.bridge._mark_live()
            self.bridge._push_playback()
        self.own_seek = self.user_seeking = None
        self._trim_rate = None
        self.slowing = False
        self.user_speed = 1.0
        target = 1.0 if self.rs["paused"] else self.bridge.live_window.trim_rate
        if abs((self.m.get("speed") or 1) - target) > .001:
            self.expect_speed = target
            await self.mpv.set("file-local-options/speed", target)
        if (not self.rs["paused"] and self.m.get("pause") and self.bridge.live_window.stale()
                and cause in ("play", "snapshot", "load", "resume") and not self.after_load):
            await self._live_edge()
            return
        if self.rs["paused"] or not self.m.get("eof-reached"):
            await self._set_pause(self.rs["paused"], verify=cause in ("load", "resume", "snapshot"))
        self.synced = not (self.m.get("paused-for-cache") or self.m.get("eof-reached")
                           or self.bridge.seek_stalled is True or self.after_load)
        if cause == "recovered":
            self._report_recovery(self.bridge.pos)

    def _can_recover(self):
        # A local cache event must not replay a stale clock, override a pending
        # control, or pull a private viewer into the room.
        t = now()
        return (self._on_current() and not self._between_files and not self.after_load
                and self._room_clock_at is not None and t - self._room_clock_at <= 5
                and not (self.pending_ctl and t < self.pending_ctl[1]))

    def _closing_gap(self, cause, pos, gap):
        # A slow fetch can land exactly at the requested PTS, yet be more
        # than 3 s behind the moving clock. Another seek would repeat the
        # wait indefinitely. A buffering restart can already have consumed
        # own_seek before our seek actually lands, so check the PTS here.
        landing = self._landing
        if not landing:
            return False
        t = now()
        elapsed = t - landing.checked_at
        if (cause not in ("sync", "recovered") or landing.revision != self.rs["rev"]
                or gap < .20 or self.rs["paused"]):
            self._landing = None
            return False
        if not landing.gap:
            # Only trust a delayed arrival at our actual target. An adapter
            # that ignored the seek should still receive another correction.
            if pos < landing.target - .75 or gap > elapsed * self.rs.get("rate", 1.0) + 1:
                self._landing = None
                return False
            self._landing = landing._replace(checked_at=t, gap=gap)
        elif gap > landing.gap + .4 or elapsed >= 4:
            # A second stall or stalled trim must not pin a decoder here.
            if gap > landing.gap - .1:
                self._landing = None
                return False
            self._landing = landing._replace(checked_at=t, gap=gap)
        return True

    async def _apply_desktop(self, cause, pos=None):
        if self._room_live():
            await self._apply_live(cause)
            return
        # Pause is an explicit mpv property, independent of paused-for-cache.
        # A decoder waiting for bytes may have no time-pos yet.
        # A cut may omit the studio logo or the credits. Wait locally at
        # that boundary instead of repeatedly playing and seeking back.
        paused = self.rs["paused"] or self._outside_cut()
        if paused or not self.m.get("eof-reached"):
            await self._set_pause(paused, verify=cause in ("load", "resume", "snapshot"))
        buffering = self.m.get("paused-for-cache") or self.bridge.seek_stalled is True
        pending = self.own_seek and now() < self.own_seek.until
        if buffering:
            self.synced = False
        if cause == "nitro" and (buffering or pending) and not (self._nitro and self._nitro["active"]):
            await self._set_slow(False)
        if cause == "seek" and (buffering or pending):
            # The requested range may already be cached. The old range must
            # never hold the latest explicit seek hostage.
            self.synced = False
            await self._seek(self._desktop_target(), recheck=True)
            return
        if buffering or pending:
            return
        if cause in ("sync", "recovered") and (self.after_load or self.bridge._quality.active is not None):
            return  # don't flush the decoder while it switches tracks
        if pos is None:
            pos = await sample_position(self.mpv)
        if pos is None:
            if cause == "seek":
                self.synced = False
                await self._seek(self._desktop_target(), recheck=True)
            return
        exp = self._desktop_target()
        rate = self.rs.get("rate", 1.0)
        diff = exp - pos
        align = cause in ("seek", "snapshot", "load", "resume", "play", "pause") or paused
        threshold = 0.15 if align else 1.0 if cause == "landed" else 3.0
        closing = self._closing_gap(cause, pos, diff)
        jump = abs(diff) > threshold and (paused or not closing)
        # Drift correction is local. Never write this temporary speed into
        # the personal rate or report it to peers.
        target = rate if jump or paused or abs(diff) <= 0.20 else rate + max(-0.12, min(0.25, diff / 3))
        target = round(max(0.25, target), 3)
        # A cooperative hold is also temporary. Leaving the room, losing
        # the socket or opening a private item must restore the base speed.
        nitro = getattr(self, "_nitro", None)
        self.user_speed = nitro["base"] if nitro and nitro["active"] else rate
        self._trim_rate = target if target != self.user_speed else None
        if abs((self.m.get("speed") or 1) - target) > 0.001:
            self.expect_speed = target
            if await self.mpv.set("speed", target) and target != rate:
                self._diagnostics.trims += 1
        if jump:
            self.synced = False
            issued = now()
            if await self._seek(exp, recheck=cause == "seek"):
                if cause in ("sync", "landed", "recovered"):
                    self._diagnostics.jumps += 1
                if not paused and cause != "seek":
                    self._landing = Landing(self.rs["rev"], exp, issued)
        elif cause == "recovered":
            self._report_recovery(pos)

    def _outside_cut(self):
        if not self.source_offset and not self._substitute:
            return False
        local = self._projected()
        duration = as_pos(self.m.get("duration"))
        return local < 0.0 or bool(duration and local >= duration)

    def _desktop_target(self):
        exp = self._expected()
        duration = as_pos(self.m.get("duration"))
        if duration and (self.source_offset or self._substitute):
            return min(max(0.0, duration - .001), exp)
        return min(duration, exp) if duration else exp

    async def _apply(self, cause):
        if not self._on_current():
            return
        await self._stop_private_loop()
        if self._room_live():
            await self._apply_live(cause)
            return
        if getattr(self, "_desktop", False):
            if (self.rs.get("ended") or cause == "seek" and self.rs.get("by") is None
                    and self.rs["pos"] == 0) and self._finish_here():
                await self.stay_private()
                return
            await self._apply_desktop(cause)
            return
        if self.user_seeking is not None and now() - self.user_seeking < 5.0:
            return
        pos = await self.mpv.get("time-pos")
        if pos is None:
            return
        exp = self._expected()
        if cause in ("snapshot", "load", "resume", "rate") and self._trim_rate is not None:
            await self._set_slow(False)
        if cause == "seek":
            await self._set_slow(False)
            self.synced = False
        if self.rs["paused"]:
            await self._set_slow(False)
            if not self.m.get("pause"):
                await self._set_pause(True)
            # after an explicit pause/seek everyone lines up on the same frame
            # Two peers can sit on opposite sides of the clock. Tighter
            # alignment only on the explicit pause, never on steady heartbeats.
            thr = {"sync": 1.0, "pause": 0.06, "seek": 0.15}.get(cause, 0.3)
            if abs(pos - exp) > thr:
                await self._seek(exp)
            return
        if self.m.get("pause") and not self.m.get("eof-reached"):
            await self._set_pause(False)
        diff = pos - exp
        if await self._align_start(cause, diff):
            return
        if cause in ("seek", "snapshot", "load", "resume") or not self.synced:
            if abs(diff) > (0.15 if cause == "seek" else 0.3 if cause == "load" else 1.0):
                await self._seek(exp)
                return
            if not self.synced or cause != "sync":
                return
        ref = self.rs.get("ref")
        who = ref if ref and ref != self.my_name else "其他人"
        cfg = self.cfg
        if diff > cfg.float("rewind_threshold") and cfg.bool("rewind_on_desync"):
            await self._set_slow(False)
            await self._seek(exp)
            self.notify("比 %s 快了 %.1f 秒，已回退" % (who, diff))
            return
        if diff < -cfg.float("fastforward_threshold") and cfg.bool("fastforward_on_desync"):
            await self._set_slow(False)
            await self._seek(exp + FASTFORWARD_EXTRA)
            self.notify("落后 %.1f 秒，已快进" % -diff)
            return
        if cfg.bool("slow_on_desync"):
            if diff > cfg.float("slowdown_threshold") and not self.slowing:
                await self._set_slow(True)
                self.notify("比 %s 快了 %.1f 秒，暂时放慢" % (who, diff))
            elif self.slowing and diff < SLOWDOWN_RESET:
                await self._set_slow(False)
        elif self.slowing:
            await self._set_slow(False)

    # ======================================================= server messages
    async def _on_server(self, msg):
        t = msg.get("t")
        if t == "bye":
            self._ended = "房间已关闭"
            self._entered_room(BridgeError("ROOM_CLOSED", self._ended))
            await self._disconnect(quiet=True)
            self.sys(self._ended)
        elif t == "joined":
            if msg.get("name") and msg["name"] != self.my_name:
                self.sys("名字 %s 已被占用，你现在叫 %s" % (self.my_name, msg["name"]))
            self.my_name = msg.get("name", self.my_name)
            self.room_name = msg.get("room", self.room_name)
            self.joined = True
        elif t == "room":
            await self._on_snapshot(msg)
        elif t == "ballot" and self._ballot and self._in_room():
            state = read_ballot(msg.get("ballot"))
            if state:
                self._ballot = state
        elif t == "spire" and self._spire and self._in_room():
            state = read_spire(msg.get("spire"))
            if state:
                self._spire = state
        elif t in ("laser", "dub") and self._in_room():
            self._receive_gesture(msg)
        elif t == "countdown" and self._in_room():
            self._receive_countdown(msg)
        elif t == "party" and self._in_room():
            self._receive_party(msg)
        elif t == "auto_wait" and self._in_room():
            self._receive_wait(msg)
        elif t == "pulse" and self._in_room():
            self._receive_pulse(msg)
        elif t == "spotlight" and self._spotlight is not None and self._in_room():
            state = spotlight.read_state(msg.get("spotlight"))
            if state:
                if state["round"] != self._spotlight.get("round"):
                    self._light_signals.reset()
                self._spotlight = state
        elif t == "spotlight_signal" and self._spotlight and self._in_room():
            event = spotlight.read_event(msg.get("signal"), self._spotlight)
            if event:
                self.ctx.emit_plugin_event("spotlight_signal", dict(event, room_session=self._room_session))
        elif t == "coop" and self._coop is not None and self._in_room():
            state = coop_map.read_state(msg.get("coop"))
            if state:
                if state["round"] != self._coop.get("round"):
                    self._coop_signals.reset()
                self._coop = state
                if self._journal:
                    self._journal.social(self, t, state)
        elif t == "coop_signal" and self._coop and self._in_room() and self._coop["phase"] in coop_map.ACTIVE:
            event = map_signals.read_event(msg.get("signal"), self._coop["layers"], self._coop["round"])
            if event and any(p["seat"] == event["seat"] for p in self._coop["seats"]):
                self.ctx.emit_plugin_event("coop_signal", dict(event, room_session=self._room_session))
        elif t in ("afterglow", "chain") and self._in_room() and getattr(self, "_" + t, None) is not None:
            state = social.read_state(t, msg.get(t))
            if state:
                setattr(self, "_" + t, state)
                if self._journal:
                    self._journal.social(self, t, state)
                self._changed()
        elif t == "trash":
            self._set_trash([it for it in msg.get("items", []) if isinstance(it, dict)])
            self._changed()
        elif t == "state":
            if clock_stamp(msg) is None or msg["rev"] < self.rs["rev"]:
                return
            self._take_state(msg)
            if self.pending_ctl and self.rs["rev"] > self.pending_ctl[0]:
                self.pending_ctl = None
            by, cause = msg.get("by"), msg.get("cause")
            if by and by != self.my_name:
                if cause == "rate":
                    self.notify("%s 将房间倍速改为 %g×" % (by, self.rs["rate"]))
                elif cause == "pause":
                    self.notify("%s 暂停了直播" % by if self._room_live() else
                                "%s 暂停了（%s）" % (by, fmt_time(self.rs["pos"])))
                elif cause == "play":
                    self.notify("%s 继续播放" % by)
                elif cause == "seek":
                    self.notify("%s 跳转到 %s" % (by, fmt_time(self.rs["pos"])))
            if cause == "play":
                # Also handle older servers that do not tag playlist entries.
                item = self._current_item()
                if item and not item.get("played"):
                    item["played"] = True
                    self._list_changed()
            await self._apply(cause)
            if self._chase and cause in ("pause", "play", "seek", "rate"):
                await self._replan_chase()
            self._changed()
        elif t == "sync":
            if clock_stamp(msg) is None or msg["rev"] < self.rs["rev"]:
                return
            rev = msg["rev"]
            pend = self.pending_ctl
            if pend and rev <= pend[0] and now() < pend[1]:
                return      # our own change is still on its way to the server
            self.pending_ctl = None
            self._take_state(msg)
            lags = msg.get("lags")
            self.lags = lags if not self._room_live() and isinstance(lags, dict) else {}
            await self._apply("sync")
        elif t == "playlist":
            await self._on_playlist(msg)
        elif t == "members":
            self._on_members(msg)
        elif t == "spoiler" and self._spoilers and self._in_room():
            self._spoilers.receive(self, msg)
        elif t == "chat":
            if spoiler.reserved(msg.get("text")):
                return
            sender = msg.get("from", "?")
            kind = "me" if sender == self.my_name else "chat"
            entry = {"kind": kind, "from": sender, "text": msg.get("text", "")}
            if self._osd_chat:
                self.lua("chat", entry)
            self._chat_entry(kind, sender, entry["text"])
            await self.bridge.emit("notice", entry)
        elif t == "error":
            if msg.get("code") == "stale_seek":
                # Rejected undos have no new revision to acknowledge them.
                self.pending_ctl = None
            self.sys("服务器：%s" % msg.get("text", msg.get("code")), "error")

    async def _stop_removed(self, old):
        """Stop only the room's own selection, never a separate personal open."""
        ld = self.loading
        if ld is not None and ld["id"] != old:
            return
        replay = self._review_source == (old, self.bridge.entry)
        self._review_source = None
        if self.bridge.loading is not None or self.waiting:
            return
        if ld is None and (self._between_files or self.loaded_item != old and not replay):
            return
        self.loading = self.loaded_item = None
        self.after_load = self._between_files = False
        self.private = False
        if ld is not None:
            await self.mpv.set("start", "none")
        await self.bridge.stop_removed(ld)

    async def _on_snapshot(self, msg):
        self._landing = None
        self.lookup.disconnect()
        await self._forget_calibration()
        self.joined = True
        previous_session = getattr(self, "_room_session", None)
        self._room_session = secrets.token_hex(12)
        self._room_features(msg)
        self._ballot = read_ballot(msg.get("ballot")) if self._desktop else None
        self._spire = read_spire(msg.get("spire")) if self._desktop else None
        self._coop_signals.reset()
        self._coop = coop_map.read_state(msg.get("coop")) if self._desktop else None
        self._light_signals.reset()
        self._spotlight = spotlight.read_state(msg.get("spotlight")) if self._desktop else None
        if self._desktop and msg.get("spotlight") is True:
            self._spotlight = {}
        if self._desktop and msg.get("coop") is True:
            self._coop = {}  # large snapshot: wait for its immediately following activity frame
        self._afterglow = social.initial("afterglow", msg) if self._desktop else None
        self._chain = social.initial("chain", msg) if self._desktop else None
        self.seek_undo = msg.get("seek_undo") is True
        self._start_hall(msg)
        again, self.entered = self.entered, True
        if again and self._diagnostics.retrying:
            self._diagnostics.reconnects += 1
            self._diagnostics.retrying = False
        else:
            self._diagnostics = SyncDiagnostics()
        before = self.current
        previous = self._current_item()
        self.room_name = msg.get("room", self.room_name)
        self.owner = msg.get("owner")
        self._owner_reconnecting = msg.get("owner_reconnecting") is True
        self.control_mode = msg.get("control_mode", "free")
        if self._room_trash:
            self._set_trash([])
        self._set_members(msg.get("members"))
        self.items = [it for it in msg.get("items") or [] if isinstance(it, dict)]
        self.current = msg.get("current")
        selected = self._current_item()
        if again:
            # Requests from an old connection must not cause a new selection
            # to opt a waiting or private viewer into room playback.
            self._follow_selection = False
        if again and (before != self.current or not selected or not previous
                      or item_key(previous) != item_key(selected)
                      or previous.get("size") != selected.get("size")):
            # After a server restart the same numeric id can refer to another
            # film. Never bind an old playback session to a new public item.
            if (before is not None and selected and not self.private
                    and self.loaded_item == before and self._finish_here()):
                await self.stay_private()
            if before is not None and self.current is None:
                await self._stop_removed(before)
                if self._desktop and not self.private:
                    self.waiting = True
            if self.loading is not None:
                await self.mpv.set("start", "none")
            self._review_source = None
            self.loaded_item = self.loading = self.missing = self.pending_untrusted = None
            self.synced = self.after_load = False
            self._failed = None
            await self._set_slow(False)
        if self._desktop and (not again or self.waiting):
            # Joining the lobby is not permission to replace what is playing.
            if not again:
                self.waiting = not self.private
            if self.waiting and self.follow_pref == "always":
                self.waiting = self.private = False
            else:
                self.private = bool(self.current is not None or not self.waiting)
        self.pending_ctl = self.user_seeking = self.own_seek = None
        self._take_state(msg.get("state") or {})
        self.sys("已加入房间「%s」（%d 人）：%s" % (self.room_name, len(self.members), "、".join(self.members)))
        if self.ready or self.cfg.bool("ready_at_start"):
            self.ready = True
            self.net.send({"t": "ready", "ready": True})
        self.lua("state", {"connected": True, "room": self.room_name, "name": self.my_name})
        self._list_changed()
        self._changed()
        self._entered_room()
        if again and self._journal:
            self._journal.reconnect(self, previous_session)
        elif self._journal:
            self._journal.reunion.arrived()
        if self.current is None:
            return
        if self.private and (self._desktop or (again and self.current == before)):
            return                      # a short disconnect does not pull him away
        if self.loaded_item == self.current:
            await self._apply("snapshot")
        else:
            self.loaded_item = None
            self.private = False
            await self._ensure_loaded()

    async def _on_playlist(self, msg):
        old = self.current
        previous = self._current_item()
        before = self.items
        played = {it["id"] for it in self.items if it.get("played") and "id" in it}
        self.items = [it for it in msg.get("items") or [] if isinstance(it, dict)]
        for item in self.items:
            if item.get("id") in played:
                item["played"] = True
        self.current = msg.get("current")
        by, cause = msg.get("by"), msg.get("cause")
        changed = None
        if cause == "title" and len(before) == len(self.items):
            changed = next((b for a, b in zip(before, self.items)
                            if a.get("id") == b.get("id") and not a.get("title") and b.get("title")
                            and b.get("kind") == "url"), None)
        if changed:
            self._list_changed(changed)
        else:
            self._list_changed()
        if cause == "add" and by == self.my_name and getattr(self.bridge, "_titles", None):
            self.bridge._titles.accepted(self)
        selected = self._current_item()
        follow = (by == self.my_name and selected and self._follow_selection
                  and self._follow_selection in (self.current, item_key(selected)))
        if by == self.my_name and cause in ("add", "select", "next", "prev"):
            self._follow_selection = False
        replaced = (old is not None and self.current == old and previous and selected
                    and (item_key(previous) != item_key(selected) or previous.get("size") != selected.get("size")
                         or previous.get("kind") == "file" and self._episode_key(previous) != self._episode_key(selected)))
        if self.current != old or replaced:
            self._rest = self._bingo = self._countdown = None
            if self._spoilers:
                self._spoilers = spoiler.Inbox()
            if old is not None and self.loaded_item == old and not self.private:
                await self._clear_shield()
            self._landing = None
            self._clear_substitute()
            self.lookup.cancel_play()
            removed = old is not None and (self.current is None or cause in ("remove", "clear"))
            # _stop_removed still needs the pending load to identify its entry.
            if not removed and self.loading and (replaced or self.loading.get("substitute")):
                self.loading = None
                await self.mpv.set("start", "none")
            if (not removed and not follow and not self.private and old is not None
                    and self.loaded_item == old and self._finish_here()):
                # The server or a friend can advance before our last frame.
                # Finish locally; a manual selection or removal still wins.
                await self.stay_private()
            if removed and self.private and not self._chase and self._review_source != (old, self.bridge.entry):
                self._review = None  # preserve a long press on an unrelated private film
            else:
                await self._end_chase("房间已换片，已停止追赶")
            self.pending_ctl = self.user_seeking = self.own_seek = None
            self._room_clock_at = None
            self.missing = self.pending_untrusted = self._failed = None
            # the server resets the play state on every switch; mirror it now so
            # the new file is not started from the old position
            self.rs.update(paused=True, ended=False, pos=0.0, at_local=now(),
                           live=bool(selected and live_page(selected.get("uri"))))
            self.synced = False
            await self._set_slow(False)
            if removed:
                self._play_link = None
                if self._follow_selection == old:
                    self._follow_selection = False
                await self._stop_removed(old)
            self._review_source = None
            if self.loaded_item != self.current or replaced:
                self.loaded_item = None
            if self._desktop and self.waiting and selected and self.follow_pref == "ready" and self.ready:
                follow = True
            self.ready = False
            if self.cfg.bool("ready_at_start"):
                self._set_ready(True)
            it = self._current_item()
            if removed:
                # Old servers select a neighbour on removal. Wait for an
                # explicit room.back instead of loading it automatically.
                if not self.private or self.waiting:
                    self.waiting, self.private = self._desktop or it is not None, False
                self.notify("当前影片已移入房间回收站" if self.items else "共享播放列表空了")
                self._changed()
                return
            if it is None:
                self.notify("共享播放列表空了")
            elif by and by != self.my_name:
                self.notify("%s 切换到：%s" % (by, item_label(it)))
            # Choosing "自己看" in the desktop window lasts until an explicit
            # share / selection or a return to the room, even if a friend changes film.
            if self._desktop and it is None and (not self.private or self.waiting):
                self.waiting, self.private = True, False
            elif self._desktop and self.waiting and not follow:
                self.private = self.follow_pref != "always"
            if follow or not (self._desktop and self.private):
                if it is not None:
                    self.waiting = False
                if follow:
                    await self._end_chase(joining=True)
                    if cause == "add":
                        private_library.take_selection(self, selected)
                self.private = False
                await self._ensure_loaded()
        elif follow and self.private:
            await self._back()
        elif cause == "add" and by and by != self.my_name:
            self.notify("%s 往共享播放列表加了内容（共 %d 项）" % (by, len(self.items)))
        self._changed()

    def _on_members(self, msg):
        self.owner = msg.get("owner")
        self._owner_reconnecting = msg.get("owner_reconnecting") is True
        self.control_mode = msg.get("control_mode", "free")
        if not self._can_control():
            # A control sent just before the owner revoked our permission
            # can be denied without a newer revision. Resume the clock now.
            self.pending_ctl = None
        ev = msg.get("event") or {}
        kind, name = ev.get("kind"), ev.get("name")
        self._set_members(msg.get("members"))
        self._take_nitro(msg.get("nitro"))
        self._changed()
        if not name or name == self.my_name:
            return
        if kind == "join":
            self.notify("%s 加入了房间" % name)
            if self._journal:
                self._journal.reunion.arrived()
        elif kind == "leave":
            self.notify("%s 离开了房间" % name)
            if not self._desktop and self.cfg.bool("pause_on_leave") and not self.rs["paused"] and self._on_current():
                self._send_ctl("pause", self._room_position())
        elif kind == "ready":
            self.notify("%s %s" % (name, "准备好了" if ev.get("ready") else "取消了准备"))

    async def _on_net_status(self, kind, text):
        if kind == "connected":
            self._was_connected = True
            self.sys("已连接 %s%s" % (self.server_label, ("：" + text) if text else ""))
        elif kind == "disconnected":
            await self._clear_shield()
            if getattr(self, "_relay", None) and not self._relay.host:
                self._relay.status = "connecting"
            self._room_features({})
            self._diagnostics.retrying = getattr(self, "entered", False)
            self._landing = None
            self.lookup.disconnect()
            await self._forget_calibration()
            await self._end_chase("连接断开，已停止追赶")
            await self._set_slow(False)
            self.pending_ctl = self.user_seeking = self.own_seek = None
            self._room_clock_at = None
            self.joined = False
            self._ballot = None
            self._spire = None
            self._coop = None
            self._spotlight = None
            self._afterglow = self._chain = None
            self._reset_hall(reconnect=True)
            self.lua("state", {"connected": False})
            if self._was_connected:
                self._was_connected = False
                self.sys("和服务器断开了，正在重连…（%s）" % text, "error")
            else:
                log.info("connect failed: %s", text)
        elif kind in ("auth_failed", "ipv6_denied"):
            self.last_error = "连接失败：%s" % text
            self.sys("连接失败：%s" % text, "error")
            if self._entering:
                code = "IPV6_DENIED" if kind == "ipv6_denied" else "AUTH_FAILED"
                await self._enter_failed(BridgeError(code, self.last_error))
            else:
                await self._disconnect(quiet=True)
        self._changed()

    # ================================================================== tick
    async def _on_tick(self):
        if self._entering and now() > self._entering[1]:
            if getattr(self, "_relay", None):
                self._relay_failed = True
                await self._enter_failed(BridgeError("RELAY_FAILED", "中继连接超时，请核对节点、邀请和房主状态"))
            else:
                await self._enter_failed(BridgeError("ROOM_TIMEOUT", "连接超时，请检查房间地址、端口和 TCP 转发设置"))
        if not self._in_room():
            return
        if self.loading is not None and now() > self.loading["deadline"]:
            await self._room_load_failed("加载超时")
        await self._expire_nitro()
        # tick.1s always follows the bridge sample on the same serial queue.
        # Use its timestamp, not the time after history and quality checks.
        sampled_at = self.bridge.tick_sample_at
        pos = self.bridge.pos
        if isinstance(pos, (int, float)):
            pos = max(0.0, float(pos))
        else:
            pos = None
        if self.private and not self._chase:
            self._review_sample(pos)
            self._changed()
        if self._spoilers:
            self._spoilers.sample(self)
        self._report(pos, sampled_at)

    def _report_recovery(self, pos):
        # A full tick plus the server's member broadcast can lag the actual
        # recovery by >1s. Only send a transition after a reported stall.
        if (self._reported_stall is None or pos is None or self.own_seek is not None
                or self.m.get("paused-for-cache") or self.bridge.seek_stalled is True
                or self.m.get("eof-reached") or not self._can_recover()):
            return
        if self._reported_stall == (self._room_session, self.current, self.bridge.entry):
            self._report(pos)

    def _report(self, pos, sampled_at=None):
        item = self._current_item()
        substitute = self._substitute_path(item)
        on_cur = bool(item and self._on_current() and not self._between_files and not self.waiting
                      and not self._missing_now() and self.pending_untrusted is None)
        if on_cur and self._desktop and self.bridge.is_substitute() is True and not same_target(
                self.m.get("path"), substitute):
            on_cur = False
        live = on_cur and self._room_live()
        buffering = on_cur and (bool(self.m.get("paused-for-cache")) or self.bridge.seek_stalled is True)
        self._reported_stall = (self._room_session, self.current, self.bridge.entry) if buffering and self._desktop else None
        if buffering:
            self.synced = False
        elif on_cur and not self.synced and pos is not None and not self.after_load:
            if live or abs(pos - self._expected()) < 1.0:
                self.synced = True
        f = None
        ended = False
        review = {}
        if (on_cur and self._shield_capable and self.bridge.shield.active is True
                and self.bridge.shield.entry == self.bridge.entry):
            review["shield"] = True
        if (self._presence_capable and self.private and not self._chase and not self.waiting
                and self.current is not None and self._review_source == (self.current, self.bridge.entry)
                and as_pos(pos) is not None and self._same_video()):
            # One coarse difference for the same room film, never a private position.
            review["lag_s"] = max(-86400, min(86400, round(self._projected() - pos)))
        # During a slow room.back mpv still exposes the previous *private*
        # path until file-loaded. Never build reports from the local path.
        if not on_cur:
            pos = None
        else:
            f = {"name": report_label(item)}
            if not live and not substitute and isinstance(self.m.get("file-size"), int):
                f["size"] = self.m["file-size"]
            if not live and not substitute and isinstance(self.m.get("duration"), (int, float)):
                f["dur"] = self.m["duration"]
            if not live and (substitute or self.source_offset):
                pos = None if pos is None or self._outside_cut() else self._to_room(pos)
            # The publisher's DAV file sets the room timeline. A friend's alternate
            # cut never ends it. Only report the final time, not private metadata.
            if (substitute and not live and self._desktop and self._substitute is getattr(self, "_dav_origin", None)
                    and not self.rs["paused"] and not buffering and not self.pending_ctl):
                duration = as_pos(self.m.get("duration"))
                if duration and self._room_position() >= duration:
                    pos, ended = duration, True
            if self._desktop and not live and not substitute:
                if self.source_offset:
                    # The owner of the original cut still drives auto-next,
                    # even if their local credits end before/after the room's.
                    duration = as_pos(f.get("dur"))
                    if (self.owner == self.my_name and duration and not self.rs["paused"]
                            and self._room_position() >= duration and not buffering
                            and not (self.pending_ctl and now() < self.pending_ctl[1])):
                        pos, ended = duration, True
                else:
                    ended = bool(self.m.get("eof-reached"))
        at = self.net.server_now()
        if pos is not None and at is not None and sampled_at is not None:
            at -= max(0, now() - sampled_at)
        self.net.send({
            "t": "report", "rev": self.rs["rev"], "pos": None if live else pos, **review,
            **({"live_offset": self.bridge.live_window.opening_offset}
               if live and self._local_live() and self.bridge.live_window.opening_offset else {}),
            "live": live, "ended": ended,
            "auto_next": self.bridge.end_pref == "next",
            "repeat": "single" if self.cfg.bool("loop_single") else "all" if self.cfg.bool("loop_playlist") else None,
            "view": "waiting" if self.waiting else "catching_up" if self._chase else "away" if self.private else None,
            "paused": not on_cur or bool(self.m.get("pause")) or bool(self.m.get("eof-reached")),
            "buffering": buffering,
            "synced": bool(self.synced and on_cur and pos is not None
                           and self.user_seeking is None
                           and not (self.own_seek and now() < self.own_seek.until)
                           and not (self.pending_ctl and now() < self.pending_ctl[1])),
            "item": self.current if on_cur else None,
            "loading": self.current if self.lookup.play is not None else self.loading["id"] if self.loading else None,
            "missing": self.current if self._missing_now() else None,
            "file": f, "noslow": self.cfg.bool("dont_slow_down_with_me"), "at": at,
        })

    # ======================================================= connect / leave
    async def _connect(self, server=None, password=None, tls=None, *, relay=None):
        host, port = parse_hostport(server or self.cfg.str("server"), DEFAULT_PORT)
        if not host:
            self.sys("还没设置服务器：在 yiqikan.conf 里填 server=地址:端口，"
                     "或输入 /connect 地址:端口，或输入 /server start 自己开一个", "error")
            return
        await self._disconnect(quiet=True)
        self._conn_args = (server, password, tls)
        self._relay = relay
        if password is None:
            password = self.cfg.str("password")
        post = self.ctx.post
        incoming = RateLimit(100, 80)
        gestures = RateLimit(120, 40)

        def receive(msg):
            if msg.get("t") == "art":
                if net is self.net and self._has_hall() and self._room_art:
                    self._room_art.receive(msg.get("art"), msg.get("png"))
            elif msg.get("t") == "act":
                # Keep transient events ordered with joins/seeks, but never
                # build a playback backlog or replay a previous TCP session.
                t = now()
                if self.bridge.queue.qsize() < 32 and incoming.allow(t):
                    post(self._receive_act, net.writer, msg, t)
            elif msg.get("t") in ("spotlight_signal", "coop_signal", "pulse", "laser", "dub"):
                t = now()
                if self.bridge.queue.qsize() < 32 and gestures.allow(t):
                    post(self._from_socket, net, net.writer, msg, t)
            else:
                post(self._from_socket, net, net.writer, msg)

        net = NetClient(host, port, self.my_name, self.room_name, password, self.sid,
                        on_message=receive,
                        on_status=lambda k, t: post(self._from_net, net, self._on_net_status, k, t), tls=tls)
        if relay is not None and not relay.host:
            net.relay = relay
        net.hall = self._hall_enabled()
        net.nitro = self._desktop
        net.ballot = self._desktop
        net.spire = self._desktop
        net.coop = self._desktop
        net.spotlight = self._desktop
        net.interactions = net.pulse = net.presence = net.episode_match = net.shield = self._desktop
        net.afterglow = net.chain = net.spoiler = net.party = net.countdown = self._desktop
        # Keyboard/Lua connections do not pass through desktop plugin.call.
        self.bridge.auto_next.cancel()
        self.net = net
        self.private = bool(self.m.get("path"))     # what is open already is his own
        self.server_label = ("[%s]:%d" if ":" in host else "%s:%d") % (host, port)
        if relay is not None:
            self.server_label = "自建中继"
        self.net_task = asyncio.ensure_future(self.net.run())
        self.sys("正在连接 %s …" % self.server_label)
        # the room decides what comes next, not mpv's own playlist
        await self.bridge.hold_open("sync", "always")

    async def _from_net(self, net, fn, *args):
        if net is self.net:             # not a leftover of an earlier connection
            await fn(*args)
            self._changed()

    async def _from_socket(self, net, writer, msg, received_at=None):
        # A blocked local decoder can delay bridge callbacks even on the
        # same TCP stream. Drop obsolete overlays without dropping controls.
        if msg["t"] in ("laser", "dub") and received_at is not None and now() - received_at > 1:
            return
        # A NetClient survives reconnects. A queued packet from its old TCP
        # stream must never load a movie, seek or close the replacement room.
        if net is not self.net:
            return
        if writer is not net.writer:
            if net.writer is not None or msg["t"] not in ("bye", "chat", "error"):
                return
        await self._on_server(msg)
        if msg["t"] not in ("coop_signal", "spotlight_signal", "pulse", "laser", "dub", "spoiler"):
            self._changed()

    async def _clear_shield(self):
        shield = getattr(self.bridge, "shield", None)
        if shield and shield.active is True:
            await shield.clear()

    async def _disconnect(self, quiet=False):
        if self.joined:
            await self._clear_shield()
        self._room_features({})
        if getattr(self, "_lan", None):
            self._lan.stop()
        self._diagnostics = SyncDiagnostics()
        self._landing = None
        self.lookup.disconnect()
        await self._forget_calibration()
        await self._end_chase()
        self.waiting = False
        self.pending_ctl = self.user_seeking = self.own_seek = None
        self._room_clock_at = None
        if self.net is None:
            return
        if self._journal:
            self._journal.leave()
        self._entered_room(BridgeError("CANCELLED", "连接已经结束"))
        self._invitation = None
        self._map_code = None
        self._transport = None
        self._conn_args = (None, None)
        self._follow_selection = False
        self._chat_log.clear()
        self._reset_hall()
        self._ballot = None
        self._spire = None
        self._coop = None
        self._spotlight = None
        self._afterglow = self._chain = None
        self.net.stop()
        self.net = None
        if getattr(self, "_relay", None):
            link, self._relay = self._relay, None
            await link.close()
            if link.host and self.local_server:
                srv, self.local_server = self.local_server, None
                await srv.stop()
        self.joined = False
        self.entered = False
        self.private = False
        self._was_connected = False
        self.missing = self.pending_untrusted = self._failed = None
        # the room's list; the personal list belongs to the bridge and stays
        self.owner, self.control_mode, self._room_trash = None, "free", []
        self._owner_reconnecting = False
        self.ready = False
        self.members, self.items, self.current = {}, [], None
        self._review_source = None
        self.loaded_item, self.loading, self.synced = None, None, False
        self.lags = {}
        await self._set_slow(False)
        await self.bridge.release_open("sync")
        self.lua("state", {"connected": False})
        self._changed()
        if not quiet:
            self.sys("已断开")

    # =============================================================== Lua side
    async def _key(self, key):
        if key == "ready":
            await self._cmd_ready()
        elif key == "status":
            self._show_status()
        elif key == "playlist" and self.entered:
            self._show_playlist()
        elif key == "connect":
            if self.net is None:
                await self._connect()
            else:
                await self._disconnect()
        else:
            return False
        return True

    async def _cmd_ready(self):
        if not self._in_room():
            self.sys("还没加入房间：按 Alt+j 或输入 /connect", "error")
            return
        self._set_ready(not self.ready)
        self.sys("你%s" % ("准备好了" if self.ready else "取消了准备"))

    async def _command(self, cmd, arg):
        """Returns False for commands that are not the room's business. Outside a
        room the list commands work on the personal list (see bridge.py)."""
        in_list = cmd in ("pl", "ql", "playlist", "add", "a", "qa", "addplay", "qas", "sel", "qs", "select",
                          "del", "qd", "remove", "next", "n", "prev", "clear")
        if in_list and not self.entered:
            return False
        if cmd == "share":
            if arg:
                await self._share(self.bridge.by_number(arg)["id"])
            else:
                await self._share()
        elif cmd == "back":
            await self._back()
        elif cmd in ("connect", "c"):
            await self._connect(arg or None)
        elif cmd in ("disconnect", "dc"):
            await self._disconnect()
        elif cmd in ("room", "r"):
            if not arg:
                self.sys("用法：/room 房间名", "error")
            elif arg[:64] != self.room_name:
                self.room_name = arg[:64]
                if self._in_room():
                    self._reset_hall()
                    self.loaded_item = None
                    self.entered = False        # ids of the other room mean nothing here
                    self.net.send({"t": "join", "room": self.room_name})
                    self.net.room = self.room_name
                else:
                    self.sys("下次连接时进入房间 %s" % self.room_name)
        elif cmd in ("ready", "rd"):
            await self._cmd_ready()
        elif cmd in ("users", "u", "list", "l"):
            self._show_status()
        elif cmd in ("pl", "ql", "playlist"):
            self._show_playlist()
        elif cmd in ("add", "a", "qa", "addplay", "qas"):
            if not arg:
                self.sys("用法：/add 网址或文件路径", "error")
                return True
            it = await self._make_item(arg)
            if it is None:
                self.sys("看不懂这个地址：%s" % arg, "error")
                return True
            select = cmd in ("addplay", "qas")
            self._publish_item(it, select, message="已加入共享播放列表：%s")
        elif cmd in ("sel", "qs", "select"):
            it = self._item_by_number(arg)
            if it:
                self._send({"t": "pl_select", "id": it["id"]})
        elif cmd in ("del", "qd", "remove"):
            it = self._item_by_number(arg)
            if it:
                self._send({"t": "pl_remove", "id": it["id"]})
        elif cmd in ("next", "n"):
            if self.current is not None:
                self._send({"t": "pl_next", "from": self.current, "loop": self.cfg.bool("loop_playlist")})
        elif cmd in ("prev",):
            if self.current is not None:
                self._send({"t": "pl_prev", "from": self.current, "loop": self.cfg.bool("loop_playlist")})
        elif cmd in ("clear",):
            self._send({"t": "pl_clear"})
        elif cmd == "trust":
            it = self.pending_untrusted
            if not it:
                return False
            self.bridge.session_trusted.add(host_of(it["uri"]))
            self.pending_untrusted = None
            self.sys("本次运行允许 %s" % host_of(it["uri"]))
            await self._ensure_loaded()
        elif cmd == "rescan":
            self.finder.invalidate()
            self.sys("重新扫描媒体文件夹…")
            if self.current is not None and self.loaded_item != self.current:
                await self._ensure_loaded()
        elif cmd == "noslow":
            v = not self.cfg.bool("dont_slow_down_with_me")
            self.cfg.set("dont_slow_down_with_me", "yes" if v else "no")
            self.sys("别人%s为你放慢" % ("不会再" if v else "会"))
        elif cmd == "name":
            if not arg:
                self.sys("用法：/name 新名字", "error")
                return True
            if getattr(self, "_relay", None):
                self.sys("中继房间请离房后再改名", "error")
                return True
            self.my_name = arg[:32]
            if self.net is not None:
                await self._connect(*self._conn_args)
            else:
                self.sys("你的名字改成了 %s" % self.my_name)
        elif cmd == "server":
            sub = arg.split()
            if sub and sub[0] == "start":
                port = int(sub[1]) if len(sub) > 1 and sub[1].isdigit() else None
                pw = sub[2] if len(sub) > 2 else None
                await self._server_start(port, pw)
            elif sub and sub[0] == "stop":
                await self._server_stop()
            else:
                self._show_addresses()
        else:
            return False
        return True

    def _item_by_number(self, arg):
        if not arg.isdigit() or not (1 <= int(arg) <= len(self.items)):
            self.sys("序号不对（/pl 查看列表）", "error")
            return None
        return self.items[int(arg) - 1]

    # ---------------------------------------------------------------- panels
    def _show_status(self):
        lines = []
        if self.net is None:
            lines.append("未连接（Alt+j 或 /connect）")
        else:
            lines.append("%s %s" % (self.server_label, "已连接" if self.net.connected else "重连中…"))
            lines.append("房间「%s」，你是 %s" % (self.room_name, self.my_name))
        for name in sorted(self.members):
            mm = self.members[name]
            mark = "[已准备]" if mm.get("ready") else "[未准备]"
            if mm.get("item") == self.current and self.current is not None:
                where = "在看当前视频"
                lag = self.lags.get(name)
                if isinstance(lag, (int, float)) and abs(lag) >= 0.3:
                    where += "（%+.1f 秒）" % lag
            elif mm.get("file"):
                where = "在放别的：%s" % mm["file"].get("name", "")[:40]
            elif self.current is not None:
                where = "没有打开当前视频"
            else:
                where = ""
            me = "（你）" if name == self.my_name else ""
            lines.append("%s %s%s  %s" % (mark, name, me, where))
        it = self._current_item()
        if it:
            lines.append("当前 [%d/%d]：%s" % (self._index_of(it["id"]) + 1, len(self.items), item_label(it)))
            state = "暂停" if self.rs["paused"] else "播放中"
            lines.append("%s  %s" % (state, fmt_time(self._expected())) + ("（正在放慢追进度）" if self.slowing else ""))
            if self.private and self.m.get("path"):
                lines.append("你正在自己看别的（/back 回到房间的视频，/share 分享你的）")
            if self.missing == it["id"]:
                lines.append("你没有这个文件")
        self.panel("房间状态", lines)

    def _show_playlist(self):
        if not self.items:
            self.panel("共享播放列表", ["（空）  用 /add 网址或文件 添加，或者直接把文件拖进 mpv"])
            return
        idx = max(0, self._index_of(self.current))
        start = max(0, min(idx - 7, len(self.items) - 15))
        lines = []
        for i, it in enumerate(self.items[start:start + 15], start):
            mark = "▶" if it.get("id") == self.current else "  "
            lines.append("%s %d. %s" % (mark, i + 1, item_label(it)[:60]))
        if len(self.items) > 15:
            lines.append("…共 %d 项" % len(self.items))
        self.panel("共享播放列表", lines)

    # ---------------------------------------------------------------- server
    async def _server_start(self, port=None, password=None):
        if self.local_server is not None:
            self.sys("服务器已经在运行（端口 %s）" % self.local_server.port)
            self._show_addresses()
            return
        from ..server import Server
        port = port or self.cfg.int("host_port") or DEFAULT_PORT
        if password is None:
            password = self.cfg.str("host_password")
        wanted = port
        srv = None
        last_err = None
        for candidate in range(wanted, min(wanted + 20, 65536)):
            attempt = Server(password=password)
            try:
                # The host client dials the loopback address. A wildcard bind
                # can coexist with another program bound specifically to it.
                # Reject that port without making a connection to the other app.
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
                    check.bind(("127.0.0.1", candidate))
                await attempt.start(host=None, port=candidate)
            except OSError as e:
                last_err = e
                await attempt.stop()
                continue
            srv, port = attempt, candidate
            break
        if srv is None:
            self.sys("开服务器失败：端口 %d 到 %d 都被占用了（%s）" % (wanted, wanted + 19, last_err), "error")
            return
        self.local_server = srv
        self.local_server_password = password
        if port != wanted:
            self.sys("端口 %d 被别的程序占用了，服务器改用端口 %d" % (wanted, port))
        self.sys("服务器已在本机端口 %d 启动" % port)
        self._show_addresses()
        if self.net is None:
            await self._connect("127.0.0.1:%d" % port, password=password)

    async def _server_stop(self):
        if self.local_server is None:
            self.sys("本机没有在运行服务器")
            return
        srv, self.local_server = self.local_server, None
        if getattr(self, "_lan", None):
            self._lan.stop()
        await srv.stop()
        self.sys("本机服务器已关闭")

    def _show_addresses(self):
        if self.local_server is None:
            self.panel("本机服务器", ["没有运行。输入 /server start [端口] [密码] 开一个"])
            return
        port = self.local_server.port
        lines = []
        for ip in local_addresses():
            if ip.version == 6:
                where = "公网 IPv6，朋友可以直接连" if ip.is_global else "局域网 IPv6"
                lines.append("[%s]:%d  %s" % (ip, port, where))
            else:
                where = "公网 IPv4，朋友可以直接连" if ip.is_global else "局域网，同一网络里的人能连"
                lines.append("%s:%d  %s" % (ip, port, where))
        if not lines:
            lines.append("没找到可用的网络地址")
        lines.append("没有公网 IPv6 的话，要在路由器上把端口 %d 转发到这台电脑" % port)
        lines.append("密码：%s" % ("已设置" if self.local_server_password else "无（任何人都能进）"))
        self.panel("本机服务器（把地址发给朋友）", lines, 20)
