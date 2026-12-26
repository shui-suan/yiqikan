"""Recognize a moving media window without a second request to the origin.

The duration property of mpv's HLS demuxer can be the changing end of the
current buffer. Availability of seeking and a positive duration are not
proof that a stream has a stable origin. Do not label a slow movie as live
solely because its duration has not arrived yet.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from .common import as_int, as_pos, live_page, now
from .media import is_url

EDGE_DELAY = 3.0
RECOVERY_INTERVAL = 30.0


def probe_before_start(target):
    """A saved film position can point far beyond a moving playlist's edge."""
    if not is_url(target):
        return False
    try:
        parts = urlsplit(target)
    except ValueError:
        return False
    path = parts.path.rstrip("/").lower()
    if path.endswith((".m3u8", ".mpd", ".ts", ".flv")):
        return True
    if "." in path.rsplit("/", 1)[-1]:
        return False
    # Preserve native single-file start for the recognized watch pages.
    # An extensionless CDN path, including one with a query, can serve HLS.
    return not (parts.hostname == "www.bilibili.com" and path.startswith(("/video/", "/bangumi/play/"))
                or parts.hostname == "www.youtube.com" and path == "/watch")


class LiveWindow:
    def __init__(self):
        self.live = False
        self._duration = None
        self.opening_offset = None
        self._buffering_at = None
        self._dry = None
        self.paused_at = None

    def pause(self, paused):
        if not paused:
            self.paused_at = None
        elif self.paused_at is None:
            self.paused_at = now()
            self._buffering_at = self._dry = None

    def stale(self):
        return self.paused_at is not None and now() - self.paused_at >= EDGE_DELAY

    def buffering(self, value, eligible):
        """A real playback outage, never a pre-roll, user pause or quality change."""
        if not self.live or not eligible or self.paused_at is not None or value is None:
            self._buffering_at = self._dry = None
        elif value:
            if self._buffering_at is None:
                self._buffering_at = now()
        elif self._buffering_at is not None:
            start, self._buffering_at = self._buffering_at, None
            self._dry = None
            return now() - start >= EDGE_DELAY
        return False

    async def stalled(self, mpv):
        """One lost segment can keep paused-for-cache true indefinitely.

        Only sample on the existing 1s tick after a prolonged outage. Give a
        slowly refilling cache time to finish and never infer a stall from
        a missing sample, an idle reader or a stream ending normally.
        """
        if self._buffering_at is None or now() - self._buffering_at < EDGE_DELAY:
            return False
        try:
            state = await asyncio.wait_for(mpv.get("demuxer-cache-state"), .15)
        except asyncio.TimeoutError:
            state = None
        if (not isinstance(state, dict) or state.get("underrun") is not True
                or state.get("idle") is not False or state.get("eof") is not False
                or state.get("eof-cached") or as_int(state.get("fw-bytes")) != 0):
            self._dry = None
            return False
        sample = (as_pos(state.get("cache-end")), as_int(state.get("total-bytes")))
        if None in sample or sample[1] < 0:
            self._dry = None
        elif not self._dry or sample != self._dry[0]:
            self._dry = (sample, now())
        else:
            return now() - self._dry[1] >= EDGE_DELAY
        return False

    async def identify(self, mpv, path):
        if not is_url(path or ""):
            return
        if live_page(path):
            self.live = True
            return
        # Playback and room events share a serial IPC queue. Optional
        # detection must never consume mpv's full per-property timeout.
        try:
            await asyncio.wait_for(self._probe(mpv), .35)
        except asyncio.TimeoutError:
            return

    async def _probe(self, mpv):
        fmt = await mpv.get("file-format")
        if not isinstance(fmt, str):
            return
        fmt = fmt.split(",", 1)[0].lower()
        if fmt not in ("hls", "dash", "mpegts", "flv"):
            return
        duration = as_pos(await mpv.get("duration"))
        if not duration:
            # Timeless HLS/DASH or an open-ended transport. An ordinary
            # seekable FLV/TS file may still be acquiring its index.
            self.live = (fmt in ("hls", "dash") or await mpv.get("seekable") is False
                         or await mpv.get("partially-seekable") is True)
            return
        if fmt not in ("hls", "dash"):
            return
        self._duration = duration
        # mpv often starts three segments from the edge. A genuine resume
        # or --start offset is not evidence of a sliding window.
        start = await mpv.get("start")
        if start not in (None, "none", 0):
            return
        cache = await mpv.get("demuxer-cache-state")
        if not isinstance(cache, dict):
            return
        if cache.get("eof") or cache.get("eof-cached"):
            self._duration = None
            return
        ranges = cache.get("seekable-ranges")
        end = as_pos(cache.get("cache-end"))
        if not end or abs(duration - end) > .75 or not isinstance(ranges, list):
            return
        if ranges:
            if not all(isinstance(r, dict) and as_pos(r.get("start")) is not None
                       and r["start"] < end for r in ranges):
                return
            first = min(r["start"] for r in ranges)
        elif (fmt == "hls" and cache.get("idle") is False and cache.get("eof") is False
              and abs(duration - end) < .005):
            # A long GOP may not have a second keyframe when file-loaded
            # fires. mpv has already selected the initial segment, but
            # cannot expose a seekable interval until more data arrives.
            first = as_pos(await mpv.get("time-pos"))
            if first is None or first >= end:
                return
        else:
            return
        rolling = cache.get("bof-cached") is False and first > .5
        # With 3 or 4 segments mpv can mark the start as cached. The
        # duration then tracks the last buffered PTS exactly, the reader
        # is active and a sliding sequence has an offset from stream zero.
        if (not rolling and fmt == "hls" and cache.get("bof-cached") is True
                and cache.get("idle") is False and cache.get("eof") is False
                and abs(duration - end) < .005):
            rolling = (as_pos(await mpv.get("demuxer-start-time")) or 0) > .5
        if rolling:
            self.live = True
            # A late-joining protocol-1 client still tries to seek on load.
            # Tell it where mpv naturally opens a fresh window, never a PTS
            # from our playing session. Ignore implausibly long DVR windows.
            if .5 < first <= 120:
                self.opening_offset = round(first, 3)

    def grew(self, value):
        # Short windows may have fewer than three segments when first
        # opened. Do not compare an old property's last value across files.
        duration = as_pos(value)
        if not self.live and self._duration and duration and duration >= self._duration + .75:
            self.live = True
            return True
        return False
