"""Headless real mpv: lost first-frame signal and an expired extracted VOD URL.

This test never needs a remote account or a service outside loopback.
The decoder fault is simulated, while mpv performs the actual mode change.
"""
import asyncio
from pathlib import Path
import re
import tempfile

from test_room_stall import Bridge, MPV, Server, client, make_clip, submit, until
from yqk.media_repair import RETRY_NOTE, SOFT_NOTE


class Origin:
    def __init__(self, clip):
        self.clip = clip
        self.expired = self.forbidden = self.renewed = False

    async def serve(self, reader, writer):
        try:
            request = (await reader.readuntil(b"\r\n\r\n")).decode("latin1")
            path = request.split(" ")[1]
            if path == "/track.mkv" and "user-agent: guest" in request.lower():
                path = "/fresh.mkv" if self.forbidden else "/expiring.mkv"
            if path == "/watch":
                label = "fresh" if self.expired else "expiring"
                body = ('<html><head><title>Example</title></head><body><video controls id="clip">'
                        '<source src="/%s.mkv" type="video/mp4"></video></body></html>' % label).encode()
                writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n"
                              "Connection: close\r\n\r\n" % len(body)).encode() + body)
            else:
                match = re.search(r"range: bytes=(\d+)-(\d*)", request.lower())
                start = int(match[1]) if match else 0
                end = min(len(self.clip), int(match[2]) + 1 if match and match[2] else len(self.clip))
                status = ("206 Partial Content\r\nContent-Range: bytes %d-%d/%d" %
                          (start, end - 1, len(self.clip))) if match else "200 OK"
                if path == "/expiring.mkv" and 1280000 <= start < len(self.clip) - 200000:
                    self.forbidden = True
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                else:
                    if path == "/expiring.mkv":
                        self.expired = True
                    elif path == "/fresh.mkv":
                        self.renewed = True
                    writer.write(("HTTP/1.1 %s\r\nContent-Type: video/x-matroska\r\nAccept-Ranges: bytes\r\n"
                                  "Content-Length: %d\r\nConnection: close\r\n\r\n" %
                                  (status, end - start)).encode())
                    # Deliberately truncate the first download without reporting a shorter length.
                    if path == "/expiring.mkv" and start < 1280000:
                        end = min(end, 1280000)
                    writer.write(self.clip[start:end])
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


class Observe(Bridge):
    suppress = abort = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.notes, self.reconnects = [], []

    def _receive_mpv(self, event):
        if self.abort and event["event"] == "end-file" and event["reason"] == "error":
            self.abort = False
            super()._receive_mpv({"event": "log-message", "prefix": "vd",
                                  "text": "Failed to create D3D11 decoder"})
        if self.suppress and event["event"] == "playback-restart" and not self.repair.software:
            return
        super()._receive_mpv(event)

    def toast(self, level, text):
        self.notes.append(text)
        super().toast(level, text)

    async def retry_media(self, item, source, pos, *args):
        self.reconnects.append((source, pos))
        return await super().retry_media(item, source, pos, *args)


async def exercise(root, b, origin, url):
    await submit(b, "plugin.call", plugin_id="sync", action="room.disconnect", args={})
    b.suppress = True
    await submit(b, "open", input=str(root / "test.mkv"))
    await until(lambda: b.repair.loaded is not None and b.pos is not None)
    old = b.entry
    await asyncio.sleep(.3)
    decoder = await b.mpv.get("hwdec-current")
    if decoder and decoder != "no":
        await until(lambda: b.frame_ready and b.repair.software, 11)
        assert b.entry == old and await b.mpv.get("hwdec-current") == "no"
        assert b.notes.count(SOFT_NOTE) == 1
        print("PASS simulated lost first-frame signal: native", decoder, "-> software, same entry")
    else:
        print("No hardware decoder on this host; using software for the remaining exercise")
    b.suppress = False
    assert b.playback_tools.decoder == "auto-safe" and not Path(b.playback_tools.config).exists()
    await submit(b, "open", input=str(root / "test.mkv"))
    await until(lambda: b.frame_ready and b.entry != old)
    assert "auto-safe" in await b.mpv.get("hwdec")
    if decoder and decoder != "no":
        assert await b.mpv.get("hwdec-current") == decoder
        print("PASS next file restored native decoder without rewriting settings")

    await check_page(b, origin, url)


async def exercise_abort(root, b):
    await submit(b, "plugin.call", plugin_id="sync", action="room.disconnect", args={})
    # Emulate a driver failure before file-loaded with a real native
    # end-file(error), then let mpv reopen the actual clip itself.
    native = b.mpv.command

    async def redirect(*args, **kwargs):
        if b.abort and args[0] == "loadfile":
            args = args[0], str(root / "missing.mkv"), *args[2:]
        return await native(*args, **kwargs)

    b.mpv.command, b.abort = redirect, True
    try:
        await submit(b, "open", input=str(root / "test.mkv"))
        await until(lambda: b.frame_ready and b.repair.software)
        assert await b.mpv.get("hwdec-current") == "no"
        print("PASS simulated aborted first load: real mpv reopened software-only, kept original caller")
    finally:
        b.mpv.command, b.abort = native, False


async def check_page(b, origin, url):
    await submit(b, "open", input=url)
    await until(lambda: b.frame_ready and b.m.get("path") == url)
    old, item, ticket = b.entry, b.item_id, b.journal.current["id"]
    assert item and len(b.store.load()["items"]) == 2
    await until(lambda: b.entry != old and b.frame_ready and (b.pos or 0) > 9.5, 30)
    assert b.entry != old and b.item_id == item and len(b.store.load()["items"]) == 2
    assert b.journal.current["id"] == ticket
    assert origin.expired and origin.forbidden and origin.renewed
    assert b.notes.count(RETRY_NOTE) == 1 and len(b.reconnects) == 1
    page, pos = b.reconnects[0]
    assert page == url and 6 < pos < 10 and b.share_source(b.entry) == page
    assert not b.m["eof-reached"] and not b.m["pause"]
    assert not any("/expiring.mkv" in n or "/fresh.mkv" in n for n in b.notes)
    print("PASS real 403 -> yt-dlp re-extracted the original page once, %.3f s -> %.3f s,"
          " same queue entry and ticket" % (pos, b.pos))


async def exercise_room(host, guest, url):
    await host.plugins["sync"].on_call("add", {"input": url, "play": True})
    await until(lambda: host.frame_ready and guest.frame_ready)
    await host.command("control.play", {"scope": "room"}, "entry:desktop")
    before = host.entry, guest.entry
    await until(lambda: (host.pos or 0) > 12 and guest.frame_ready and guest.entry != before[1], 30)
    assert host.entry == before[0] and guest.notes.count(RETRY_NOTE) == 1
    assert not host.m["pause"] and not guest.m["pause"]
    delta = abs(await host.mpv.get("time-pos") - await guest.mpv.get("time-pos"))
    assert delta < 1.5, delta
    print("PASS guest-only 403: host uninterrupted, guest rejoined room clock (gap %.3f s)" % delta)


async def main(root):
    origin = Origin(make_clip(root))
    http = await asyncio.start_server(origin.serve, "127.0.0.1", 0)
    url = "http://127.0.0.1:%d/watch" % http.sockets[0].getsockname()[1]
    exe = Path(MPV).resolve().with_name("yt-dlp.exe")
    assert exe.is_file()
    flags = ["--cache-secs=1", "--ytdl=yes", "--script-opts-append=ytdl_hook-all_formats=yes",
             "--script-opts-append=ytdl_hook-ytdl_path=" + exe.as_posix(),
             "--ytdl-raw-options-append=ignore-config=", "--ytdl-raw-options-append=no-cache-dir="]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "abort", server.port, bridge=Observe) as (b, _):
                await exercise_abort(root, b)
            async with client(root, "solo", server.port, bridge=Observe, extra=flags) as (b, _):
                await exercise(root, b, origin, url)
            origin.expired = origin.forbidden = origin.renewed = False
            async with (client(root, "host", server.port, bridge=Observe) as (host, _),
                        client(root, "guest", server.port, bridge=Observe) as (guest, _)):
                await exercise_room(host, guest, url.replace("/watch", "/track.mkv"))
                assert origin.expired and origin.forbidden and origin.renewed
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-media-repair-") as tmp:
        asyncio.run(main(Path(tmp)))
