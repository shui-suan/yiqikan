"""Headless desktop preview acceptance. Set YQK_MPV and YQK_CHECK_VIDEO to the bundled files."""
import asyncio
import base64
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import tempfile

from test_room_stall import MPV, SRC, Server, Stream, client, now, until
from yqk.preview import IDLE_SECONDS, Previews


class Ranges(Stream):
    """Record only the byte intervals requested on our loopback fixture."""
    def __init__(self, clip):
        super().__init__(clip)
        self.resume.set()
        self.offsets = []

    async def serve(self, reader, writer):
        # Replay the same header to Stream so it serves the actual requested bytes.
        headers = asyncio.StreamReader()
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            interval = re.search(rb"range: bytes=(\d+)-", head, re.I)
            if interval:
                self.offsets.append(int(interval[1]))
            headers.feed_data(head)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        headers.feed_eof()
        await super().serve(headers, writer)


async def command(player, name, **payload):
    result = await player.command(name, payload, "entry:desktop")
    return await asyncio.wait_for(result, 6) if inspect.isawaitable(result) else result


async def frame(player, pos):
    started = now()
    entry = player.entry
    reply = await command(player, "playback.preview", entry=entry, pos=pos)
    assert set(reply) == {"entry", "pos", "image"} and reply["entry"] == entry and reply["pos"] == pos
    prefix = "data:image/jpeg;base64,"
    image = reply["image"]
    assert isinstance(image, str) and image.startswith(prefix), ("preview unavailable", pos)
    raw = base64.b64decode(image[len(prefix):], validate=True)
    assert len(raw) > 512 and raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")
    for private in (player.m["path"], player.script_dir):
        assert private not in image and private.encode() not in raw, "source or local path in response"
    return hashlib.sha256(raw).hexdigest(), round((now() - started) * 1000, 1)


async def exercise(host, guest, host_seeks, guest_seeks, room, video, stream, url):
    # test_room_stall.client runs from an empty temp folder, not the installed app tree.
    host._previews = Previews(MPV)
    await command(host, "open", input=str(video))
    await until(lambda: host.frame_ready and host.m.get("vid") and host.m.get("duration"))
    await command(host, "control.pause")
    await until(lambda: host.m.get("pause") and not host.m.get("seeking"))
    position = await host.mpv.get("time-pos")
    local_entry = host.entry
    host_seeks.clear()
    first, cold = await frame(host, 7)
    other, warm = await frame(host, 37)
    assert first != other, "two different positions returned the same frame"
    assert not host_seeks and await host.mpv.get("pause")
    assert abs(await host.mpv.get("time-pos") - position) < .1
    assert not room.items and not guest.frame_ready, "private film leaked to the room"
    proc = host._previews.worker.proc

    await host.plugins["sync"].on_call("add", {"input": url, "play": True})
    await until(lambda: host.entry != local_entry and host.frame_ready and guest.frame_ready)
    await until(lambda: proc.returncode is not None)
    assert not host._previews.frames, "old frames retained after file switch"
    stale = await command(host, "playback.preview", entry=local_entry, pos=7)
    assert stale == {"entry": local_entry, "pos": 7, "image": None}
    await command(host, "control.play", scope="room")
    await until(lambda: not room.paused and all((b.pos or 0) > .5 and not b.m.get("pause")
                                               for b in (host, guest)))
    rev = room.rev
    host_seeks.clear()
    guest_seeks.clear()
    stream.offsets.clear()
    start = now()
    start_positions = [await b.mpv.get("time-pos") for b in (host, guest)]
    web, online_cold = await frame(host, 7)
    web_other, online_warm = await frame(host, 37)
    assert (web, web_other) == (first, other), "HTTP and local did not decode the same frames"
    assert any(stream.offsets), "no non-zero byte-range reads during HTTP preview"
    proc = host._previews.worker.proc
    await until(lambda: proc.returncode is not None and host._previews.worker is None, IDLE_SECONDS + 2)
    requests = len(stream.offsets)
    cached, hit = await frame(host, 7)
    assert cached == first and not host._previews.worker and len(stream.offsets) == requests
    elapsed = now() - start
    assert not host_seeks and not guest_seeks and room.rev == rev and not room.paused
    for b, initial in zip((host, guest), start_positions):
        assert not await b.mpv.get("pause")
        pos = await b.mpv.get("time-pos")
        assert abs(pos - initial - elapsed) < .4 and abs(pos - room.pos_now(now())) < .3
    print(json.dumps(dict(local_ms=[cold, warm], http_ms=[online_cold, online_warm], cached_ms=hit,
                          ranges=requests, idle_exit=True, room_seeks=0)), flush=True)


async def run(root):
    source = Path(os.environ.get("YQK_CHECK_VIDEO") or SRC / "packaging/deps/SyncCheck.mkv")
    video = root / "临时 测试片.mkv"
    stream = Ranges(source.read_bytes())
    video.write_bytes(stream.clip)
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    url = "http://127.0.0.1:%d/test.mkv" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port) as (host, hs), \
                    client(root, "guest", server.port) as (guest, gs):
                await exercise(host, guest, hs, gs, server.rooms["test"], video, stream, url)
        finally:
            await server.stop()


if __name__ == "__main__":
    if os.name != "nt":
        print("SKIP: preview worker requires Windows named pipes")
    else:
        with tempfile.TemporaryDirectory(prefix="yqk-preview-") as tmp:
            asyncio.run(run(Path(tmp)))
