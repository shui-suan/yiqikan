"""Real room endings with two desktop IPC sessions and two headless mpv players."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, submit, until


async def exercise(owner, peer, host, guest, room, origin):
    a, b = host.plugins["sync"], guest.plugins["sync"]

    async def route(window, op, **args):
        sync = a if window is owner else b
        reply = await window.ask("plugin.call", plugin_id="sync", action="room.spire",
                                 args=dict(op=op, room_session=sync._room_session,
                                           round=sync._spire["round"], **args))
        assert reply["ok"], reply.get("error")

    async def playing(item, *, automatic=False):
        await until(lambda: a.loaded_item == b.loaded_item == room.current == item
                    and host.frame_ready and guest.frame_ready)
        if not automatic:
            await submit(host, "control.play", scope="room")
        await until(lambda: not room.paused and all(not p.m["pause"] and (p.pos or 0) > .2
                                                    for p in (host, guest)))

    async def finish(item, following=None):
        entries, rev = (host.entry, guest.entry), room.rev
        state = a._spire, b._spire
        assert room.current == item and host.end_pref == "next"
        await submit(host, "control.seek", scope="room", pos=38)
        await until(lambda: room.ended or room.current != item, 10)
        assert room.rev == rev + 2  # one seek, one confirmed EOF
        if following is not None:
            assert room.current == following and not room.paused and not room.ended
            await playing(following, automatic=True)
            assert host.entry != entries[0] and guest.entry != entries[1]
        else:
            assert room.ended and room.paused and room.current == item
            for page in (owner, peer):
                await until(lambda: any(event["name"] == "room_updated"
                                        and (event["data"].get("playback") or {}).get("ended")
                                        and event["data"]["current"]["id"] == item
                                        for event in page.seen("plugin.event")))
            await until(lambda: host.m["pause"] and guest.m["pause"])
            assert entries == (host.entry, guest.entry)
            assert state == (a._spire, b._spire)
        pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        assert abs(pts[0] - pts[1]) < .5, pts
        print(f"PASS {state[0]['phase']} EOF {item} -> {room.current}, paused={room.paused}, "
              f"entries={host.entry}/{guest.entry}, PTS={pts[0]:.3f}/{pts[1]:.3f}", flush=True)

    for n in range(1, 6):
        await a.on_call("add", dict(input=f"{origin}/clip{n}.mkv", play=n == 1))
        await until(lambda: len(a.items) == len(b.items) == n)
    first, second, left, right, blind = [item["id"] for item in a.items]
    await playing(first)
    await finish(first, second)
    await route(owner, "start", layers=[dict(kind="fork", ids=[left, right]),
                                        dict(kind="blind", ids=[blind]), dict(kind="watch", ids=[first])])
    await until(lambda: a._spire["phase"] == b._spire["phase"] == "choosing")
    await route(peer, "pick", choice=2)
    await until(lambda: a._spire["votes"] == b._spire["votes"] == [0, 1])
    await finish(second)
    await route(owner, "resolve")
    await until(lambda: a._spire["phase"] == b._spire["phase"] == "watching")
    assert a._spire["path"][-1]["selected"] == right and room.ended
    await a.on_call("next", {})
    await playing(right)
    await finish(right)
    await route(owner, "complete")
    await until(lambda: a._spire["pool"] == b._spire["pool"] == 1)
    await route(owner, "resolve")
    await until(lambda: a._spire["phase"] == b._spire["phase"] == "watching")
    assert b._spire["path"][-1]["selected"] == blind and room.ended
    await a.on_call("next", {})
    await playing(blind)
    await route(owner, "cancel")
    await until(lambda: a._spire["phase"] == b._spire["phase"] == "idle")
    await finish(blind, left)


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
                    client(root, "guest", server.port, control=True) as (guest, _), \
                    desktop(host) as owner, desktop(guest) as peer:
                await exercise(owner, peer, host, guest, server.rooms["test"], origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-spire-eof-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
