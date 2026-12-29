"""On-demand, isolated mpv decoder for desktop timeline previews (Windows).

The desktop host's kill-on-close job also contains this child. The bridge
owns its normal lifetime and serializes requests for one selected source.
"""
from __future__ import annotations

import asyncio
import ctypes
import math
import os
import secrets
import subprocess

from .mpvipc import MpvIpc


_FLAGS = (
    "--no-config", "--load-scripts=no", "--ytdl=no", "--access-references=no",
    "--autoload-files=no", "--autocreate-playlist=no", "--sub-auto=no",
    "--no-sub", "--no-audio", "--audio-display=no", "--resume-playback=no",
    "--no-osc", "--no-load-stats-overlay", "--no-load-commands", "--media-controls=no",
    "--input-media-keys=no", "--no-terminal", "--pause", "--keep-open", "--idle=yes",
    "--vo=null", "--force-window=no", "--vd-lavc-threads=2", "--demuxer=lavf",
    "--cache=no", "--demuxer-max-bytes=2MiB", "--demuxer-max-back-bytes=0",
    "--demuxer-readahead-secs=0.1", "--network-timeout=2", "--curl-connect-timeout=2",
    "--curl-buffer-size=128KiB", "--curl-max-request-size=256KiB", "--curl-max-retries=0",
    "--hr-seek=yes", "--screenshot-jpeg-quality=74",
    "--vf=lavfi=[scale=192:108:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1]",
)

# Some older mpv builds have no curl options and reject the entire command
# line. Only the isolated poster decoder denies *all* nested protocols.
# Timeline previews (including URLs) retain every network limit.
_LOCAL_FLAGS = tuple(f for f in _FLAGS if not f.startswith("--curl-"))


def _pipe():
    return r"\\.\pipe\yqk-preview-" + secrets.token_hex(16)


async def _jpeg(ipc):
    # mpv can write a JPEG to a named pipe. A single local, nonblocking
    # inbound instance fits the entire small frame. No screenshot on disk.
    path = _pipe() + ".jpg"
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateNamedPipeW.restype = ctypes.c_void_p
    # FILE_FLAG_FIRST_PIPE_INSTANCE | PIPE_ACCESS_INBOUND, PIPE_REJECT_REMOTE_CLIENTS | PIPE_NOWAIT
    handle = ctypes.c_void_p(kernel.CreateNamedPipeW(path, 0x80001, 9, 1, 0, 65536, 0, None))
    if handle.value == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        await ipc.command("screenshot-to-file", path, "video", timeout=1)
        buf, size = ctypes.create_string_buffer(65536), ctypes.c_ulong()
        if not kernel.ReadFile(handle, buf, len(buf), ctypes.byref(size), None):
            raise ctypes.WinError(ctypes.get_last_error())
        data = buf.raw[:size.value]
        if len(data) > 42000 or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise ValueError("invalid preview image")
        return data
    finally:
        kernel.CloseHandle(handle)


class PreviewWorker:
    def __init__(self, executable, source, *, referrer=None, user_agent=None, vid=None):
        self.executable = executable
        self.source = os.fspath(source)
        self.options = {}
        if type(vid) is int and vid > 0:
            self.options["vid"] = str(vid)
        for name, value in (("referrer", referrer), ("user-agent", user_agent)):
            if value and not any(c in value for c in "\r\n\0"):
                self.options[name] = value
        self.proc = None
        self.ipc = MpvIpc(_pipe())
        self.ipc.on_event = self._event
        self.ready = asyncio.Event()
        self.closed = False
        self.failed = False
        self._decoding = None

    def _event(self, event):
        if event.get("event") == "playback-restart":
            self.ready.set()
        elif event.get("event") in ("end-file", "shutdown"):
            self.failed = True
            self.ready.set()

    async def _start(self, pos):
        # Pass neither the source nor the headers through the command line.
        offline = (self.options.get("demuxer-lavf-o") == "protocol_whitelist=none"
                   and os.path.isabs(self.source) and not self.source.startswith(("\\\\", "//")))
        flags = _LOCAL_FLAGS if offline else _FLAGS
        self.proc = await asyncio.create_subprocess_exec(
            self.executable, *flags, "--input-ipc-server=" + self.ipc.path,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        while self.proc.returncode is None:
            try:
                await self.ipc.connect(timeout=0)
                break
            except OSError:
                # The regular player tolerates a 200ms reconnect interval.
                # Here we only wait for a fresh local pipe on first hover.
                await asyncio.sleep(.01)
        else:
            raise RuntimeError("preview decoder exited")
        await self.ipc.command("loadfile", self.source, "replace", -1, dict(self.options, start=str(pos)))

    async def _decode(self, pos):
        self.ready.clear()
        first = self.proc is None
        if first:
            await self._start(pos)
        else:
            await self.ipc.command("seek", pos, "absolute+exact")
        # time-pos can have the requested value before any frame is ready.
        await self.ready.wait()
        if self.failed:
            raise RuntimeError("preview decoder unavailable")
        # An unavailable track silently falls back to another one in mpv.
        if first and "vid" in self.options and await self.ipc.get("vid") != int(self.options["vid"]):
            raise ValueError("preview track unavailable")
        actual = await self.ipc.get("time-pos")
        if actual is None or abs(actual - pos) > .5:
            raise ValueError("preview timestamp mismatch")
        return await _jpeg(self.ipc)

    async def frame(self, pos):
        """Return one JPEG. Discard the decoder after an interrupted seek."""
        if self.closed or self._decoding or os.name != "nt" or not math.isfinite(pos) or pos < 0:
            raise ValueError("invalid preview request")
        try:
            self._decoding = asyncio.create_task(self._decode(round(pos, 3)))
            return await asyncio.wait_for(self._decoding, timeout=4)
        except asyncio.CancelledError:
            await self.close()
            raise
        except Exception:
            # IPC errors may include the input URL or local filename.
            await self.close()
            raise RuntimeError("preview frame unavailable") from None
        finally:
            self._decoding = None

    async def close(self):
        if self.closed:
            return
        self.closed = True
        # The source can change while create_subprocess_exec is suspended,
        # before self.proc exists. Abort the spawn as well as any pending seek.
        task = self._decoding
        if task is not None and not task.done():
            task.cancel()
        self.ipc.on_event = None
        self.ipc.close()
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
            await self.proc.wait()
        if task is not None and not task.done():
            await asyncio.gather(task, return_exceptions=True)
