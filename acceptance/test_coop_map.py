"""Two real mpv players, a third voter and a wire-level v1 route spectator.

Only a generated clip is played. Even the blind pick is staged without opening
its public URL. No browser profile, external site or installed player is used.
"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from yqk.common import MAX_LINE, PROTO_VERSION, decode, encode


class Wire:
    """Do not use NetClient: its capability filter could mask a server leak."""

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.messages = []

    async def read(self):
        message = decode(await asyncio.wait_for(self.reader.readline(), 5))
        self.messages.append(message)
        return message

    async def send(self, **msg):
        self.writer.write(encode(msg))
        await self.writer.drain()

    async def flush(self):
        # Pong fences all previously broadcast events on this connection.
        stamp = now()
        await self.send(t="ping", c=stamp)
        while True:
            msg = await self.read()
            if msg["t"] == "pong" and msg["c"] == stamp:
                return


@asynccontextmanager
async def member(port, name, coop=False):
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=16 * MAX_LINE)
    wire = Wire(reader, writer)
    try:
        welcome = await wire.read()
        assert welcome["t"] == "welcome" and welcome["coop"] is True
        await wire.send(t="hello", v=PROTO_VERSION, name=name, room="test", sid="sid-" + name,
                        spire=True, **({"coop": True} if coop else {}))
        assert (await wire.read())["t"] == "joined"
        snapshot = await wire.read()
        assert snapshot["t"] == "room" and ("coop" in snapshot) == coop
        assert snapshot["spire"]["phase"] == "idle"
        yield wire
    finally:
        writer.close()
        await writer.wait_closed()


async def exercise(host, guest, owner, peer, voter, legacy, room, origin):
    a, b = host.plugins["sync"], guest.plugins["sync"]

    async def call(window, op, error=None, **fields):
        sync = a if window is owner else b
        args = dict(op=op, room_session=sync._room_session)
        if op not in ("get", "plan", "report"):
            args["round"] = sync._coop["round"]
        reply = await window.ask("plugin.call", plugin_id="sync", action="room.coop", args={**args, **fields})
        if error:
            assert not reply["ok"] and reply["error"]["code"] == error, reply.get("error")
            return
        assert reply["ok"], reply.get("error")
        return reply["data"]

    async def phase(name, level):
        await until(lambda: all(s._coop and s._coop["phase"] == name and s._coop["level"] == level
                                for s in (a, b)))
        assert a._coop["round"] == b._coop["round"]

    async def play(item):
        if room.current != item:
            await a.on_call("next", {})
        await until(lambda: a.loaded_item == b.loaded_item == room.current == item
                    and host.frame_ready and guest.frame_ready)
        await submit(host, "control.play", scope="room")
        await until(lambda: not room.paused and all(not p.m["pause"] and (p.pos or 0) > .2 for p in (host, guest)))

    def signals(window):
        sync = a if window is owner else b
        events = [dict(e["data"]) for e in window.seen("plugin.event") if e["name"] == "coop_signal"]
        for event in events:
            session = event.pop("room_session")
            assert session == sync._room_session
        return events

    await phase("idle", 0)
    for n in range(1, 8):
        await a.on_call("add", dict(input=f"{origin}/clip{n}.mkv", play=n == 1))
        await until(lambda: len(a.items) == len(b.items) == n)
    first, left, center, right, x, y, finale = [row["id"] for row in a.items]
    await play(first)
    original = list(room.items)
    entries = host.entry, guest.entry, room.current
    draft = [dict(kind="fork", ids=[left, center, right]), dict(kind="fork", ids=[x, y]),
             dict(kind="rest", ids=[]), dict(kind="blind", ids=[]), dict(kind="finale", ids=[finale])]
    await call(peer, "start", error="FORBIDDEN", layers=draft)
    await call(owner, "start", layers=draft)
    await phase("choosing", 1)
    seats = {row["name"]: row["seat"] for row in a._coop["seats"]}
    assert seats.keys() == {"host", "guest", "voter"}
    assert (a._coop["me"], b._coop["me"]) == (seats["host"], seats["guest"])
    old_round = a._coop["round"]
    await call(peer, "stroke", error="BAD_REQUEST", points=[[0, 0], [1, 2]])
    await call(peer, "ping", error="STALE_ROOM", room_session="old", level=1, choice=1)
    started = now()
    await call(peer, "stroke", points=[[.1, .2], [.8, .4]])
    await call(peer, "ping", level=1, choice=3)
    await call(peer, "clear")
    await until(lambda: len(signals(owner)) == len(signals(peer)) == 3)
    elapsed = now() - started
    events = signals(owner)
    assert events == signals(peer)
    assert [e["op"] for e in events] == ["stroke", "ping", "clear"]
    assert all(e["round"] == old_round and e["seat"] == seats["guest"] for e in events)
    assert [e["ttl_ms"] for e in events] == [8000, 1500, 0]
    assert all(e["color"] == (seats["guest"] - 1) % 8 for e in events)
    assert events[0]["points"] == [[.1, .2], [.8, .4]]
    assert (events[1]["level"], events[1]["choice"]) == (1, 3)
    await voter.flush()
    assert [m["signal"] for m in voter.messages if m["t"] == "coop_signal"] == events
    print(f"PASS stroke, ping and clear delivered to all three voters in {elapsed * 1000:.0f} ms")

    await asyncio.gather(call(owner, "pick", choice=3), call(peer, "pick", choice=3))
    await until(lambda: a._coop["votes"] == b._coop["votes"] == [0, 0, 2])
    assert set(a._coop["voters"][2]) == {seats["host"], seats["guest"]}
    assert room.items == original and (host.entry, guest.entry, room.current) == entries
    started = now()
    await voter.send(t="coop", op="pick", round=old_round, choice=3)
    await phase("watching", 1)
    assert a._coop["path"][-1]["selected"] == right
    assert a._coop["path"][-1]["skipped"] == [left, center]
    assert a._coop["result"]["weights"] == [0, 0, 3] and not a._coop["result"]["duration_ms"]
    await call(peer, "clear", error="STALE_COOP", round=old_round)
    assert room.items[1]["id"] == right and entries == (host.entry, guest.entry, room.current)
    print(f"PASS three unanimous votes staged option 3 in {(now()-started)*1000:.0f} ms without interrupting playback")
    await play(right)
    await call(owner, "complete")
    await phase("choosing", 2)
    await voter.send(t="coop", op="pick", round=a._coop["round"], choice=1)
    await asyncio.gather(call(owner, "pick", choice=1), call(peer, "pick", choice=2))
    await until(lambda: a._coop["votes"] == b._coop["votes"] == [2, 1])
    assert a._coop["voters"] == b._coop["voters"]
    assert set(a._coop["voters"][0]) == {seats["host"], seats["voter"]}
    assert a._coop["voters"][1] == [seats["guest"]]
    await call(peer, "resolve", error="FORBIDDEN")
    await call(owner, "resolve")
    await phase("watching", 2)
    result = a._coop["result"]
    assert result == b._coop["result"] and result["weights"] == [2, 1] and result["winner"] in (1, 2)
    assert {"seed", "steps", "duration_ms"} <= result.keys()
    assert result["duration_ms"] > 0 and (result["seed"] + result["steps"]) % 2 == result["winner"] - 1
    chosen = (x, y)[result["winner"] - 1]
    assert a._coop["path"][-1]["selected"] == chosen
    assert room.items[2]["id"] == chosen and room.current == right
    await voter.flush()
    assert [m["coop"] for m in voter.messages if m["t"] == "coop"][-1]["result"] == result
    print("PASS 2:1 weighted draw, identical result and animation on all participants, winner", result["winner"])
    await play(chosen)
    await call(owner, "complete")
    await phase("resting", 3)
    await until(lambda: all(s._afterglow and s._afterglow["phase"] == "open"
                            and s._afterglow["item"] == chosen for s in (a, b)))
    await call(owner, "complete")
    await phase("choosing", 4)
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    await call(peer, "submit", url=url, title="本场惊喜")
    await until(lambda: a._coop["pool"] == b._coop["pool"] == 1)
    await voter.flush()
    await legacy.flush()
    for text in (owner.raw, str(voter.messages), str(legacy.messages)):
        assert url not in text and "本场惊喜" not in text
    await call(owner, "resolve")
    await phase("watching", 4)
    await until(lambda: len(a.items) == len(b.items) == 8)
    assert all(s.items[3]["uri"] == url and s.items[3]["by"] == "盲盒" for s in (a, b))
    await call(owner, "complete")
    await phase("choosing", 5)
    await call(owner, "resolve")
    await phase("watching", 5)
    assert room.current == chosen and room.items[3]["id"] == finale
    await play(finale)
    await call(owner, "complete")
    await phase("finished", 5)
    report = (await call(owner, "report"))["markdown"]
    assert report == (await call(peer, "report"))["markdown"]
    assert "遗憾岔路" in report and "本场惊喜" in report and len(a._coop["path"]) == 5
    assert [step["kind"] for step in a._coop["path"]] == ["fork", "fork", "rest", "blind", "finale"]
    assert a._coop["path"] == b._coop["path"]
    # Briefly loading each stop must not mint tickets. A shared reaction
    # qualifies the finale and should preserve the whole route on both ends.
    for player in (host, guest):
        assert not player.journal.request("diary.list", {})["items"]
    for player, sync in ((host, a), (guest, b)):
        await submit(player, "plugin.call", plugin_id="sync", action="room.pulse",
                     args={"room_session": sync._room_session, "kind": "tap"})
    await until(lambda: all(p.journal.current["moments"] for p in (host, guest)))
    for player in (host, guest):
        archive = player.journal.request("diary.list", {})
        assert len(archive["items"]) == 1, archive["stats"]
        assert archive["items"][0]["marks"]["stops"] == 5, archive["stats"]
        assert archive["items"][0]["marks"]["resonance"] == 1, archive["stats"]
    print("PASS both local archives include the entire five-stop metro path")
    assert a._coop["path"][1]["skipped"] == [x if chosen == y else y]
    assert all(s not in report for s in ("http", ".mkv", "host", "guest", "sid-voter", a.sid, b.sid))
    await legacy.flush()
    assert not any(msg["t"].startswith("coop") or "coop" in msg for msg in legacy.messages[1:])
    assert [m["current"] for m in legacy.messages if m["t"] == "playlist"][-1] == finale
    assert "legacy" in room.members and room.current == finale
    pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
    assert abs(pts[1] - pts[0]) < .5, pts
    print(f"PASS rest + reviews, blind pick, finale and matching redacted reports, "
          f"legacy socket retained with no map frames, PTS delta {abs(pts[1]-pts[0])*1000:.0f} ms")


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
                    desktop(host) as owner, desktop(guest) as peer, \
                    member(server.port, "voter", coop=True) as voter, member(server.port, "legacy") as legacy:
                await exercise(host, guest, owner, peer, voter, legacy, server.rooms["test"], origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-coop-map-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
