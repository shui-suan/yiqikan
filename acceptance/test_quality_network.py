"""Real mpv, four delayed-open video tracks and a loopback HTTP origin.

No vendor accounts, signed URLs or external playlists. Run with YQK_MPV
set to the portable binary. --measure also runs on the unmodified baseline.
"""
import argparse
import asyncio
import json
from pathlib import Path
import re
import subprocess
import tempfile

from test_room_stall import FLAGS, MPV, Server, client, now, until


def clips(root):
    for h in (360, 270, 216, 180):
        target = root / ("%d.mkv" % h)
        subprocess.run([MPV, "--no-config", "--load-scripts=no", "--no-audio",
                        "--frames=900", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=31,keyint=15,threads=2",
                        "--of=matroska", "--o=" + str(target),
                        "av://lavfi:testsrc2=size=%dx%d:rate=15:duration=60" % (h * 16 // 9, h)],
                       cwd=root, capture_output=True, check=True, timeout=40, creationflags=FLAGS)
        yield h, target.read_bytes()


class Tracks:
    def __init__(self, files):
        self.files = files
        self.opens = self.slow = 0
        self.wedged = asyncio.Event()
        self.resume = asyncio.Event()

    def manifest(self):
        # Same delayed-open demux path used by all_formats on a watch page.
        tracks = []
        for i, (h, _) in enumerate(self.files, 1):
            url = self.url + str(i)
            tracks.append("!no_clip;!no_chapters;!delay_open,media_type=video,codec=%%4%%h264,"
                          "w=%d,h=%d,fps=15;!track_meta,title=%%0%%,byterate=90000,program_id=0;"
                          "%%%d%%%s,length=60;" % (h * 16 // 9, h, len(url), url))
        return ("# mpv EDL v0\n" + "!new_stream;".join(tracks)).encode()

    async def serve(self, reader, writer):
        try:
            req = (await reader.readuntil(b"\r\n\r\n")).decode("latin1").lower()
            private = "user-agent: guest" in req
            if " /watch.edl " in req:
                body = self.manifest()
                self.opens += private
                writer.write(("HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                              "Connection: close\r\nContent-Length: %d\r\n\r\n" % len(body)).encode() + body)
                await writer.drain()
                return
            vid = int(re.search(r"/watch.edl(\d+)", req)[1])
            data = self.files[vid - 1][1]
            m = re.search(r"range: bytes=(\d+)-(\d*)", req)
            pos = int(m[1]) if m else 0
            end = min(len(data), int(m[2]) + 1 if m and m[2] else len(data))
            if private and vid == 2:
                self.slow += 1
                await asyncio.sleep(1.25)
            status = ("206 Partial Content\r\nContent-Range: bytes %d-%d/%d"
                      % (pos, end - 1, len(data))) if m else "200 OK"
            writer.write(("HTTP/1.1 %s\r\nContent-Type: video/x-matroska\r\nAccept-Ranges: bytes\r\n"
                          "Content-Length: %d\r\nConnection: close\r\n\r\n" % (status, end-pos)).encode())
            while pos < end:
                if private and vid == 4 and 128 * 1024 <= pos < len(data) // 3:
                    self.wedged.set()
                    await self.resume.wait()
                stop = min(end, pos + 32768)
                writer.write(data[pos:stop])
                await writer.drain()
                pos = stop
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


async def change(b, vid):
    result = asyncio.get_running_loop().create_future()

    async def apply():
        try:
            result.set_result(await b.command("control.quality", {"entry": b.entry, "id": vid}, "entry:desktop"))
        except Exception as exc:
            result.set_exception(exc)

    b.post(apply)
    await asyncio.wait_for(result, 3)


async def exercise(host, guest, room, tracks, mode, measure):
    if mode == "private":
        opening = await guest.command("open", {"input": tracks.url}, "entry:desktop")
        await asyncio.wait_for(opening, 6)
        await until(lambda: guest.frame_ready)
        saved = guest.item_id
        assert saved and guest.plugins["sync"].private
    else:
        await host.plugins["sync"].on_call("add", {"input": tracks.url, "play": True})
        await until(lambda: host.frame_ready and guest.frame_ready)
        await host.command("control.play", {"scope": "room"}, "entry:desktop")
    await until(lambda: (guest.pos or 0) > .1)
    entry = guest.entry
    before = await guest.mpv.get("time-pos")
    revision = room.rev
    assert [t["height"] for t in (await guest._qualities())["tracks"]] == [360, 270, 216, 180]
    writes = []
    original = guest.mpv.command

    async def count(*args, **kwargs):
        if args[:2] == ("set_property", "vid"):
            writes.append(args[2])
        return await original(*args, **kwargs)

    guest.mpv.command = count
    started = now()
    if mode == "burst":
        for vid in [2, 1, 3] * 10:
            await change(guest, vid)
            await asyncio.sleep(.04)
        await until(lambda: guest.m.get("vid") == 3 and guest.m.get("height") == 216)
        await until(lambda: guest._quality.active is None, 13)
        end = await guest.mpv.get("time-pos")
        print(json.dumps(dict(mode=mode, writes=writes, slow_fetches=tracks.slow,
                              seconds=round(now() - started, 3), progress=round(end - before, 3))))
        if not measure:
            assert writes == [3] and tracks.slow == 0, (writes, tracks.slow)
            assert entry == guest.entry and end > before + .5
    else:
        await change(guest, 4)
        await until(lambda: tracks.wedged.is_set() and guest.m.get("paused-for-cache"), 10)
        frozen = await guest.mpv.get("time-pos")
        try:
            await until(lambda: guest.frame_ready and (guest.pos or 0) > frozen + .8
                        and not guest.m.get("paused-for-cache"), 19)
        except asyncio.TimeoutError:
            if not measure:
                raise
        end = await guest.mpv.get("time-pos")
        print(json.dumps(dict(mode=mode, writes=writes, opens=tracks.opens, seconds=round(now()-started, 3),
                              frozen=round(frozen, 3), end=round(end, 3), stalled=guest.m.get("paused-for-cache"))))
        if not measure:
            assert 1 <= tracks.opens <= 2 and end > frozen + .5
            assert guest.m["vid"] == 1 and guest.m["height"] == 360
            if mode == "private":
                assert guest.plugins["sync"].private and guest.item_id == saved
                assert len(guest.store.load()["items"]) == 1
                assert not host.frame_ready and not room.items and room.rev == revision
                return
            await until(lambda: guest.plugins["sync"]._on_current() and not guest.plugins["sync"].after_load)
            await asyncio.sleep(1)
            assert abs(await guest.mpv.get("time-pos") - await host.mpv.get("time-pos")) < .65
    assert not room.paused and room.rev == revision
    assert guest.plugins["sync"]._on_current() and host.plugins["sync"]._on_current()
    assert not guest.store.load()["items"]


async def run(folder, files, mode, measure):
    folder.mkdir()
    tracks = Tracks(files)
    http = await asyncio.start_server(tracks.serve, "127.0.0.1", 0)
    tracks.url = "http://127.0.0.1:%d/watch.edl" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(folder, "host", server.port) as (host, _), \
                    client(folder, "guest", server.port) as (guest, _):
                try:
                    await exercise(host, guest, server.rooms["test"], tracks, mode, measure)
                finally:
                    tracks.resume.set()
        finally:
            await server.stop()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--mode", choices=("burst", "block", "private"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-net-quality-") as tmp:
        root = Path(tmp)
        files = list(clips(root))
        modes = ["burst", "block"] if args.measure else ["burst", "block", "private"]
        for mode in [args.mode] if args.mode else modes:
            await run(root / mode, files, mode, args.measure)


if __name__ == "__main__":
    asyncio.run(main())
