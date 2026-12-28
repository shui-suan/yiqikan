"""Headless mpv pair, desktop IPC, an additional voter and a raw v1 spectator.

Only the generated clip and local loopback endpoints are used. Each candidate
uses its own URL so mpv's actual current source can be checked on both ends.
"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile

from test_coop_map import Wire, member
from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from yqk.common import MAX_LINE, PROTO_VERSION


@asynccontextmanager
async def participant(port, name):
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=16 * MAX_LINE)
    wire = Wire(reader, writer)
    try:
        welcome = await wire.read()
        assert welcome["t"] == "welcome" and welcome["spotlight"] is True
        await wire.send(t="hello", v=PROTO_VERSION, name=name, room="test", sid="sid-" + name, spotlight=True)
        assert (await wire.read())["t"] == "joined"
        snapshot = await wire.read()
        assert snapshot["t"] == "room" and "spotlight" in snapshot
        yield wire, snapshot["spotlight"]
    finally:
        writer.close()
        await writer.wait_closed()


async def exercise(host, guest, owner, peer, legacy, server, origin):
    room = server.rooms["test"]
    a, b = host.plugins["sync"], guest.plugins["sync"]

    async def call(window, op, error=None, **fields):
        sync = a if window is owner else b
        args = dict(op=op, room_session=sync._room_session)
        if op != "get":
            args["round"] = sync._spotlight["round"]
        reply = await window.ask("plugin.call", plugin_id="sync", action="room.spotlight",
                                 args={**args, **fields})
        if error:
            assert not reply["ok"] and reply["error"]["code"] == error, reply.get("error")
            return
        assert reply["ok"], reply.get("error")
        return reply["data"]

    async def phase(name, seconds=6):
        await until(lambda: all(s._spotlight and s._spotlight["phase"] == name for s in (a, b)), seconds)
        assert a._spotlight["round"] == b._spotlight["round"]

    async def votes(expected):
        await until(lambda: a._spotlight["votes"] == b._spotlight["votes"] == expected)
        assert a._spotlight["voters"] == b._spotlight["voters"]

    def intact():
        for view in (room, a, b):
            assert [(row["id"], row["uri"]) for row in view.items] == original

    async def play(item, *, automatic=False):
        await until(lambda: a.loaded_item == b.loaded_item == room.current == item
                    and host.frame_ready and guest.frame_ready, 10)
        if not automatic:
            await submit(host, "control.play", scope="room")
        await until(lambda: not room.paused and all(not p.m["pause"] and (p.pos or 0) > .25
                                                    for p in (host, guest)))
        paths = await asyncio.gather(host.mpv.get("path"), guest.mpv.get("path"))
        assert paths == [dict(original)[item]] * 2
        intact()
        pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        assert abs(pts[1] - pts[0]) < .5, pts
        print(f"PASS {'EOF' if automatic else 'play'}: both players opened item {item}, "
              f"PTS delta {abs(pts[1]-pts[0])*1000:.0f} ms, original order", flush=True)

    def gestures(window):
        sync = a if window is owner else b
        events = [dict(m["data"]) for m in window.seen("plugin.event") if m["name"] == "spotlight_signal"]
        for event in events:
            assert event.pop("room_session") == sync._room_session
        return events

    await phase("idle")
    for n in range(1, 11):
        await a.on_call("add", dict(input=f"{origin}/clip{n}.mkv", play=n == 1))
        await until(lambda: len(a.items) == len(b.items) == n)
    original = [(row["id"], row["uri"]) for row in room.items]
    ids = [item for item, _ in original]
    await play(ids[0])
    assert host.end_pref == "next"
    async with participant(server.port, "voter") as (third, initial):
        assert initial["phase"] == "idle"
        await until(lambda: len(room.members) == 4)
        await call(peer, "start", error="FORBIDDEN")
        await call(owner, "start")
        await phase("open")
        first = await call(owner, "get")
        turn = first["round"]
        seats = {row["name"]: row["seat"] for row in first["seats"]}
        assert set(seats) == {"host", "guest", "voter"}
        assert first["ids"] == b._spotlight["ids"] == ids[1:7]
        assert first["me"] == seats["host"] and b._spotlight["me"] == seats["guest"]
        before = host.entry, guest.entry, room.current, room.rev
        await legacy.send(t="spotlight", op="pick", choice=5, round=turn)
        # Older desktop and mpv clients may request auto-next before this round is resolved.
        assert room.control_mode == "free"
        for autoplay in (True, False):
            await legacy.send(t="pl_next", autoplay=autoplay, **{"from": ids[0]})
        await legacy.flush()
        assert room.current == ids[0]
        await call(owner, "pick", choice=2)
        await call(peer, "pick", choice=3)
        await votes([0, 1, 1, 0, 0, 0])

        await call(peer, "cursor", x=-.01, y=.1, error="BAD_REQUEST")
        await call(peer, "stroke", points=[[0, 0], [1, 2]], error="BAD_REQUEST")
        await call(peer, "clear", room_session="stale", error="STALE_ROOM")
        start = now()
        await call(peer, "cursor", x=.23, y=.87)
        await call(peer, "stroke", points=[[.1, .2], [.8, .4]])
        await call(peer, "clear")
        await call(peer, "pull", target=seats["host"])
        await until(lambda: len(gestures(owner)) == len(gestures(peer)) == 4)
        elapsed = now() - start
        events = gestures(owner)
        assert events == gestures(peer)
        assert [e["op"] for e in events] == ["cursor", "stroke", "clear", "pull"]
        assert all(e["round"] == turn and e["seat"] == seats["guest"] for e in events)
        assert (events[0]["x"], events[0]["y"]) == (.23, .87)
        assert events[1]["points"] == [[.1, .2], [.8, .4]]
        assert (events[3]["target"], events[3]["choice"]) == (seats["host"], 3)
        await third.flush()
        assert [m["signal"] for m in third.messages if m["t"] == "spotlight_signal"] == events
        assert (await call(owner, "get"))["picked"] == 2  # an invitation cannot move the other vote
        await call(owner, "pick", choice=3)
        await votes([0, 0, 2, 0, 0, 0])
        await call(owner, "pick", choice=2)
        await votes([0, 1, 1, 0, 0, 0])
        await call(peer, "pick", choice=2)
        await votes([0, 2, 0, 0, 0, 0])
        print(f"PASS cursor, stroke, clear and pull in {elapsed*1000:.0f} ms; invitation only, revote allowed",
              flush=True)

        start = now()
        await third.send(t="spotlight", op="pick", round=turn, choice=2)
        await phase("decided")
        state = a._spotlight
        assert state["result"] == b._spotlight["result"]
        assert state["pending"] == b._spotlight["pending"] == ids[2]
        assert state["result"]["winner"] == 2 and not state["result"]["duration_ms"]
        await call(peer, "clear", error="STALE_SPOTLIGHT", round=turn)
        assert before == (host.entry, guest.entry, room.current, room.rev)
        intact()
        print(f"PASS unanimous agreement in {(now()-start)*1000:.0f} ms, current movie uninterrupted", flush=True)
        await submit(host, "control.seek", scope="room", pos=38.5)
        await play(ids[2], automatic=True)
        await phase("idle")
        assert a._spotlight["next_id"] == b._spotlight["next_id"] == ids[1]

        choices = ids[3:6]
        await call(owner, "start", ids=choices)
        await phase("open")
        assert a._spotlight["ids"] == choices
        await third.send(t="spotlight", op="pick", round=a._spotlight["round"], choice=2)
        await call(owner, "pick", choice=2)
        await call(peer, "pick", choice=3)
        await votes([0, 2, 1])
        await call(peer, "resolve", error="FORBIDDEN")
        await call(owner, "resolve")
        await phase("decided")
        result = a._spotlight["result"]
        assert result == b._spotlight["result"] and result["weights"] == [0, 2, 1]
        assert result["winner"] in (2, 3) and result["duration_ms"] == 1800
        assert (result["seed"] + result["steps"]) % len(choices) == result["winner"] - 1
        winner = choices[result["winner"] - 1]
        assert a._spotlight["pending"] == b._spotlight["pending"] == winner
        await third.flush()
        assert [m["spotlight"] for m in third.messages if m["t"] == "spotlight"][-1]["result"] == result
        print("PASS 2:1 draw, same 1800 ms animation and winner on all three clients", flush=True)
        await a.on_call("next", {})
        await play(winner)
        await phase("idle")
        assert a._spotlight["next_id"] == b._spotlight["next_id"] == ids[1]

        start = now()
        await call(owner, "start", ids=ids[6:8])
        await phase("open")
        turn = a._spotlight["round"]
        await third.send(t="spotlight", op="pick", round=turn, choice=1)
        await votes([1, 0])

    await until(lambda: "voter" not in room.members)
    await votes([0, 0])
    async with participant(server.port, "later") as (late, snapshot):
        assert not snapshot["eligible"] and snapshot["phase"] == "open"
        await late.send(t="spotlight", op="pick", choice=1, round=turn)
        await late.flush()
        await call(peer, "pick", choice=2)
        await votes([0, 1])
        await phase("decided", 13)
        elapsed = now() - start
        assert 9.5 <= elapsed < 13, elapsed
        assert a._spotlight["pending"] == b._spotlight["pending"] == ids[7]
        print(f"PASS disconnected vote retired, late viewer excluded, timeout decided in {elapsed:.2f}s",
              flush=True)
    # Take the winner, then rejoin ordinary playback at the skipped episode.
    # The two previous winners must not be replayed in the remaining order.
    for expected in (ids[7], ids[1], ids[3]):
        assert a._spotlight["next_id"] == b._spotlight["next_id"] == expected
        await a.on_call("next", {})
        await play(expected)
        await phase("idle")
    assert a._spotlight["next_id"] == b._spotlight["next_id"] == next(i for i in ids[4:6] if i != winner)
    print("PASS skipped episode resumed, no discarded candidates or repeated winners", flush=True)
    await legacy.flush()
    assert all("spotlight" not in m and not m["t"].startswith("spotlight") for m in legacy.messages[1:])
    assert [m["current"] for m in legacy.messages if m["t"] == "playlist"][-1] == room.current
    assert "legacy" in room.members
    intact()
    print("PASS v1 spectator stayed connected, ordinary playlist only, no spotlight frames")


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
                    desktop(host) as owner, desktop(guest) as peer, member(server.port, "legacy") as legacy:
                await exercise(host, guest, owner, peer, legacy, server, origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-spotlight-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
