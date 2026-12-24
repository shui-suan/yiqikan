"""Optional, process-local hover thumbnails for the current desktop entry."""
from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
import os
import re

from .common import BridgeError, as_pos, now
from .media import is_trusted, is_url, host_of

# 42 kB JPEG + base64 + the response wrapper fits the 64 KiB bridge frame.
MAX_JPEG = 42000
CACHE_SIZE = 32
IDLE_SECONDS = 6
LOCAL_INTERVAL, ONLINE_INTERVAL = .10, .35

# mpv's ytdl_hook all_formats builds EDLs with byte-counted media URLs.
# Read only a single whole video track from a recognized extractor. Neither
# the EDL itself nor its options ever become decoder input.
_SITES = (
    (("bilibili.com", "b23.tv"), ("bilivideo.com", "bilivideo.cn", "bilibili.com", "hdslb.com"),
     "https://www.bilibili.com/"),
    (("youtube.com", "youtu.be"), ("googlevideo.com",), "https://www.youtube.com/"),
)
_TRACK = re.compile(rb"(?:^|;)!delay_open,media_type=video,([^;]{1,512});"
                    rb"(?:!track_meta,[^;]{0,1024};)?%([0-9]{1,5})%")


def _http(url):
    return (is_url(url) and len(url) <= 16384 and url == url.strip() and host_of(url)
            and not any(c in url for c in "\r\n\0\\") and "@" not in url.split("/", 3)[2])


def _video_url(stream, domains):
    if not isinstance(stream, str) or len(stream) > 512 * 1024:
        return None
    if _http(stream) and is_trusted(stream, domains):
        return stream
    if not stream.startswith("edl://"):
        return None
    data = stream[6:].encode("utf-8")
    best = None
    for track in _TRACK.finditer(data):
        end = track.end() + int(track[2])
        if data[end:end+1] not in (b",", b";", b""):
            continue
        size = re.search(rb"(?:^|,)h=(\d{1,5})(?:,|$)", track[1])
        if not size or end > len(data):
            continue
        try:
            url = data[track.end():end].decode("utf-8")
        except UnicodeDecodeError:
            continue
        height = int(size[1])
        if height >= 120 and _http(url) and is_trusted(url, domains):
            if best is None or height < best[0]:
                best = height, url
    return best[1] if best else None


async def _source(mpv, entry, path, vid):
    # Never run a new page extractor, forward cookies or use a URL supplied
    # by the UI. Ask only the current player, and guard native entry changes.
    if not await mpv.get("seekable"):
        return None
    options = {}
    if is_url(path):
        if not _http(path):
            return None
        stream = await mpv.get("stream-path")
        if stream == path:
            options["vid"] = vid
        else:
            for pages, domains, referer in _SITES:
                if is_trusted(path, pages):
                    stream = _video_url(stream, domains)
                    if not stream:
                        return None
                    options["referrer"] = referer
                    agent = await mpv.get("user-agent")
                    if isinstance(agent, str) and 0 < len(agent) <= 512 and agent.isprintable():
                        options["user_agent"] = agent
                    break
            else:
                if not _http(stream) or host_of(stream) != host_of(path):
                    return None
                options["vid"] = vid
        path = stream
    else:
        # The desktop normalizes local opens to absolute paths. Reject
        # arbitrary protocols, device paths and redirected network shares.
        if not os.path.isabs(path) or path.startswith(("\\\\", "//")):
            return None
        options["vid"] = vid
    index = await mpv.get("playlist-pos")
    if type(index) is not int or index < 0 or await mpv.get("playlist/%d/id" % index) != entry:
        return None
    return path, options


def _key(b):
    path, vid = b.m.get("path"), b.m.get("vid")
    if (not isinstance(path, str) or not path or type(vid) is not int or vid <= 0 or not b.frame_ready or b.loading
            or not b._share_source or b._share_source[:2] != (b.entry, path)
            or b._quality.active is not None):
        return None
    return b.entry, path, vid


class Previews:
    """One bounded reader per player. Never await decoding on the bridge queue."""
    def __init__(self, executable):
        self.executable = executable
        self.key = self.worker = self.task = self.timer = None
        self.frames = OrderedDict()
        self.retry_at = self.next_at = 0
        self.closing = set()

    def _retire(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.worker is not None:
            task = asyncio.ensure_future(self.worker.close())
            self.worker = None
            self.closing.add(task)
            task.add_done_callback(self.closing.discard)

    def clear(self):
        self.key = None
        self.frames.clear()
        self.retry_at = self.next_at = 0
        self.suspend()

    def suspend(self):
        """Yield bandwidth immediately, keeping already decoded frames."""
        if self.task is None:
            self._retire()
        else:
            self.task.cancel()  # finish() retires a cancelled reader

    async def close(self):
        self.clear()
        if self.task is not None:
            await asyncio.gather(self.task, return_exceptions=True)
        if self.closing:
            await asyncio.gather(*self.closing, return_exceptions=True)

    def request(self, b, args):
        if not isinstance(args, dict):
            raise BridgeError("BAD_REQUEST", "预览参数无效")
        entry, pos = args.get("entry"), args.get("pos")
        if (set(args) != {"entry", "pos"} or type(entry) is not int or type(pos) is not int
                or not 0 <= pos < 10_000_000):
            raise BridgeError("BAD_REQUEST", "预览位置无效")
        result = {"entry": entry, "pos": pos, "image": None}
        key = _key(b)
        duration = as_pos(b.m.get("duration"))
        if not key or entry != b.entry or not duration or pos >= duration:
            return result
        if self.key != key:
            self.clear()
            self.key = key
        key = self.key  # identity also guards against clearing then reopening the same file
        if pos in self.frames:
            self.frames.move_to_end(pos)
            return dict(result, image=self.frames[pos])
        remote = is_url(key[1])
        if (self.task is not None or now() < self.retry_at
                or (remote and (b.seek_stalled or b.m.get("paused-for-cache")))):
            return result
        if self.timer:
            self.timer.cancel()
            self.timer = None
        reply = asyncio.get_running_loop().create_future()

        async def capture():
            if self.worker is None:
                source = await _source(b.mpv, *key)
                if not source or _key(b) != key:
                    return None
                if remote and (b.seek_stalled or b.m.get("paused-for-cache")):
                    return None
                from .preview_worker import PreviewWorker
                self.worker = PreviewWorker(self.executable, source[0], **source[1])
            return await self.worker.frame(pos)

        async def read():
            await asyncio.sleep(max(0, self.next_at - now()))
            self.next_at = now() + (ONLINE_INTERVAL if remote else LOCAL_INTERVAL)
            if _key(b) != key or (remote and (b.seek_stalled or b.m.get("paused-for-cache"))):
                return None
            return await asyncio.wait_for(capture(), 3 if remote else 2)

        def finish(task):
            self.task = None
            try:
                jpeg = task.result()
                if (self.key is key and key == _key(b) and isinstance(jpeg, bytes)
                        and 4 < len(jpeg) <= MAX_JPEG and jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")):
                    image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
                    result["image"] = self.frames[pos] = image
                    if len(self.frames) > CACHE_SIZE:
                        self.frames.popitem(last=False)
            except (Exception, asyncio.CancelledError):
                # Optional work. Do not log a filename, signed URL, or decoder error.
                pass
            if result["image"]:
                self.timer = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._retire)
            else:
                if self.key is key and not task.cancelled():
                    self.retry_at = now() + (5 if remote else 1)
                self._retire()
            if not reply.done():
                reply.set_result(result)

        self.task = asyncio.ensure_future(read())
        self.task.add_done_callback(finish)
        return reply
