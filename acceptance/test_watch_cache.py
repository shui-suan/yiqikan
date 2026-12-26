"""Offline acceptance with the shipped extractor, real mpv and a rotating HTTP origin.

Run with YQK_MPV set to the portable binary. --baseline supports YQK_SOURCE
pointing to a previous tree, with no watch cache. No external service, login,
user config, music or existing playlist is involved.
"""
import argparse
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import re
import statistics
import tempfile
from unittest.mock import patch

from queue_adapter import BridgeError, SRC
from test_room_stall import MPV, Server, client, make_clip, now, until


class Pages:
    def __init__(self, clip):
        self.clip = clip
        self.pages = []
        self.media = []
        self.expired = 0
        self.slow, self.release = asyncio.Event(), asyncio.Event()

    async def serve(self, reader, writer):
        try:
            request = (await reader.readuntil(b"\r\n\r\n")).decode("latin1")
            target = request.split(" ")[1]
            status = "200 OK"
            if target.startswith("/page/"):
                self.pages.append(target)
                if target == "/page/slow" and self.pages.count(target) == 2:
                    # The extractor's GET is outstanding, not just mpv's HTML probe.
                    self.slow.set()
                    await self.release.wait()
                name = target[6:]
                if name == "expires" and self.expired:
                    name = "renewed"
                mime = "text/html"
                data = ('<html><head><title>Clip %s</title></head><body><video controls id="clip">'
                        '<source src="%s/%s.mkv" type="video/mp4"></video></body></html>'
                        % (name, self.origin, name)).encode()
            else:
                self.media.append(target)
                mime, data = "video/x-matroska", self.clip
                if target == "/expires.mkv" and self.expired:
                    status, data = "403 Forbidden", b""
                    self.expired += 1
                else:
                    match = re.search(r"range: bytes=(\d+)-(\d*)", request.lower())
                    if match:
                        a, b = int(match[1]), min(len(data), int(match[2]) + 1 if match[2] else len(data))
                        status = "206 Partial Content\r\nContent-Range: bytes %d-%d/%d" % (a, b - 1, len(data))
                        data = data[a:b]
            writer.write(("HTTP/1.1 %s\r\nContent-Type: %s\r\nAccept-Ranges: bytes\r\n"
                          "Content-Length: %d\r\nConnection: close\r\n\r\n" % (status, mime, len(data))).encode())
            writer.write(data)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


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


async def exercise(b, pages, baseline):
    names = ["one", "two", "three", "four", "expires", "slow", "last", "repeat"]
    urls = {n: pages.origin + "/page/" + n for n in names}
    queued = await submit(b, "queue.add", items=[dict(input=url) for url in urls.values()])
    assert len(queued["ids"]) == len(names) and not pages.pages
    ids = dict(zip(names, queued["ids"]))

    async def watch(name, action="queue.select"):
        started = now()
        result = await submit(b, action, **({"id": ids[name]} if action == "queue.select" else {}))
        await until(lambda: b.frame_ready and not b.loading and b.item_id == ids[name], 4)
        assert await b.mpv.get("video-params/w") == 640 and not await b.mpv.get("eof-reached")
        assert result["status"] == "loaded" and await b.mpv.get("path") == urls[name]
        assert b.share_source(b.entry) == urls[name]
        return round(now() - started, 3)

    cold, warm, hits = [], [], []
    for first, other in (("one", "two"), ("three", "four"), ("one", "two")):
        cold.append(await watch(first))
        await watch(other, "queue.next")
        before = len(pages.pages)
        warm.append(await watch(first, "queue.prev"))
        hits.append(len(pages.pages) - before)
        assert pages.media[-1] == "/" + first + ".mkv"
    print(json.dumps(dict(baseline=baseline, cold=cold, revisit=warm, revisit_gets=hits,
                          median=statistics.median(warm))), flush=True)
    if not baseline:
        assert hits == [0, 0, 0]
        before = len(pages.pages)
        await watch("one")  # explicit refresh, not a skip back
        assert len(pages.pages) > before
        await watch("expires")
        await watch("two")
        pages.expired = 1
        await watch("expires")
        assert pages.expired > 1 and pages.media[-1] == "/renewed.mkv"
        assert len(b.store.load()["items"]) == len(names)

    async def select(name):
        return await submit(b, "queue.select", id=ids[name])

    blocked = asyncio.create_task(select("slow"))
    try:
        await asyncio.wait_for(pages.slow.wait(), 6)
        elapsed = await watch("last")
        error, = await asyncio.gather(blocked, return_exceptions=True)
        assert isinstance(error, BridgeError) and error.code == "LOAD_FAILED"
        assert not pages.release.is_set()
    finally:
        pages.release.set()
    await asyncio.sleep(.2)
    assert b.item_id == ids["last"]
    duplicates = []
    started = now()
    for _ in range(5):
        duplicates.append(asyncio.create_task(select("repeat")))
        await asyncio.sleep(.14)
    results = await asyncio.gather(*duplicates, return_exceptions=True)
    await until(lambda: b.frame_ready and b.item_id == ids["repeat"])
    requests = pages.pages.count("/page/repeat")
    success = sum(isinstance(x, dict) for x in results)
    print(json.dumps(dict(skip_blocked=elapsed, burst=round(now()-started, 3),
                          requests=requests, success=success, expired=pages.expired)), flush=True)
    if not baseline:
        assert requests == 2 and success == 5
    assert not b.plugins["sync"].items


async def main(root, baseline):
    pages = Pages(make_clip(root))
    http = await asyncio.start_server(pages.serve, "127.0.0.1", 0)
    pages.origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    exe = Path(MPV).resolve().with_name("yt-dlp.exe")
    assert exe.is_file()
    flags = ["--ytdl=yes", "--script-opts-append=ytdl_hook-ytdl_path=" + exe.as_posix(),
             "--script-opts-append=ytdl_hook-all_formats=yes",
             "--ytdl-format=bestvideo*+bestaudio/bestvideo+bestaudio/best",
             "--ytdl-raw-options-append=format-sort=res,fps,br", "--ytdl-raw-options-append=ignore-config=",
             "--ytdl-raw-options-append=no-cache-dir=", "--ytdl-raw-options-append=socket-timeout=8"]
    server = Server()
    async with http:
        with ExitStack() as stack:
            if not baseline:
                # Supply a loopback-only allowlist to both layers for this test.
                from yqk.watch_cache import WatchAttempt
                stack.enter_context(patch.object(WatchAttempt, "eligible",
                                                 lambda b, t: t.startswith(pages.origin + "/page/")))
                lua = root / "probe.lua"
                source = SRC / "scripts/yiqikan/watch_cache.lua"
                lua.write_text('local prefix = "%s/"\nlocal function local_url(s) return s:sub(1,#prefix) == prefix end\n'
                               'dofile([[%s]]).install(require("mp"),local_url,local_url)\n'
                               % (pages.origin, source.as_posix()), encoding="utf8")
                flags.append("--script=" + str(lua))
            await server.start(host="127.0.0.1", port=0)
            try:
                async with client(root, "solo", server.port, extra=flags) as (b, _):
                    await exercise(b, pages, baseline)
            finally:
                await server.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    with tempfile.TemporaryDirectory(prefix="yqk-watch-") as folder:
        asyncio.run(main(Path(folder), parser.parse_args().baseline))
