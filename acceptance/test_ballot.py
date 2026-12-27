"""One anonymous round and repeat-vote protection during dual real mpv playback."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until


async def exercise(owner, peer, host, guest, room):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    url = "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3"
    alt = "https://www.youtube.com/watch?v=abcdefghijk"
    await until(lambda: all(p._ballot and p._ballot["phase"] == "idle" for p in (a, b)))
    old = host.entry, guest.entry, room.rev, room.current
    stamp = await host.mpv.get("time-pos")

    async def call(sender, op, error=None, **args):
        plugin = a if sender is owner else b
        payload = {"op": op, "room_session": plugin._room_session}
        if op != "get":
            payload["round"] = plugin._ballot["round"]
        reply = await sender.ask("plugin.call", plugin_id="sync", action="room.ballot", args={**payload, **args})
        if error:
            assert not reply["ok"] and reply["error"]["code"] == error, reply
            return
        assert reply["ok"], reply.get("error")
        if op != "get":
            assert reply["data"] == {"submitted": True}
        return reply["data"]

    await call(peer, "start", "FORBIDDEN")
    await call(owner, "start")
    await until(lambda: a._ballot["phase"] == b._ballot["phase"] == "open")
    turn = a._ballot["round"]
    await call(peer, "submit", "BAD_REQUEST", url=url + "&token=private")
    await call(peer, "submit", "STALE_ROOM", room_session="old", url=url)
    await call(peer, "submit", url=url, title="第三集")
    await until(lambda: len(a._ballot["items"]) == 1)
    seen = await call(owner, "get")
    assert seen["items"][0]["by"] is None and seen["submitted"] is None
    assert b.my_name not in str(seen) and b.sid not in str(seen) and "private" not in str(seen)
    assert len(room.items) == 1
    print("PASS anonymous nomination visible only as public metadata, bad URL and stale session refused")

    await call(owner, "submit", url=alt, anonymous=False)
    await until(lambda: len(b._ballot["items"]) == 2)
    assert b._ballot["items"][1]["by"] == a.my_name
    await call(peer, "pick", id=2)
    await until(lambda: a._ballot["items"][1]["votes"] == 1)
    await call(owner, "ban", id=2)
    await until(lambda: b._ballot["items"][1]["banned"])
    assert b._ballot["picked"] is None and b._ballot["banned"] is None
    await asyncio.gather(call(owner, "pick", id=1), call(peer, "pick", id=1))
    await until(lambda: a._ballot["items"][0]["votes"] == 2)
    started = now()
    await call(owner, "reveal")
    await until(lambda: all(len(p.items) == 2 and p._ballot["winner"] == 1 for p in (a, b)))
    latency = now() - started
    await call(peer, "pick", "STALE_BALLOT", id=1, round=turn)
    for plugin in (a, b):
        assert plugin._ballot["items"][0]["by"] == b.my_name
        assert plugin.items[1]["uri"] == url
    await asyncio.sleep(.5)
    assert old == (host.entry, guest.entry, room.rev, room.current)
    assert not room.paused and not host.m["pause"] and not guest.m["pause"]
    pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
    assert min(pts) > stamp and abs(pts[1] - pts[0]) < .5, pts
    print("PASS ban, recast, 2 votes, owner reveal -> both queues in %.0f ms, no reload, PTS delta %.0f ms"
          % (1000 * latency, 1000 * abs(pts[1] - pts[0])))


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port, control=True) as (host, _), \
                    client(root, "guest", server.port, control=True) as (guest, _):
                await host.plugins["sync"].on_call("add", {"input": origin + "/film.mkv", "play": True})
                await until(lambda: host.frame_ready and guest.frame_ready)
                await submit(host, "control.play", scope="room")
                await until(lambda: not host.m["pause"] and (guest.pos or 0) > .2)
                async with desktop(host) as owner, desktop(guest) as peer:
                    await exercise(owner, peer, host, guest, server.rooms["test"])
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-ballot-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
