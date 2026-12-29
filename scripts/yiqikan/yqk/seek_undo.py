"""One short-lived undo per desktop. No private history or offsets on the wire."""
import asyncio
import secrets

from .common import BridgeError, as_pos, now
from .mpvipc import MpvError
from .playback_tools import intro_end
from . import series_memory


def _room(bridge):
    room = bridge.plugins.get("sync")
    return room if room and room._in_room() else None


def _key(bridge, room):
    return (bridge.entry, room._room_session if room else None,
            room.current if room else None, room.source_offset if room else None)


class SeekUndo:
    def __init__(self, bridge):
        self.bridge = bridge
        self.clear()

    def clear(self):
        self.token = self.key = self.rev = self.previous = None
        self.deadline = 0.

    def _record(self, room, *, rev=None, pos=None):
        self.key = _key(self.bridge, room)
        self.token = secrets.token_hex(12)
        self.deadline = now() + 10
        self.rev, self.previous = rev, pos

    def record_local(self, pos):
        self.clear()
        b = self.bridge
        pos = as_pos(pos)
        if pos is not None and b.entry is not None and not b.live_window.live:
            self._record(_room(b), pos=pos)

    def record_room(self, room):
        self.clear()
        if getattr(room, "seek_undo", False) is True and room.pending_ctl and room._on_current():
            self._record(room, rev=room.pending_ctl[0] + 1)

    def state(self):
        b, left = self.bridge, self.deadline - now()
        room = _room(b)
        if (not self.token or left <= 0 or _key(b, room) != self.key or b.live_window.live
                or not b.frame_ready or b.loading or b._short_open or not b.m.get("path")):
            return None
        shared = self.rev is not None
        pending = False
        if shared:
            if not room or not room._on_current() or not room._can_control():
                return None
            pending = (room.rs["rev"] < self.rev and room.pending_ctl is not None
                       and room.pending_ctl[1] > now())
            if not pending and (room.rs["rev"] != self.rev or room.rs["by"] != room.my_name
                                or room.pending_ctl is not None):
                return None
        elif b._owned():
            return None  # No private undo after following the public clock again.
        return dict(undo_id=self.token, remaining_ms=max(1, int(left * 1000)),
                    scope="room" if shared else "personal", pending=pending)

    async def command(self, name, args):
        b = self.bridge
        entry = args.get("entry")
        path = b.m.get("path")
        if type(entry) is not int or entry != b.entry or b.loading or b._short_open or not path:
            raise BridgeError("STALE_MEDIA", "影片已切换或尚未就绪")
        if name == "control.seek_state" and args.keys() == {"entry"}:
            return dict(entry=entry, undo=self.state())
        if b.live_window.live:
            raise BridgeError("LIVE_STREAM", "直播无法跳片头或撤回跳转")
        room = _room(b)
        try:
            if name == "control.undo_seek" and args.keys() == {"entry", "undo_id"}:
                state = self.state()
                if not state or state["undo_id"] != args["undo_id"]:
                    raise BridgeError("STALE_SEEK", "播放状态已变化或撤回已过期")
                if state["pending"]:
                    raise BridgeError("BUSY", "请等待房间确认本次跳转")
                if self.rev is not None:
                    # Only the server knows the previous public clock. Never
                    # send a calibrated local position or a private replay.
                    if not room._send_ctl("undo_seek", room._room_position()):
                        raise BridgeError("NOT_IN_ROOM", "连接已断开，未改变房间进度")
                else:
                    await b._jump_local(entry, path, self.previous)
                self.clear()
                return dict(entry=entry, scope=state["scope"])
            if name == "control.skip_intro" and not args.keys() - {
                    "entry", "seconds", "scope", "room_session", "room_item_id", "smart", "remembered"}:
                return await self._skip(args, room, entry, path)
        except (asyncio.TimeoutError, MpvError):
            raise BridgeError("PLAYER_UNAVAILABLE", "播放器未确认跳转，请检查当前进度") from None
        raise BridgeError("BAD_REQUEST", "请检查跳转参数")

    async def _skip(self, args, room, entry, path):
        b = self.bridge
        delta = as_pos(args.get("seconds", 90))
        scope = args.get("scope", "personal")
        smart = args.get("smart", delta == 90)
        if type(smart) is not bool or delta is None or not 1 <= delta <= 600 or scope not in ("room", "personal"):
            raise BridgeError("BAD_REQUEST", "请选择 1 至 600 秒及有效的跳转范围")
        if room:
            room._check_session(args)
            item = str(room.current) if room.current is not None else None
            if args.get("room_item_id") != item:
                raise BridgeError("STALE_ROOM", "房间条目已变更")
        elif scope == "room" or args.get("room_session") is not None or args.get("room_item_id") is not None:
            raise BridgeError("STALE_ROOM", "请重新确认房间")
        if not b.frame_ready or b.m.get("eof-reached"):
            raise BridgeError("PLAYER_UNAVAILABLE", "请等到影片开始播放")
        if scope == "room":
            room._require_control()
            if not room._on_current() or room._room_live() or room.pending_ctl:
                raise BridgeError("STALE_ROOM", "请先回到房间并等待同步完成")
            before = room._room_position()
            duration = as_pos((room._current_item() or {}).get("dur"))
            if not duration and not room.source_offset and not room._substitute_path(room._current_item()):
                duration = as_pos(b.m.get("duration"))
        else:
            before = as_pos(await asyncio.wait_for(b.mpv.get("time-pos"), .5))
            duration = as_pos(b.m.get("duration"))
        if before is None or not duration:
            raise BridgeError("BAD_REQUEST", "片长未知或剩余时间不足，请缩短跳转秒数")
        target = None
        remembered = args.get("remembered")
        if "remembered" in args:
            if (remembered not in ("intro", "outro") or "seconds" in args or "smart" in args
                    or b.engine != "mpv"):
                raise BridgeError("BAD_REQUEST", "请重新选择本剧片头或片尾")
        if smart and getattr(b, "engine", None) == "mpv":
            offset = room.source_offset if scope == "room" else 0.
            rows = await b.playback_tools.chapter_rows()
            target = intro_end(rows, before + offset)
            if remembered:
                key = b.playback_tools.series_key(rows, entry, path)
                pair = series_memory.get(b.playback_tools.series_path, key) if key else None
                local = as_pos(b.m.get("duration")) or 0
                at = before + offset
                if (not pair or not pair[remembered] or sum(pair.values()) >= local
                        or (at >= pair["intro"] if remembered == "intro" else at < local - pair["outro"])):
                    raise BridgeError("STALE_MEDIA", "已经不在本剧记下的片头或片尾了")
                # Leave a short margin before EOF to avoid changing the playlist on a seek.
                tail = min(duration + offset, local) - min(1, pair["outro"] / 2)
                target = pair["intro"] if remembered == "intro" else tail
                if target <= at:
                    raise BridgeError("STALE_MEDIA", "已到片尾")
            if target is not None:
                if not await asyncio.wait_for(b._native_entry_matches(entry, path), .5):
                    raise BridgeError("STALE_MEDIA", "影片已切换，请重新确认")
                delta = target - offset - before
        if before + delta >= duration:
            raise BridgeError("BAD_REQUEST", "剩余时间不足，请缩短跳转秒数")
        if scope == "room":
            if target is not None:
                room._room_seek(dict(mode="absolute", pos=target))
            else:
                room._room_seek(dict(mode="relative", pos=delta))
            self.record_room(room)
        else:
            await b._jump_local(entry, path, before + delta)
            self.record_local(before)
        return dict(entry=entry, scope=scope, undo=self.state(), chapter=target is not None and not remembered,
                    target=target if target is not None else before + delta)
