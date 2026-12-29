"""Session-scoped player boundary. One worker and one private process per desktop.

Keep the existing serialized bridge, sync and playback lifecycle for every engine.
Only the embedded engine speaks mpv IPC. External engines translate a restricted
set of operations into typed calls, never webpage-provided command strings.
"""
import asyncio
import math
import os
import time

from .mpvipc import MpvError, MpvIpc


def capabilities(engine):
    embedded = engine == "mpv"
    return dict(embedded_video=embedded, hall=embedded, audio_filter=embedded,
                video_color=embedded, subtitle_style=embedded, sub_delay=embedded or engine == "vlc",
                subtitles=embedded or engine in ("vlc", "mpc-hc", "mpc-be"),
                audio_tracks=embedded or engine in ("mpc-hc", "mpc-be"), audio_delay=embedded or engine == "vlc",
                audio_devices=embedded, track_preferences=embedded, subtitle_encoding=embedded,
                preview_frames=embedded, live=embedded,
                quality=embedded, brightness=embedded, danmaku=embedded,
                online_video=embedded, sleep_fade=embedded,
                room=True, seek=True, rate=True, source_offset=True, seek_undo=True, room_diagnostics=True,
                bookmarks=True, replay=True, sleep_timer=True, volume=True,
                hwdec=embedded, chapters=embedded, video_view=embedded, shield=embedded, frame_step=embedded,
                ab_loop=embedded, folder_import=True, share_text=embedded,
                secondary_subtitle=embedded, audio_file=embedded, screenshot=embedded, playlist_import=True,
                webdav=embedded, loudness=embedded, next_episode=True, posters=True,
                series=embedded, public_lists=True, queue_labels=True)


class MpvAdapter(MpvIpc):
    engine = "mpv"


class ExternalAdapter:
    """A single serial lock orders native loads, controls and status samples.

    Pending media are not reported as playable until the native decoder is ready.
    No synthetic clock or guessed playback acknowledgements on a dead connection.
    """
    def __init__(self, path, engine, create):
        self.path = path
        self.engine = engine
        self._create = create
        self.closed = asyncio.Event()
        self.on_event = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._observed = set()
        self._state = {"pid": os.getpid(), "pause": True, "speed": 1., "mute": False,
                       "idle": "yes", "keep-open": "yes", "seeking": False,
                       "paused-for-cache": False, "vid": False, "eof-reached": False}
        self._remote = self._poller = None
        self._entry = 0
        self._hidden_sid = None
        self._pending = self._media = None
        self._start = 0.
        self._errors = 0
        self._deadline = None
        self.confirmed_position = None  # Replay waits for the decoder, not the requested seek position.

    async def _start_player(self):
        remote = self._create()
        try:
            await remote.start()
        except (Exception, asyncio.CancelledError):
            await remote.close()
            raise
        self._remote = remote
        self._errors = 0

    async def connect(self):
        await self._start_player()
        self._poller = asyncio.create_task(self._poll())

    def close(self):
        self.closed.set()

    async def shutdown(self):
        self.close()
        if self._poller:
            self._poller.cancel()
            await asyncio.gather(self._poller, return_exceptions=True)
        if self._remote:
            await self._remote.close()
            self._remote = None

    def _emit(self, event, **fields):
        if self.on_event and not self.closed.is_set():
            self.on_event(dict(fields, event=event))

    def _update(self, name, value):
        if self._state.get(name) != value:
            self._state[name] = value
            if name in self._observed:
                self._emit("property-change", name=name, data=value)

    async def observe(self, name):
        self._observed.add(name)
        self._emit("property-change", name=name, data=self._state.get(name))

    async def get(self, name, default=None):
        if name == "audio-delay" and self.engine == "vlc":
            try:
                return await self.command("get_property", name)
            except MpvError:
                return default
        return self._state.get(name, default)

    async def set(self, name, value):
        try:
            await self.command("set_property", name, value)
            return True
        except MpvError:
            return False

    def send_nowait(self, *args):
        # No Lua UI in companion mode. Only bridge-private markers are retained.
        if len(args) == 3 and args[0] == "set_property" and args[1].startswith("user-data/yiqikan"):
            self._state[args[1]] = args[2]

    def _end(self, reason):
        if self._media is None:
            return
        self._deadline = None
        self._media = self._pending = self.confirmed_position = None
        self._hidden_sid = None
        self._emit("end-file", playlist_entry_id=self._entry, reason=reason)
        for field in ("path", "time-pos", "duration", "file-size", "playlist-pos", "playlist/0/id", "aid"):
            self._update(field, None)
        self._update("seekable", False)
        self._update("eof-reached", False)

    async def _load(self, target, options):
        from .remote_players import validate_media
        # A rejected URL or unavailable file must also consume the per-item
        # starting position. Otherwise it leaks to the next personal video.
        start, self._start = self._start, 0.
        try:
            target = validate_media(target)
            size = os.path.getsize(target)
        except (ValueError, OSError):
            raise MpvError("外部播放器仅支持本机音视频文件") from None
        for option in options.split(","):
            if option.startswith("start="):
                start = float(option[6:])
        if self._remote is None:
            await self._start_player()
        self._end("stop")
        await self._remote.load(target)
        self._entry += 1
        self._media = target
        self._pending = (start, size, time.monotonic() + 25)
        self._wake.set()
        self._emit("start-file", playlist_entry_id=self._entry)
        return {"playlist_entry_id": self._entry}

    async def _property(self, name, value):
        if name == "start":
            self._start = 0. if value == "none" else float(value)
            return
        if name in ("pause", "speed", "volume", "mute"):
            if self._remote and not self._pending and self._media:
                if name == "pause":
                    if self._state["eof-reached"] and not value:
                        await self._load(self._media, "start=0")
                    else:
                        await self._remote.set_paused(bool(value))
                elif name == "speed":
                    await self._remote.set_rate(float(value))
                elif name == "mute":
                    await self._remote.set_muted(bool(value))
                else:
                    await self._remote.set_volume(round(value))
        elif name not in ("idle", "keep-open") and not name.startswith("user-data/yiqikan"):
            raise MpvError("当前播放器不支持这项设置")
        self._update(name, value)

    async def command(self, op, *args, timeout=10.0):
        try:
            async with self._lock:
                return await asyncio.wait_for(self._command(op, args), timeout)
        except MpvError:
            raise
        except asyncio.TimeoutError:
            raise MpvError("timeout") from None
        except Exception:
            raise MpvError("外部播放器没有响应") from None

    async def _command(self, op, args):
        if self._remote and self._media and not self._pending:
            if op == "companion_subtitles":
                entry, target, delay, hiding = args
                if (entry != self._entry or self._state["eof-reached"]
                        or (delay is not None and self.engine != "vlc")):
                    raise MpvError("当前影片不支持调整字幕")
                tracks, value = await self._remote.subtitle_tracks(target, delay)
                selected = next((t["id"] for t in tracks if t["selected"]), None)
                if target == 0:
                    self._hidden_sid = hiding
                if selected is not None or not any(t["id"] == self._hidden_sid for t in tracks):
                    self._hidden_sid = None
                # Native off deselects every track. Keep the user's explicit
                # hide choice for restoring this item only, never guess a track.
                return tracks, selected or self._hidden_sid, selected is not None, value
            if self.engine == "vlc":
                if op == "get_property" and args == ("audio-delay",):
                    return await self._remote.audio_delay()
                if op == "set_property" and args[0] == "audio-delay":
                    return await self._remote.audio_delay(args[1])
            if self.engine in ("mpc-hc", "mpc-be"):
                if op == "get_property" and args == ("track-list",):
                    tracks = await self._remote.audio_tracks()
                    self._update("aid", next((t["id"] for t in tracks if t["selected"]), None))
                    return tracks
                if op == "set_property" and args[0] == "file-local-options/aid":
                    await self._remote.audio_tracks(args[1])
                    self._update("aid", args[1])
                    return
        if op == "loadfile":
            return await self._load(args[0], args[3] if len(args) > 3 else "")
        if op == "stop":
            if self._remote and self._media:
                await self._remote.stop()
            self._end("stop")
            self._update("pause", True)
        elif op == "set_property":
            await self._property(*args)
        elif op == "cycle" and args == ("pause",):
            await self._property("pause", not self._state["pause"])
        elif op == "seek" and self._media and not self._pending:
            pos = float(args[0])
            if not math.isfinite(pos):
                raise MpvError("无效的播放时间")
            if self._state["eof-reached"]:
                await self._load(self._media, "start=%f" % max(0., pos))
                return
            self.confirmed_position = None
            await self._remote.seek(max(0., pos))
            self._emit("seek")
            self._update("time-pos", max(0., pos))
            self._emit("playback-restart")
        else:
            raise MpvError("当前播放器不支持这项操作")

    async def _poll(self):
        while not self.closed.is_set():
            async with self._lock:
                if self._remote:
                    try:
                        await self._sample()
                        self._errors = 0
                    except Exception:
                        self._errors += 1
                        if self._errors >= 3:
                            self._end("error")
                            remote, self._remote = self._remote, None
                            await remote.close()
            try:
                await asyncio.wait_for(self._wake.wait(), .15 if self._media else .8)
                self._wake.clear()
            except asyncio.TimeoutError:
                pass

    async def _sample(self):
        data = await asyncio.wait_for(self._remote.status(), 2.)
        if not self._media:
            return
        if data.get("changed"):
            self._end("stop")
            return
        if self._pending:
            start, size, deadline = self._pending
            if not data["loaded"] or not data["duration"]:
                if time.monotonic() >= deadline:
                    self._end("error")
                    await self._remote.stop()
                return
            desired = self._state["pause"]
            if desired != data["paused"]:
                await self._remote.set_paused(desired)
            if start > 0:
                await self._remote.seek(start)
            if self._state["speed"] != data["rate"]:
                await self._remote.set_rate(self._state["speed"])
            if self._state["mute"] != data["muted"]:
                await self._remote.set_muted(self._state["mute"])
            if "volume" in self._state and self._state["volume"] != data["volume"]:
                await self._remote.set_volume(self._state["volume"])
            self._pending = None
            self._update("playlist-pos", 0)
            self._update("playlist/0/id", self._entry)
            self._update("path", self._media)
            self._update("file-size", size)
            self._update("seekable", True)
            self._update("duration", data["duration"])
            self._update("time-pos", start or data["position"])
            self._emit("file-loaded")
            self._emit("playback-restart")
            return
        if not data["loaded"] and not data["ended"]:
            self.confirmed_position = None
            # A stop/close from the native window is not a natural EOF.
            # Tolerate a short transient during seeks before detaching.
            if self._deadline is None:
                self._deadline = time.monotonic() + 1.
            elif time.monotonic() > self._deadline:
                self._end("stop")
            return
        self._deadline = None
        if data["ended"]:
            self.confirmed_position = self._state.get("duration")
            self._update("time-pos", self._state.get("duration"))
            self._update("eof-reached", True)
            self._update("pause", True)
        elif data["loaded"]:
            # A paused scrub in the native window does not pass through
            # _command("seek"). Only use the existing decoder status sample.
            if (self.confirmed_position is not None and self._state["pause"] and data["paused"]
                    and self.confirmed_position != data["position"]):
                self._emit("paused-scrub", playlist_entry_id=self._entry)
            self.confirmed_position = data["position"]
            self._update("time-pos", data["position"])
            self._update("eof-reached", False)
            self._update("pause", data["paused"])
            self._update("speed", data["rate"])
            self._update("volume", data["volume"])
            self._update("mute", data["muted"])
