"""Two isolated mpv processes, desktop IPC and a real room with a synthetic movie."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until


async def exercise(host, guest, room, origin):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await until(lambda: a._afterglow and b._afterglow and a._chain and b._chain)
    for n in range(1, 4):
        await a.on_call("add", {"input": f"{origin}/clip{n}.mkv", "play": n == 1})
        await until(lambda: len(a.items) == len(b.items) == n)
        if n == 1:
            await until(lambda: host.frame_ready and guest.frame_ready)
            await submit(host, "control.play", scope="room")
            await until(lambda: not host.m["pause"] and (guest.pos or 0) > .2)
    first, second, third = [item["id"] for item in a.items]
    before = host.entry, guest.entry, room.rev, room.current
    start_pts = await host.mpv.get("time-pos")

    async with desktop(host) as owner, desktop(guest) as peer:
        async def call(window, kind, op, error=None, **fields):
            sync = a if window is owner else b
            args = dict(room_session=sync._room_session, op=op)
            write = op not in ("get", "export")
            if write:
                args["round"] = getattr(sync, "_" + kind)["round"]
            answer = await window.ask("plugin.call", plugin_id="sync", action="room." + kind,
                                      args={**args, **fields})
            if error:
                assert not answer["ok"] and answer["error"]["code"] == error, answer.get("error")
                return
            assert answer["ok"], answer.get("error")
            if write:
                assert answer["data"] == {"submitted": True}
            return answer["data"]

        def both(key, value):
            return all(s._afterglow[key] == value for s in (a, b))

        await call(peer, "afterglow", "start", "FORBIDDEN", item=first)
        await call(owner, "afterglow", "start", item=first)
        await until(lambda: both("phase", "open") and both("total", 2))
        note = "这段配乐太好听了"
        await call(peer, "afterglow", "submit", text=note, mood="love")
        await until(lambda: both("count", 1))
        assert not (await call(owner, "afterglow", "get"))["cards"]
        assert note not in owner.raw and not a._afterglow["submitted"] and b._afterglow["submitted"]
        await call(peer, "afterglow", "reveal", "FORBIDDEN")
        sent = now()
        await call(owner, "afterglow", "submit", text="结尾好暖", mood="moved")
        await until(lambda: both("phase", "revealed"))
        elapsed = now() - sent
        for window in (owner, peer):
            # The rooms summary is also visible to the extension. Only a
            # deliberate desktop query may retrieve other viewers' text.
            assert note not in window.raw
            view = await call(window, "afterglow", "get")
            assert {c["text"] for c in view["cards"]} == {note, "结尾好暖"}
        report = (await call(owner, "afterglow", "export"))["markdown"]
        assert report == (await call(peer, "afterglow", "export"))["markdown"] and note in report
        print("PASS hidden reviews, two submissions -> reveal %.0f ms, matching mementos" % (elapsed * 1000))

        await call(owner, "chain", "start")
        await until(lambda: a._chain["eligible"] and b._chain["phase"] == "active")
        assert not b._chain["eligible"]
        state = await call(owner, "chain", "get")
        assert set(state["choices"]) == {second, third}
        await call(owner, "chain", "pick", id=third)
        await until(lambda: b._chain["eligible"] and a._chain["count"] == 1)
        await call(peer, "chain", "pick", id=second, room_session="old", error="STALE_ROOM")
        await call(peer, "chain", "pick", id=second)
        await until(lambda: a._chain["count"] == b._chain["count"] == 2)
        await call(owner, "chain", "finish")
        await until(lambda: all(s._chain["phase"] == "finished" for s in (a, b)))
        tickets = []
        for player in (host, guest):
            key = player.journal.current["id"]
            ticket = player.journal.request("diary.get", {"id": key})
            assert len(ticket["relay"]) == 2 and len(ticket["afterglow"]) == 2
            tickets.append(key)
        for window, plugin in ((owner, a), (peer, b)):
            assert [i["id"] for i in plugin.items] == [first, third, second]
            assert [i["id"] for i in (await call(window, "chain", "get"))["path"]] == [third, second]
        path = (await call(owner, "chain", "export"))["markdown"]
        assert path == (await call(peer, "chain", "export"))["markdown"]
        assert not any(token in report + path for token in ("http", "127.0.0.1", a.sid, b.sid, "host", "guest"))
        assert before == (host.entry, guest.entry, room.rev, room.current) and not room.paused
        await until(lambda: (host.pos or 0) > start_pts + .2)
        pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        assert abs(pts[0] - pts[1]) < .5, pts
        print("PASS relay order 1,3,2, redaction, no playback interruption, PTS delta %.0f ms"
              % (1000 * abs(pts[0] - pts[1])))

        await call(owner, "afterglow", "cancel")
        await until(lambda: both("phase", "idle"))
        await submit(host, "control.seek", scope="room", pos=38)
        await until(lambda: both("phase", "open") and both("item", first) and room.current == third, 10)
        await until(lambda: a.current == b.current == third and host.frame_ready and guest.frame_ready)
        await call(peer, "afterglow", "submit", text="片尾还在回味", mood="calm")
        await until(lambda: both("count", 1))
        await call(owner, "afterglow", "reveal")
        await until(lambda: both("phase", "revealed"))
        assert len((await call(peer, "afterglow", "get"))["cards"]) == 1
        # Room selection can reach both clients while frame_ready still
        # describes the *previous* mpv entry. Keep the review racing the
        # transition, but inspect the next ticket only after both loads.
        await until(lambda: all(
            sync.loaded_item == third and player.entry != old_entry
            and player.frame_ready and player.journal.entry == player.entry
            and player.journal.current is not None
            for player, sync, old_entry in ((host, a, before[0]), (guest, b, before[1]))))
        for player, key in zip((host, guest), tickets):
            previous = player.journal.request("diary.get", {"id": key})
            assert previous["afterglow"][0]["text"] == "片尾还在回味" and len(previous["relay"]) == 2
            assert player.journal.current["id"] != key and "afterglow" not in player.journal.current
        print("PASS revealed cards and relay stay on the prior ticket after auto-advance")
        print("PASS real EOF opens reviews for previous item while both players advance to third, manual reveal")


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
                await exercise(host, guest, server.rooms["test"], origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-social-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
