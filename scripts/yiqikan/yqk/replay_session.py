"""Local-only ticket commands and decoder-sampled timeline delivery.

Nothing in this module issues a playback command. In particular a pause_prompt
is a hint, not permission to pause either the viewer or a shared room.
"""
from __future__ import annotations

import asyncio

from .common import BridgeError, as_pos
from .mpvipc import MpvError
from .replay import Replay
from .replay_format import MAX_SECONDS, ReplayError, build, dumps, loads

FIELDS = {"get": (), "import": ("text", "offset"), "unload": ("rev",),
          "offset": ("rev", "offset"), "answer": ("rev", "id", "choice"),
          "react": ("rev", "text", "highlight")}
CREATE = {"entry", "mode", "events", "include_bookmarks", "include_notes"}
RECEIPT = {"entry", "mode", "rev"}


def stale():
    return BridgeError("STALE_MEDIA", "影片已切换或尚未就绪，请重新选择票根")


class ReplaySession:
    def __init__(self, bridge):
        self.b = bridge
        self.rev = self._serial = 0
        self.track = self.entry = self._probe = None
        self._seek = False

    def state(self):
        return dict(entry=self.b.entry, rev=self.rev, loaded=self.track is not None,
                    **(self.track.state() if self.track else {}))

    def _cancel(self):
        self._serial += 1
        if self._probe:
            self._probe.cancel()
            self._probe = None

    def clear(self):
        if self.track is None:
            return
        self._cancel()
        self.rev += 1
        old = self.entry
        self.track = self.entry = None
        self._seek = False
        self.b.emit_entry("replay.updated", dict(entry=old, rev=self.rev, loaded=False))

    def _ready(self):
        b = self.b
        return (b.frame_ready and not b.loading and not b._short_open and b.m.get("path")
                and not b.live_window.live and as_pos(b.m.get("duration")))

    async def _sample(self):
        b = self.b
        # Confirm the native playlist ID *after* sampling: mpv may have
        # changed files before the serial queue sees the start-file event.
        if b.engine == "mpv":
            pos = await b.mpv.get("time-pos")
        else:
            pos = b.mpv.confirmed_position
        if as_pos(pos) is None or not await b._native_entry_matches(b.entry, b.m.get("path")):
            return None
        return pos

    async def _position(self):
        if self.b._seek_started is None:
            try:
                return await asyncio.wait_for(self._sample(), .25)
            except (asyncio.TimeoutError, MpvError):
                pass
        return None

    def wake(self, *, seek=False):
        if self.track is None:
            return
        self._cancel()
        self._seek |= seek
        if self.b._seek_started is None:
            self._schedule(0)

    def _schedule(self, delay):
        self._probe = asyncio.ensure_future(self._read(self._serial, delay))

    async def _read(self, serial, delay):
        # Keep playback and room requests independent of the poll. At most
        # one read or delivery is pending. No timer while paused or unloaded.
        await asyncio.sleep(delay)
        pos = await self._position() if self._ready() else None
        self.b.post(self._deliver, serial, pos)

    async def _deliver(self, serial, pos):
        if self._serial != serial or self.track is None:
            return
        self._probe = None
        if self.entry != self.b.entry or self.b.live_window.live:
            self.clear()
            return
        if self._ready() and pos is not None and self.b._seek_started is None:
            self._advance(pos)
            if self.b.m.get("pause") or self.b.m.get("eof-reached"):
                return
        self._schedule(.15 if pos is not None else .3)

    def _advance(self, pos, *, changed=False):
        seek = self._seek
        self._seek = False
        events = self.track.tick(pos, seek=seek)
        # The native player's own seek may have skipped the answer without
        # sending a seek event. Retire stale questions on both pages too.
        self._publish(events, changed or seek or self.track.landed)

    def _publish(self, events, changed):
        if changed or any(e["kind"] in ("quiz", "reveal") for e in events):
            self.b.emit_entry("replay.updated", self.state())
        for cue in events:
            self.b.emit_entry("replay.cue", dict(entry=self.entry, rev=self.rev, cue=cue))

    def _require(self, rev):
        if self.track is None or type(rev) is not int or self.rev != rev or self.entry != self.b.entry:
            raise BridgeError("STALE_REPLAY", "票根已更换或卸载，请刷新后再试")

    async def _create(self, args):
        notes = args.get("include_notes", False)
        marks = args.get("include_bookmarks", False)
        if type(notes) is not bool or type(marks) is not bool or (notes and not marks):
            raise BridgeError("BAD_REQUEST", "请明确要导出的书签及备注")
        rows, summary = [], {}
        if marks:
            _, key = self.b.bookmark_media(args["entry"])
            rows, summary = await asyncio.to_thread(
                self.b._bookmarks.replay_rows, key, self.b.m["duration"], MAX_SECONDS)
            if self.b.entry != args["entry"] or not self._ready():
                raise stale()
            if not rows and not args.get("events"):
                raise ReplayError("这部影片还没有可用的书签，请先在片长范围内插眼")
        return build(args.get("events", []), rows, notes, summary=summary), summary

    async def command(self, action, args):
        b = self.b
        if action == "export":
            mode = args.get("mode")
            valid = ((mode == "receipt" and args.keys() == RECEIPT) or
                     (mode == "create" and not args.keys() - CREATE))
        else:
            valid = action in FIELDS and not args.keys() - {"entry", *FIELDS[action]}
        if not valid:
            raise BridgeError("BAD_REQUEST", "不支持的票根请求或参数")
        if type(args.get("entry")) is not int or args["entry"] != b.entry:
            raise stale()
        if action == "unload":
            self._require(args.get("rev"))
            self.clear()
            return self.state()
        if b.live_window.live:
            raise BridgeError("LIVE_STREAM", "直播没有固定时间轴，无法使用回放票根")
        if not self._ready():
            raise stale()
        if action == "get" and not self.track:
            return self.state()
        try:
            if action == "import":
                # Validate a separate candidate. A bad import never replaces
                # the current session, reactions or an unanswered question.
                new = Replay(loads(args.get("text")), args.get("offset", 0))
            elif action == "export" and mode == "create":
                doc, summary = await self._create(args)
            elif action != "get":
                self._require(args.get("rev"))
            pos = await self._position()
            if pos is None:
                raise stale()
            if action == "import":
                self._cancel()
                self.rev += 1
                self.track, self.entry = new, b.entry
                self._seek = False
                self._advance(pos, changed=True)
                if not b.m.get("pause"):
                    self._schedule(.15)
                return self.state()
            if action == "offset":
                events = self.track.set_offset(args.get("offset"), pos)
                self.rev += 1
                self._seek = False
                self._publish(events, True)
                self.wake()
                return self.state()
            if action == "export" and mode == "create":
                if args["entry"] != b.entry:
                    raise stale()
                return {**self._export(doc), **summary}
            # Invalidate any queued position older than this command.
            self._advance(pos)
            self.wake()
            if action == "get":
                return self.state()
            if action == "export":
                return self._export(self.track.receipt())
            if action == "answer":
                item = self.track.answer(args.get("id"), args.get("choice"))
            else:
                item = self.track.react(args.get("text"), highlight=args.get("highlight", False))
            self.b.emit_entry("replay.updated", self.state())
            return dict(entry=b.entry, rev=self.rev, item=item)
        except ReplayError as exc:
            raise BridgeError("INVALID_REPLAY", str(exc)) from None

    def _export(self, doc):
        # Only the native host consumes this reply. Never broadcast the text.
        return dict(entry=self.b.entry, text=dumps(doc), count=len(doc["events"]))
