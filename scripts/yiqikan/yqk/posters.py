"""Bounded, desktop-only queue art. No caller-supplied paths or network locations."""
import asyncio
import base64
from collections import OrderedDict
import os
import re
import stat

from . import diary_posters, public_posters
from .common import BridgeError, RateLimit, bare_filename, now
from .local_video import local_video
from .media import is_url, same_target
from .preview import MAX_JPEG
from .preview_worker import PreviewWorker
from .queue_store import checked_ids


def _identify(p):
    if isinstance(p, dict):
        if p.keys() == {"id"}:
            return "", checked_ids([p["id"]], 1)[0]
        if p.keys() == {"room_session", "room_item_id"}:
            session, key = p["room_session"], p["room_item_id"]
            if (isinstance(session, str) and re.fullmatch("[0-9a-f]{24}", session)
                    and isinstance(key, str) and re.fullmatch("[1-9][0-9]{0,15}", key)
                    and int(key) < 2**53):
                return session, int(key)
    raise BridgeError("BAD_REQUEST", "请指定个人片单条目或当前房间条目")


def _source(bridge, session, key):
    room = None
    if session:
        room = bridge.plugins.get("sync")
        if not room or not room._in_room() or room._room_session != session:
            return None
        item = next((it for it in room.items if it.get("id") == key), None)
    else:
        item = bridge.store.get(key)
    if not item:
        return None
    if item.get("kind") == "url":
        uri = item.get("uri")
        if isinstance(uri, str) and not item.get("local_no_export") and bridge.trusted(uri):
            url = public_posters.public_key(uri)
            if url and bridge.trusted(url):
                return "url", url, None
        return None
    size, name = item.get("size"), item.get("name")
    if (item.get("kind") != "file" or type(size) is not int or size <= 0
            or not isinstance(name, str) or not bare_filename(name)):
        return None
    if room:
        # Never ask FileFinder to search for an untrusted room name. Only paths
        # explicitly shared by this client, with a unique alias and exact size.
        if item.get("by") != room.my_name:
            return None
        hits = {file for alias, file in room.finder._recent if alias == name.lower()}
        if len(hits) == 1:
            return "file", hits.pop(), size
    else:
        path = item.get("local_path")
        if isinstance(path, str) and os.path.basename(path) == name:
            return "file", path, size
    return None


def diary_source(bridge):
    """Freeze the confirmed playing source in memory, never a room suggestion.

    Prefer a cached public cover, even if the film outlasts the cache entry.
    A local file must still have the very same identity at archive time.
    """
    try:
        path = bridge.m.get("path")
        confirmed = bridge._share_source
        if (not path or not confirmed or confirmed[:2] != (bridge.entry, path)
                or bridge.entry is None or bridge.live_window.live or bridge.is_substitute()
                or bridge.m.get("vid") is False or getattr(bridge, "_poster_private", False)):
            return None
        original = confirmed[2]
        if is_url(original):
            key = public_posters.public_key(original)
            if key and bridge.trusted(original) and bridge.trusted(key):
                if bridge.item_id:
                    row = bridge.store.get(bridge.item_id)
                    if not row or row.get("local_no_export") or public_posters.public_key(row.get("uri")) != key:
                        return None
                return "url", key, public_posters.cached(key)
        elif (bridge._local_names and local_video(path) and local_video(original)
              and same_target(path, original)):
            info = os.lstat(path)
            if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                return "file", path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    except (OSError, AttributeError, BridgeError, TypeError, ValueError):
        pass
    return None


def _format(head):
    # Bind the decoder to a known video container. In particular, a renamed
    # playlist/EDL/concat or image sequence must not resolve a second source.
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    if head[4:8] == b"ftyp":
        return "mov"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi"
    if head.startswith(b"FLV\x01"):
        return "flv"
    if head.startswith(b"\x00\x00\x01\xba"):
        return "mpeg"
    if head.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c"):
        return "asf"
    if head.startswith(b".RMF"):
        return "rm"
    if head.startswith(b"OggS\x00"):
        return "ogg"
    if head[0:377:188] == b"GGG" or head[4:389:192] == b"GGG":
        return "mpegts"


def _readonly(path, flags):
    # On the desktop keep a read handle with no write/delete sharing until
    # the private decoder exits. Don't follow a swapped final reparse point.
    if os.name != "nt":
        return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0))
    import ctypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(path, 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise


def _inspect(path, size):
    if local_video(path) is None:
        return None, None
    stream = open(path, "rb", opener=_readonly)
    try:
        info = os.fstat(stream.fileno())
        if (info.st_size == size and info.st_nlink == 1 and stat.S_ISREG(info.st_mode)
                and local_video(path) and os.path.samestat(os.lstat(path), info)):
            fmt = _format(stream.read(512))
            if fmt:
                return stream, (fmt, path, info.st_dev, info.st_ino, size, info.st_mtime_ns)
    except OSError:
        pass
    stream.close()
    return None, None


def _jpeg(data):
    if (isinstance(data, bytes) and 4 < len(data) <= MAX_JPEG
            and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")):
        return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


class Posters:
    def __init__(self, executable):
        self.executable = executable
        self.active = {}
        self.archiving = {}
        self.local = OrderedDict()
        self.decode = asyncio.Semaphore(1)
        self.network = asyncio.Semaphore(2)
        self.rate = RateLimit(4, 12)
        self.closed = False

    def request(self, bridge, payload):
        key = _identify(payload)
        fallback = dict(payload, image=None)
        if self.closed:
            return fallback
        if key in self.active:
            return asyncio.shield(self.active[key])
        if len(self.active) >= 12 or not self.rate.allow(now()):
            return fallback
        task = asyncio.create_task(self._get(bridge, key, fallback))
        self.active[key] = task
        task.add_done_callback(lambda _: self.active.pop(key, None))
        return asyncio.shield(task)

    async def _get(self, bridge, key, result):
        # Off the serialized bridge command queue; do not delay playback or sync.
        try:
            source = _source(bridge, *key)
            if not source:
                return result
            kind, loc, size = source
            async with self.network if kind == "url" else self.decode:
                if self.closed or _source(bridge, *key) != source:
                    return result
                if kind == "url":
                    reply = await asyncio.to_thread(public_posters.fetch, loc)
                    image = _jpeg(reply[1]) if reply and reply[0] == "image/jpeg" else None
                elif self.executable:
                    image = await self._frame(loc, size)
                else:
                    image = None
            if image and not self.closed and _source(bridge, *key) == source:
                result["image"] = image
        except Exception:
            # Codec errors, OS errors and HTTP client exceptions can contain
            # filenames or URLs. All unavailable covers have the same response.
            pass
        return result

    def archive(self, source, store, key, notify):
        """Enqueue once after a successful save. Only the diary may install art."""
        if (self.closed or not source or not store.enabled or not isinstance(key, str)
                or not diary_posters.NAME.fullmatch(key + ".jpg") or key in self.archiving
                or len(self.archiving) >= 4):
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        task = loop.create_task(self._archive(source, store, key, notify))
        self.archiving[key] = task
        task.add_done_callback(lambda _: self.archiving.pop(key, None))
        return task

    async def _archive(self, source, store, key, notify):
        try:
            kind, loc, captured = source
            async with self.network if kind == "url" else self.decode:
                if not store.enabled:
                    return
                if kind == "url":
                    raw = captured
                    if not raw:
                        reply = await asyncio.to_thread(public_posters.fetch, loc)
                        raw = reply[1] if reply and reply[0] == "image/jpeg" else None
                elif kind == "file" and self.executable:
                    frame = await self._frame(loc, captured[2], captured)
                    raw = base64.b64decode(frame.partition(",")[2], validate=True) if frame else None
                else:
                    return
            # No room event or source identifier. The locked diary rechecks
            # that the ticket still exists and archiving is still allowed.
            image = diary_posters.clean(raw)
            if image and store.enabled and store.install_poster(key, image):
                notify()
        except Exception:
            # Optional art must neither interrupt playback nor log a source.
            pass

    async def _frame(self, path, size, expected=None):
        stream, stamp = await asyncio.to_thread(_inspect, path, size)
        if stamp is None:
            return None
        with stream:
            if expected and expected != stamp[2:]:
                return None
            return await self._decode(stamp)

    async def _decode(self, stamp):
        cached = self.local.get(stamp)
        if cached and cached[0] > now():
            self.local.move_to_end(stamp)
            return cached[1]
        worker = PreviewWorker(self.executable, stamp[1])
        worker.options.update({"demuxer-lavf-format": stamp[0], "ordered-chapters": "no",
                               "demuxer-lavf-o": "protocol_whitelist=none"})
        try:
            image = _jpeg(await worker.frame(.5))
        except Exception:
            image = None
        finally:
            await worker.close()
        self.local[stamp] = now() + (600 if image else 45), image
        self.local.move_to_end(stamp)
        while len(self.local) > 24:
            self.local.popitem(last=False)
        return image

    async def close(self):
        self.closed = True
        tasks = list(self.active.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # A stop triggered by shutdown may itself have just archived a film.
        if self.archiving:
            _, pending = await asyncio.wait(list(self.archiving.values()), timeout=.55)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        self.local.clear()
