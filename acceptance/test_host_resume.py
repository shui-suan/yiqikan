"""Run two isolated players over the dedicated TLS server, no external network."""
import argparse
import asyncio
from pathlib import Path
import tempfile

from test_room_stall import Stream, client, make_clip, now, submit, until
from yqk.room_transport import context, invite, new_key
from yiqikan_secure_server import SecureServer


async def exercise(host, guest, room, origin, expire):
    a, b = host.plugins["sync"], guest.plugins["sync"]

    async def action(sync, name, **args):
        if name in ("afterglow", "coop"):
            args.update(room_session=sync._room_session, round=getattr(sync, "_" + name)["round"])
        result = await sync.on_call("room." + name, args)
        if asyncio.isfuture(result):
            await result

    for i in range(1, 6):
        await a.on_call("add", {"input": f"{origin}/clip{i}.mkv", "play": i == 1})
    await until(lambda: host.frame_ready and guest.frame_ready and len(a.items) == len(b.items) == 5)
    await submit(host, "control.play", scope="room")
    await until(lambda: all(not p.m["pause"] and (p.pos or 0) > .4 for p in (host, guest)))
    ids = [it["id"] for it in a.items]
    await action(a, "coop", op="start", layers=[dict(kind="fork", ids=ids[1:3]),
                                               dict(kind="watch", ids=ids[3:4]),
                                               dict(kind="finale", ids=ids[4:])])
    await action(a, "afterglow", op="start", item=a.current)
    await until(lambda: b._afterglow["phase"] == "open" and a._coop["phase"] == "choosing")
    await action(b, "afterglow", op="submit", text="等大家一起翻牌", mood="love")
    await action(a, "coop", op="pick", choice=2)
    await until(lambda: a._afterglow["count"] == 1 and b._coop["votes"] == [0, 1])
    before = (room.current, room.rev, room.afterglow.turn, room.coop.turn)
    last = a._room_session
    net = a.net
    assert net.writer.get_extra_info("ssl_object").version() == "TLSv1.3"
    secret = net._resume_key
    assert secret and secret != b.net._resume_key
    start = now()
    net.writer.transport.abort()
    await until(lambda: b._owner_reconnecting and not a._in_room())
    assert b.owner == "host" and not b._afterglow["cards"] and room.owner_until > now()
    await until(lambda: a._in_room() and a._room_session != last and not b._owner_reconnecting)
    assert room.owner.name == a.my_name == a.owner == "host" and len(room.members) == 2
    assert before == (room.current, room.rev, room.afterglow.turn, room.coop.turn)
    assert a._coop["votes"] == [0, 1] and a._afterglow["count"] == 1 and not a._afterglow["cards"]
    assert secret not in str(room.snapshot(now())) and secret not in str(await b.on_call("room.state", {}))
    await until(lambda: a.synced and b.synced and abs((host.pos or 0) - (guest.pos or 0)) < .5)
    print(f"PASS TLS 1.3 host rejoined in {now()-start:.3f}s, same turn, vote, private review, movie and clock")
    await action(a, "afterglow", op="reveal")
    await until(lambda: b._afterglow["phase"] == "revealed")
    await action(b, "coop", op="pick", choice=2)
    await until(lambda: a._coop["phase"] == b._coop["phase"] == "watching")
    assert len(room.members) == 2 and a._afterglow["cards"][0]["text"] == "等大家一起翻牌"
    print("PASS owner revealed and guest voted, unanimous advancement after reconnect")
    start = now()
    if expire:
        net.writer.transport.abort()
        await until(lambda: b._owner_reconnecting and not net.connected)
        net.stop()  # discard the pending retry while the network is unreachable
    else:
        await action(a, "leave")
    await until(lambda: b.owner == "guest" and b._coop["phase"] == b._afterglow["phase"] == "idle", 21)
    dt = now() - start
    assert not room.owner_until and len(room.members) == 1
    if expire:
        assert 18 <= dt < 20, dt
    else:
        assert dt < 3, dt
    print(f"PASS {'expiry' if expire else 'explicit leave'} successor after {dt:.3f}s, old activities cleared")


async def main(root, expire):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server, key = SecureServer(), new_key()
    async with http:
        await server.start("127.0.0.1", 0, context(key, server=True))
        try:
            address = invite("server", f"127.0.0.1:{server.port}", key, "test")
            async with client(root, "host", server.port, invitation=address) as (host, _), \
                    client(root, "guest", server.port, invitation=address) as (guest, _):
                await exercise(host, guest, server.rooms["test"], origin, expire)
        finally:
            await server.stop()
        assert not server.errors and not server.clients


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--expiry", action="store_true", help="also wait the full grace period")
    args = options.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-resume-") as tmp:
        asyncio.run(main(Path(tmp).resolve(), args.expiry))
