"""Compare forward cache caps with the same 6.5-second loopback outage.

Run with YQK_MPV pointing at the bundled mpv. No source file, GPU or sound
device needed. A single raw Y4M frame is reused to serve a 66.36 Mbps video.
"""
import asyncio
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from queue_adapter import SRC
from yqk.common import now
from yqk.mpvipc import MpvIpc

HEADER = b"YUV4MPEG2 W640 H360 F24:1 Ip A1:1 C420jpeg\n"
FRAME = b"FRAME\n" + bytes([120]) * (640 * 360 * 3 // 2)
SIZE = len(HEADER) + 120 * 24 * len(FRAME)


async def measure(root, limit):
    blocked_until = 0

    async def serve(reader, writer):
        try:
            request = (await reader.readuntil(b"\r\n\r\n")).lower()
            span = re.search(rb"range: bytes=(\d+)-(\d*)", request)
            pos = int(span[1]) if span else 0
            end = min(SIZE, int(span[2]) + 1) if span and span[2] else SIZE
            status = ("206 Partial Content\r\nContent-Range: bytes %d-%d/%d" %
                      (pos, end - 1, SIZE)) if span else "200 OK"
            writer.write(("HTTP/1.1 %s\r\nAccept-Ranges: bytes\r\nConnection: close\r\n"
                          "Content-Length: %d\r\n\r\n" % (status, end - pos)).encode())
            while pos < end:
                if now() < blocked_until:
                    await asyncio.sleep(max(0, blocked_until - now()))
                if pos < len(HEADER):
                    block = HEADER[pos:end]
                else:
                    offset = (pos - len(HEADER)) % len(FRAME)
                    block = FRAME[offset:offset + min(end - pos, 65536)]
                writer.write(block)
                await writer.drain()
                pos += len(block)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    http = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with http:
        url = "http://127.0.0.1:%d/clip.y4m" % http.sockets[0].getsockname()[1]
        pipe = (r"\\.\pipe\yqk-cache-" + secrets.token_hex(10) if os.name == "nt"
                else str(root / ("cache-%d.sock" % limit)))
        mpv = MpvIpc(pipe)
        exe = Path(os.environ.get("YQK_MPV") or SRC / "packaging/deps/mpv.exe").resolve()
        child = subprocess.Popen([str(exe), "--no-config", "--load-scripts=no", "--ytdl=no",
                                  "--no-audio", "--idle=yes", "--vo=null", "--no-terminal",
                                  "--input-ipc-server=" + pipe, "--network-timeout=10",
                                  "--curl-buffer-size=1MiB", "--curl-max-request-size=4MiB",
                                  "--cache-secs=15", "--demuxer-max-back-bytes=8MiB",
                                  "--demuxer-max-bytes=%dMiB" % limit],
                                 cwd=root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            await mpv.connect(timeout=5)
            events = []
            started = asyncio.Event()

            def observe(event):
                if event.get("event") == "playback-restart":
                    started.set()
                if event.get("name") == "paused-for-cache":
                    events.append((now(), bool(event.get("data"))))

            mpv.on_event = observe
            await mpv.observe("paused-for-cache")
            await mpv.command("loadfile", url, "replace")
            await asyncio.wait_for(started.wait(), 5)
            await asyncio.sleep(1)
            state = await mpv.get("demuxer-cache-state")
            assert state and state["fw-bytes"] > 0
            pos = await mpv.get("time-pos")
            start = now()
            blocked_until = start + 6.5
            await asyncio.sleep(8)
            end_pos = await mpv.get("time-pos")
            events.append((now(), False))
            wait = sum(max(0, b - max(a, start)) for (a, paused), (b, _) in zip(events, events[1:]) if paused)
            print(json.dumps(dict(cap_mib=limit, prefetch_s=state["cache-duration"],
                                  forward_bytes=state["fw-bytes"], outage_s=6.5,
                                  cache_pause_s=round(wait, 3), advanced_s=round(end_pos - pos, 3))),
                  flush=True)
        finally:
            mpv.send_nowait("quit")
            mpv.close()
            try:
                await asyncio.to_thread(child.wait, 3)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(3)


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-cache-") as work:
        for limit in (32, 64):
            await measure(Path(work), limit)


if __name__ == "__main__":
    asyncio.run(main())
