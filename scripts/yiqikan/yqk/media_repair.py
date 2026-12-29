"""Bounded mpv repairs. Never treat an extracted CDN address as user consent."""
import asyncio

from .common import BridgeError, as_pos, now
from .media import is_url
from .mpvipc import MpvError
from .private_library import relay
from .queue_store import target_of


FIRST_FRAME = 6.0
DRY_STREAM = 8.0
NETWORK = "network"
DECODER = "decoder"
SOFT_NOTE = "硬件解码没有出画面，这次改用软件解码，原设置不变"
RETRY_NOTE = "在线播放中断，正在从原进度重新连接"
FAIL_NOTE = "重新连接后仍无法播放，请检查网络或更换原始链接"
SOFT_FAIL = "软件解码也没有出画面，请检查片源或更换播放器"


def classify(event):
    """Only these fixed flags cross the IPC event queue. No raw diagnostics."""
    prefix, text = event.get("prefix"), event.get("text")
    if not isinstance(text, str):
        return
    text = text[:2048].lower()
    if prefix in ("vd", "ffmpeg/video", "vd/ffmpeg", "ffmpeg/video/h264", "ffmpeg/video/hevc"):
        if (any(word in text for word in ("hwdec", "hardware", "vaapi", "d3d11", "dxva", "nvdec",
                                          "hwaccel", "cuda", "hardware decoder"))
                and any(word in text for word in ("fail", "error", "cannot", "could not", "unable", "lost"))):
            return DECODER
    if prefix in ("curl", "stream", "ffmpeg", "ffmpeg/demuxer") and any(
            word in text for word in ("403 forbidden", "http error 403", "http error 410",
                                      "http error 50", "connection reset", "connection timed out",
                                      "operation timed out", "timeout was reached", "partial file",
                                      "stream ends prematurely", "i/o error", "input/output error")):
        return NETWORK


class MediaRepair:
    def __init__(self, bridge):
        self.b = bridge
        self.enabled = bridge.engine == "mpv" and "yiqikan-desktop-" in str(getattr(bridge.mpv, "path", ""))
        self.replacement = None
        self.start()

    def start(self):
        # A manually re-opened copy of the same URL gets a new budget. An
        # automatic replacement must inherit the old one (also across redirects).
        b = self.b
        self._generation = object()
        self.resuming = self.replacement is not None and b._entry_now(self.replacement) == b.entry
        if not self.resuming:
            self.software = self.retried = self.warned = False
        self.replacement = None
        self.loaded = self.target = self.dry = self.scope = None
        self.decode_error = self.network_error = self.cancelled = False
        self.length_changes = 0
        self.pos = self.duration = self.item_id = None

    def end(self, redirect):
        self._generation = object()
        if redirect and self.resuming:
            self.replacement = self.b.entry
        self.loaded = self.target = self.scope = None

    def hint(self, flag):
        if flag == DECODER:
            self.decode_error = True
        elif flag == NETWORK:
            self.network_error = True

    def _scope(self):
        b = self.b
        sync = b.plugins.get("sync")
        if not b._owned():
            return ("private", getattr(sync, "_room_session", None))
        if sync and sync._on_current() and not sync._room_live():
            return ("room", sync._room_session, sync.current)
        return None

    def loaded_file(self, ld):
        b = self.b
        if not self.enabled or type(b.entry) is not int or b.live_window.live:
            return
        self.loaded = now()
        self.scope = self._scope()
        self.item_id = b.item_id
        # No retry on an adopted native file, unknown redirect, private relay
        # or substitute. For a synced viewer only the public room URI is valid.
        if not self.scope or b.is_substitute():
            return
        if self.scope[0] == "room":
            source = (b.plugins["sync"]._current_item() or {}).get("uri")
        else:
            source = ld and ld["target"]
        if is_url(source) and not relay(source) and b.trusted(source):
            self.target = source

    def _busy(self):
        b = self.b
        return (not self.enabled or type(b.entry) is not int or self.cancelled
                or b.pending_trust or b._short_open or b._removed_entries is not None
                or b._quality.active is not None or b.live_window.live)

    def _warn(self, text):
        if not self.warned:
            self.b.toast("warn", text)
            self.warned = True

    async def _still_current(self, *, ended=False, eof=False, hardware=False):
        b = self.b
        entry, path, loading = b.entry, b.m.get("path"), b.loading

        # A probe can complete after a seek, a room change or even a fresh
        # attempt on the exact same URL. Never apply that stale result.
        def state():
            return (self._generation, b.entry, b.m.get("path"), b.item_id, self._scope(),
                    b._seek_started, b.m.get("pause"), b.frame_ready, self.software, self.retried)

        before = state()

        async def verify():
            if ended:
                # After an error mpv idles at index -1. An empty player or a
                # newly selected entry is not authority to start anything.
                return (await b.mpv.get("idle-active") is True and await b.mpv.get("playlist-pos") == -1
                        and await b.mpv.get("playlist-count") == 1 and await b.mpv.get("playlist/0/id") == entry)
            if hardware:
                current = await b.mpv.get("hwdec-current")
                if current == "no" or not current and not self.decode_error:
                    return False
            if eof:
                if await b.mpv.get("eof-reached") is not True:
                    return False
            elif await b.mpv.get("pause") is not False or await b.mpv.get("eof-reached"):
                return False
            return await b._native_entry_matches(entry, path)

        try:
            valid = await asyncio.wait_for(verify(), 1 if hardware else .6)
        except (asyncio.TimeoutError, OSError, MpvError):
            return False
        return (valid and not self._busy() and b.loading is loading and state() == before
                and (not self.target or b.trusted(self.target)))

    async def _soft_open(self):
        """A failed load has not resolved its original future. Reuse its deadline."""
        b, ld = self.b, self.b.loading
        if (not ld or type(ld.get("entry")) is not int or b._entry_now(ld["entry"]) != b.entry
                or b._owned() or self.software or not self.decode_error
                or b.playback_tools.decoder in (None, "no") or ld["future"].done()
                or now() + 1 >= ld["deadline"] or relay(ld["target"])
                or not await self._still_current(ended=True)):
            return False
        if (ld["future"].done() or now() + 1 >= ld["deadline"]
                or is_url(ld["target"]) and not b.trusted(ld["target"])):
            return False
        options = [*ld.get("repair_options", ()), "hwdec=no"]
        self.software = True
        b.toast("info", SOFT_NOTE)
        try:
            reply = await b.mpv.command("loadfile", ld["target"], "replace", -1, ",".join(options))
            if b.loading is not ld or ld["future"].done():
                return True
            if not isinstance(reply, dict) or type(reply.get("playlist_entry_id")) is not int:
                await b._load_failed("LOAD_FAILED", SOFT_FAIL)
                return True
            ld["replaced"] = (*ld["replaced"], b.entry)
            ld["soft_open"] = True
            ld.pop("watch", None)
            self.replacement = ld["entry"] = reply.get("playlist_entry_id")
            await b.mpv.set("pause", False)
        except (MpvError, OSError):
            if b.loading is ld:
                await b._load_failed("LOAD_FAILED", SOFT_FAIL)
        return True

    async def tick(self):
        b = self.b
        if self.loaded is None or b.loading or self._busy() or b.m.get("eof-reached"):
            return
        pos = as_pos(b.pos)
        if pos is not None:
            self.pos = pos
        duration = as_pos(b.m.get("duration"))
        if duration and self.duration and duration > self.duration + .4:
            self.length_changes += 1
        self.duration = duration or self.duration
        if b.m.get("pause") or b._seek_started is not None:
            self.dry = None
            return
        if b.m.get("paused-for-cache"):
            if self.dry is None:
                self.dry = now()
            # A slow connection by itself isn't a failed stream.
            if self.network_error and now() - self.dry >= DRY_STREAM:
                await self._restart()
            return
        self.dry = None
        if (not b.frame_ready and b.m.get("vid") is not False and b.playback_tools.decoder not in (None, "no")
                and now() - self.loaded >= (1 if self.decode_error else FIRST_FRAME)):
            if self.software:
                self._warn(SOFT_FAIL)
                return
            if not await self._still_current(hardware=True):
                return
            try:
                # In-place reconfiguration retains room ownership, position,
                # external tracks and user pause. mpv restores hwdec at unload.
                self.software = True
                self.loaded = now()
                self.decode_error = False
                await b.mpv.command("set_property", "file-local-options/hwdec", "no", timeout=.8)
                b.toast("info", SOFT_NOTE)
            except (asyncio.TimeoutError, OSError, MpvError):
                self._warn(SOFT_FAIL)

    async def terminal(self, *, ended=False):
        """Consume an early EOF before timers, room EOF reports or auto-next."""
        b = self.b
        if self._busy():
            return False
        if b.loading:
            return ended and await self._soft_open()
        if self.loaded is None or b._seek_started is not None or ended and b.m.get("pause"):
            return False
        if (self.decode_error and not b.frame_ready and not self.software
                and b.playback_tools.decoder not in (None, "no")):
            return await self._restart(ended=ended, eof=not ended, soft=True)
        if not b.frame_ready and (self.software or self.retried and self.network_error):
            self._warn(FAIL_NOTE if self.network_error else SOFT_FAIL)
            return not ended
        if not self.network_error and not ended:
            return False
        return await self._restart(ended=ended, eof=not ended)

    async def _restart(self, *, ended=False, eof=False, soft=False):
        b = self.b
        if not self.scope or self.scope != self._scope() or (b.item_id is not None and b.item_id != self.item_id):
            return False
        pos = as_pos(b.pos)
        if pos is None:
            pos = self.pos
        duration = as_pos(b.m.get("duration")) or self.duration
        # Some extractor EDLs expose only the already downloaded range as
        # duration. At a 403 the range ends exactly at the last decoded frame.
        growing = self.length_changes >= 2 and self.network_error
        if not soft and (not self.target or not b.frame_ready or not duration or pos is None
                         or pos <= 0 or pos + 3 >= duration and not growing or b._seek_started is not None):
            return False
        if self.target and not b.trusted(self.target):
            return False
        if not await self._still_current(ended=ended, eof=eof):
            return False
        if not soft and self.retried:
            self._warn(FAIL_NOTE)
            return eof
        sync = b.plugins.get("sync")
        source = self.target
        if soft and not source and b._share_source and b._share_source[0] == b.entry:
            path = b._share_source[2]
            if path and not is_url(path) and not b.is_substitute():
                source = path
        if not source:
            return False
        item = None
        in_room = self.scope[0] == "room"
        if in_room:
            item = sync._current_item()
            if (not item or not sync._can_recover() or sync.rs["paused"] or item.get("uri") != source):
                return False
        elif self.item_id:
            try:
                item = b.store.get(self.item_id)
            except (OSError, BridgeError):
                return False
            if not item or target_of(item) != source:
                return False
        if soft:
            self.software = True
        else:
            self.retried = True
        b.toast("info", SOFT_NOTE if soft else RETRY_NOTE)
        try:
            if in_room:
                # The room clock, not the last locally decoded PTS, now owns resume.
                await sync._load_room_target(item, source, force_software=self.software)
                loading = sync.loading
                sync._changed()
            else:
                await b.retry_media(item, source, pos or 0, self.software, growing)
                loading = b.loading
            if loading and type(loading.get("entry")) is int:
                self.replacement = loading.get("entry")
            if not self.replacement:
                self._warn(SOFT_FAIL if soft else FAIL_NOTE)
            elif in_room and b.sleep_timer.for_entry(b.entry):
                b.sleep_timer.media_changed(self.replacement)
        except (BridgeError, OSError, MpvError):
            self._warn(SOFT_FAIL if soft else FAIL_NOTE)
        return bool(self.replacement) or not ended
