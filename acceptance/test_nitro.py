"""Unanimous momentary acceleration through two isolated desktop IPC + mpv clients."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from yqk.server import Nitro


async def exercise(host, guest, room, owner, peer):
    a, b = host.plugins["sync"], guest.plugins["sync"]

    def ready():
        return all((p._nitro_status() or {}).get("available") for p in (a, b)) and all(
            Nitro.watching(room, m, now()) for m in room.members.values())

    async def vote(sender, p, held, turn):
        args = dict(room_session=p._room_session, item=p.current, round=turn, held=held)
        reply = await sender.ask("plugin.call", plugin_id="sync", action="room.nitro", args=args)
        assert reply["ok"], reply.get("error")
        assert reply["data"] == {"submitted": True}

    def at_speed(rate):
        return all(abs(movie.m["speed"] - rate) < .01 for movie in (host, guest))

    await until(ready)
    await submit(host, "control.rate", rate=1.25, scope="room")
    await until(lambda: ready() and at_speed(1.25))
    turn = room.nitro.turn
    revision = room.rev
    await vote(peer, b, True, turn)
    await until(lambda: a._nitro_status()["count"] == 1)
    await asyncio.sleep(.25)
    assert at_speed(1.25) and room.effective_rate() == 1.25
    print("PASS guest-only vote left both clients at 1.25x")
    start = now()
    await vote(owner, a, True, turn)
    rates, errors = [], []
    renew = start + .45
    while now() - start < 2.2:
        if now() >= renew:
            await asyncio.gather(vote(owner, a, True, turn), vote(peer, b, True, turn))
            renew = now() + .45
        if not rates or abs(host.m["speed"] - rates[-1]) > .001:
            rates.append(host.m["speed"])
        pts, other = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        errors.append(abs(pts - other))
        await asyncio.sleep(.035)
    assert room.rate == 1.25 and room.effective_rate() == 2
    assert at_speed(2) and room.rev == revision and len(rates) >= 4
    assert errors[-1] < .25 and max(errors) < .5, errors
    start = now()
    await vote(owner, a, False, turn)
    await until(lambda: at_speed(1.25))
    print("PASS ramp", rates, "max pts delta ms", round(1000*max(errors)),
          "release to both base ms", round((now()-start)*1000))
    assert room.rev == revision
    await until(lambda: b._nitro_status()["round"] != turn)
    turn = room.nitro.turn
    await asyncio.gather(vote(owner, a, True, turn), vote(peer, b, True, turn))
    start = now()
    await until(lambda: at_speed(2))
    await until(lambda: at_speed(1.25))
    seconds = now() - start
    assert seconds < 3 and room.rev == revision
    print("PASS lost key-up recovered both in", round(seconds, 3), "seconds")
    await until(lambda: a._nitro_status()["round"] == b._nitro_status()["round"] == room.nitro.turn)
    turn = room.nitro.turn
    await asyncio.gather(vote(owner, a, True, turn), vote(peer, b, True, turn))
    await until(lambda: at_speed(2))
    room.members[b.my_name].conn.writer.close()
    await until(lambda: at_speed(1.25) and room.effective_rate() == 1.25)
    assert room.rev == revision and room.rate == 1.25
    print("PASS disconnect restored the base speed on both clients without a control revision")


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
                    await exercise(host, guest, server.rooms["test"], owner, peer)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-nitro-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
