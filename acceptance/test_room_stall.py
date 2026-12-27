"""Two real headless mpv desktop clients, one blocked loopback HTTP response.

Run: YQK_MPV=<bundled mpv> python -B acceptance/test_room_stall.py
Use YQK_SOURCE=<checkout> and YQK_STALL_CACHE=32MiB for the Test18 Core baseline.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

from queue_adapter import SRC
from yqk.bridge import Bridge
from yqk.common import now
from yqk.config import Config
from yqk.server import Server

MPV = os.environ.get("YQK_MPV") or shutil.which("mpv") or str(SRC / "packaging/deps/mpv.exe")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CACHE = os.environ.get("YQK_STALL_CACHE", "64MiB")


async def until(cond, seconds=6):
    async def poll():
        while not cond():
            await asyncio.sleep(.02)
    await asyncio.wait_for(poll(), seconds)


async def submit(b, kind, **args):
    result = asyncio.get_running_loop().create_future()

    async def work():
        try:
            result.set_result(await b.command(kind, args, "entry:desktop"))
        except Exception as error:
            result.set_exception(error)

    b.post(work)
    answer = await asyncio.wait_for(result, 4)
    if asyncio.isfuture(answer):
        answer = await asyncio.wait_for(answer, 12)
    if isinstance(answer, Exception):
        raise answer
    return answer


def make_clip(root):
    video = root / "test.mkv"
    subprocess.run([MPV, "--no-config", "--no-audio", "--load-scripts=no", "--frames=600", "--ovc=libx264",
                    "--ovcopts=preset=ultrafast,crf=23,keyint=15", "--of=matroska", "--o=" + str(video),
                    "av://lavfi:testsrc2=size=640x360:rate=15:duration=40"],
                   cwd=root, capture_output=True, check=True, timeout=60, creationflags=FLAGS)
    return video.read_bytes()


class Stream:
    def __init__(self, clip):
        self.clip = clip
        self.resume = asyncio.Event()
        self.blocked = asyncio.Event()

    async def serve(self, reader, writer):
        try:
            request = (await reader.readuntil(b"\r\n\r\n")).decode("latin1").lower()
            slow = "user-agent: guest" in request
            m = re.search(r"range: bytes=(\d+)-(\d*)", request)
            pos = int(m[1]) if m else 0
            end = min(len(self.clip), int(m[2]) + 1 if m and m[2] else len(self.clip))
            reply = ("206 Partial Content\r\nContent-Range: bytes %d-%d/%d" %
                     (pos, end - 1, len(self.clip))) if m else "200 OK"
            writer.write(("HTTP/1.1 %s\r\nContent-Type: video/x-matroska\r\nAccept-Ranges: bytes\r\n"
                          "Content-Length: %d\r\nConnection: close\r\n\r\n" % (reply, end - pos)).encode())
            while pos < end:
                # Let the guest decode ~2.4s, then block the old range only.
                if slow and 512 * 1024 <= pos < len(self.clip) // 3:
                    self.blocked.set()
                    await self.resume.wait()
                after = min(end, pos + 32768)
                writer.write(self.clip[pos:after])
                await writer.drain()
                pos = after
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


@asynccontextmanager
async def client(root, name, port, *, invitation=None, hall=False, bridge=Bridge, extra=(), control=False):
    root = root / name
    root.mkdir()
    pipe = (r"\\.\pipe\yiqikan-desktop-" + secrets.token_hex(12) if os.name == "nt"
            else str(root / "yiqikan-desktop-test.sock"))
    config = Config(dict(name=name, room="test", auto_connect="no" if invitation else "yes",
                         server="127.0.0.1:%d" % port,
                         trusted_domains="127.0.0.1", plugins="sync,hall" if hall else "sync", ready_at_start="yes"))
    proc = subprocess.Popen([MPV, "--no-config", "--load-scripts=no", "--no-terminal",
                             "--vo=null", "--no-audio", "--force-window=no", "--idle=yes", "--ytdl=no",
                             "--keep-open=yes", "--network-timeout=10", "--curl-buffer-size=1MiB",
                             "--curl-max-request-size=4MiB", "--cache-secs=15", "--demuxer-max-bytes=" + CACHE,
                             "--demuxer-max-back-bytes=8MiB", "--user-agent=" + name,
                             "--input-ipc-server=" + pipe, *extra], cwd=root, creationflags=FLAGS)
    b = bridge(pipe, config, script_dir=str(root), data_dir=str(root), control=bool(invitation or control))

    # Count commands sent by the bridge, not mpv's internal decoder events.
    seeks = []
    real = b.mpv.command

    async def track(*args, **kwargs):
        if args[0] == "seek":
            seeks.append(now())
        return await real(*args, **kwargs)

    b.mpv.command = track
    task = asyncio.create_task(b.run())
    try:
        if invitation:
            await until(lambda: task.done() or "sync" in b.plugins)
            if task.done():
                task.result()
            b.post(b.plugins["sync"].on_call, "room.join", {"invitation": invitation, "name": name})
        await until(lambda: task.done() or "sync" in b.plugins and b.plugins["sync"]._in_room()
                    and b.plugins["sync"]._room_session)
        if task.done():
            task.result()
        assert b.plugins["sync"]._desktop
        yield b, seeks
    finally:
        b.mpv.send_nowait("quit")
        try:
            await asyncio.wait_for(task, timeout=3)
        finally:
            b.mpv.close()
            if proc.poll() is None:
                proc.terminate()
            await asyncio.to_thread(proc.wait, timeout=3)


async def exercise(host, guest, seeks, room, url, stream, mode):
    await host.plugins["sync"].on_call("add", {"input": url, "play": True})
    await until(lambda: host.frame_ready and guest.frame_ready)
    await host.command("control.play", {"scope": "room"}, "entry:desktop")
    await until(lambda: stream.blocked.is_set() and guest.m.get("paused-for-cache") and
                (guest.pos or 0) > .5, 10)
    revision = room.rev
    seeks.clear()
    await asyncio.sleep(1.2)
    assert not seeks and not room.paused
    assert (room.members["guest"].report or {}).get("buffering"), "guest stall not reported"
    assert not host.m.get("paused-for-cache")
    frozen = await guest.mpv.get("time-pos")
    command_at = now()
    if mode == "seek":
        await host.command("control.seek", {"scope": "room", "pos": 27}, "entry:desktop")
    elif mode == "pause":
        await host.command("control.pause", {"scope": "room"}, "entry:desktop")

    # More than two regular sync ticks. Neither a stall nor a pending seek
    # should cause every tick to seek again or to move the host.
    await asyncio.sleep(3)
    before = len(seeks)
    paused = await guest.mpv.get("pause")
    # A slow seek can clear paused-for-cache before the decoder has a frame.
    # Check the server's public report and what the other viewer actually sees.
    seeking = await guest.mpv.get("seeking")
    pos = await guest.mpv.get("time-pos")
    pending = mode == "seek" and seeking and pos is not None and abs(pos - 27) < .3
    cached_pause = guest.m.get("paused-for-cache")
    public = room.members["guest"].public()
    sync = host.plugins["sync"]
    status = next(m["status"] for m in sync.get_ui_state()["members"] if m["name"] == "guest")
    guest_lag = "guest" in sync.lags
    resume = now()
    stream.resume.set()
    samples = []
    while now() - resume < 2.8:
        a, b, seeking = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"),
                                             guest.mpv.get("seeking"))
        t = now()
        # While seeking, time-pos can already show the destination even
        # though the HTTP read is stuck and no frame has been displayed.
        stalled = seeking or guest.m.get("paused-for-cache")
        samples.append((t - resume, room.pos_now(t), a, b, stalled, guest.m.get("pause")))
        await asyncio.sleep(.04)
    first = next((dt for dt, pos, _, b, stalled, _ in samples
                  if not stalled and b is not None and abs(pos - b) < .3), None)
    end = samples[-1]
    step = end[3] - next(b for dt, _, _, b, _, _ in samples if dt > end[0] - 1)
    # Pausing during a stall should never play the old content while waiting
    # for the next heartbeat. A seek directly to the paused PTS is expected.
    old_frames = sum(1 for _, pos, _, b, stalled, _ in samples
                     if mode == "pause" and not stalled and b is not None and frozen + .15 < b < pos - .15)
    report = dict(mode=mode, cache=CACHE, rev_delta=room.rev - revision, paused_before_resume=paused,
                  seeks_before_resume=before, seeks=len(seeks),
                  old_frame_samples=old_frames, pending_seek=pending, cache_pause=cached_pause,
                  guest_status=status, guest_lag_included=guest_lag,
                  command_to_seek_ms=round((seeks[0] - command_at) * 1000, 2) if mode == "seek" and seeks else None,
                  resume_to_aligned_ms=round(first * 1000) if first is not None else None,
                  room_s=round(end[1], 3), host_s=end[2], guest_s=end[3], guest_last_s=round(step, 3))
    print(json.dumps(report), flush=True)
    assert room.rev == revision + (mode != "natural") and room.paused == (mode == "pause")
    assert paused == room.paused, "room pause did not reach the buffering client"
    assert before <= 1 and len(seeks) <= (2 if mode == "seek" else 1)
    if mode == "seek":
        assert before == 1, "explicit room seek ignored while buffering"
    if pending or mode == "natural":
        assert public["buffering"] and not public["synced"], "guest waiting on bytes shown as playing"
        assert status == "buffering" and not guest_lag
    assert not room.members["guest"].public()["buffering"], "guest stall status stuck after recovery"
    assert first is not None and first < 1.5
    assert old_frames == 0
    for dt, pos, a, b, stalled, local_pause in samples:
        assert local_pause == room.paused
        assert abs(pos - a) < .3
        if dt > 1.5:
            assert not stalled and abs(pos - b) < .3
    if room.paused:
        assert abs(step) < .1
    else:
        assert .75 < step < 1.25, "guest time-pos settled but playback did not resume"


async def run(root, clip, mode):
    root.mkdir()
    stream = Stream(clip)
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    url = "http://127.0.0.1:%d/test.mkv" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port) as (host, _), \
                    client(root, "guest", server.port) as (guest, seeks):
                try:
                    await exercise(host, guest, seeks, server.rooms["test"], url, stream, mode)
                finally:
                    stream.resume.set()
        finally:
            await server.stop()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = ("natural", "pause", "seek")
    parser.add_argument("--mode", choices=modes)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-stall-") as tmp:
        root = Path(tmp)
        clip = make_clip(root)
        for mode in ([args.mode] if args.mode else modes):
            await run(root / mode, clip, mode)


if __name__ == "__main__":
    asyncio.run(main())
