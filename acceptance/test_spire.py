"""Run a full three-stage screening route beside two live mpv processes."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from yqk.queue_store import make_item


async def exercise(owner, peer, host, guest, room):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await until(lambda: all(p._spire and p._spire["phase"] == "idle" for p in (a, b)))
    old = host.entry, guest.entry, room.rev, room.current
    stamp = await host.mpv.get("time-pos")

    async def call(sender, op, error=None, **args):
        plugin = a if sender is owner else b
        payload = {"op": op, "room_session": plugin._room_session}
        write = op not in ("get", "report", "plan")
        if write:
            payload["round"] = plugin._spire["round"]
        reply = await sender.ask("plugin.call", plugin_id="sync", action="room.spire", args={**payload, **args})
        if error:
            assert not reply["ok"] and reply["error"]["code"] == error, reply
            return
        assert reply["ok"], reply.get("error")
        if write:
            assert reply["data"] == {"submitted": True}
        return reply["data"]

    async def phase(name, level):
        await until(lambda: all(p._spire["phase"] == name and p._spire["level"] == level for p in (a, b)))

    for number in range(1, 5):
        await a.on_call("add", {"input": "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=%d" % number,
                                "title": "放映第%d集" % number, "play": False})
    await until(lambda: len(a.items) == len(b.items) == 5)
    ids = [item["id"] for item in a.items[1:]]
    turn = a._spire["round"]
    draft = await call(owner, "plan", ids=ids)
    assert room.spire.phase == "idle" and [r["kind"] for r in draft["layers"]] == ["watch", "fork", "blind"]
    draft["layers"][-1]["ids"] = []  # only a participant's new nomination can win
    await call(peer, "start", "FORBIDDEN", **draft)
    await call(owner, "start", **draft)
    await phase("choosing", 1)
    conflict = await owner.ask("plugin.call", plugin_id="sync", action="room.ballot",
                               args=dict(op="start", room_session=a._room_session, round=a._ballot["round"]))
    assert conflict["error"]["code"] == "SPIRE_ACTIVE"
    await call(owner, "resolve", "STALE_SPIRE", round=turn)
    await call(owner, "report", "SPIRE_PHASE")
    await call(owner, "resolve")
    await phase("watching", 1)
    assert b._spire["path"][-1]["selected"] == ids[0]
    await call(owner, "complete")
    await phase("choosing", 2)
    await call(peer, "pick", "STALE_ROOM", choice=1, room_session="old")
    await asyncio.gather(call(owner, "pick", choice=2), call(peer, "pick", choice=2))
    await until(lambda: a._spire["votes"] == b._spire["votes"] == [0, 2])
    await call(owner, "resolve")
    await phase("watching", 2)
    await until(lambda: a.items[1]["id"] == b.items[1]["id"] == ids[2])
    assert a._spire["path"][-1]["skipped"] == ids[1]
    await call(owner, "complete")
    await phase("choosing", 3)
    print("PASS draft without mutation, guards, watch, two votes, second fork queued, first fork saved")

    url = "https://www.youtube.com/watch?v=abcdefghijk"
    await call(peer, "submit", "BAD_REQUEST", url=url + "&token=private")
    await call(peer, "submit", url=url, title="深夜惊喜")
    await until(lambda: a._spire["pool"] == 1 and b._spire["submitted"])
    seen = await call(owner, "get")
    assert not seen["submitted"] and url not in str(seen) and "深夜惊喜" not in str(seen)
    assert len(room.items) == 5
    started = now()
    await call(owner, "resolve")
    await phase("watching", 3)
    await until(lambda: len(a.items) == len(b.items) == 6)
    latency = now() - started
    assert all(p.items[1]["uri"] == url and p.items[1]["by"] == "盲盒" for p in (a, b))
    await call(owner, "complete")
    await phase("finished", 3)
    assert a._spire["relics"] == {"star": 1, "compass": 1, "moon": 1}
    report = (await call(peer, "report"))["markdown"]
    assert report == (await call(owner, "report"))["markdown"]
    assert "遗憾岔路" in report and "深夜惊喜" in report and "左路" in report
    assert not any(token in report for token in ("http", "host", "guest", "private", "film.mkv", b.sid))
    print(report)
    for page in (owner, peer):
        await until(lambda: any(event["name"] == "room_updated" and event["data"].get("spire") == a._spire
                                for event in page.seen("plugin.event")))
    # A second, independent local draft must stay local, even on the room owner.
    local = (await owner.ask("spire.session", op="get"))["data"]
    assert local["phase"] == "idle"
    personal = [make_item({"input": "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=%d" % i})
                for i in range(51, 54)]
    host.store.add(personal)
    draft = (await owner.ask("spire.session", op="plan", ids=[it["id"] for it in personal]))["data"]
    async with desktop(host) as other:
        begun = await owner.ask("spire.session", op="start", round=local["round"], **draft)
        assert begun["ok"] and begun["data"]["phase"] == "choosing"
        await until(lambda: other.seen("spire.updated") == [begun["data"]])
    assert not peer.seen("spire.updated") and all(it["id"] not in peer.raw for it in personal)
    assert (await call(peer, "get"))["phase"] == "finished"
    await asyncio.sleep(.5)
    assert old == (host.entry, guest.entry, room.rev, room.current)
    assert not room.paused and not host.m["pause"] and not guest.m["pause"]
    pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
    assert min(pts) > stamp and abs(pts[1] - pts[0]) < .5, pts
    print("PASS anonymous draw -> both queues in %.0f ms, matching reports, local isolated, "
          "no reload, PTS delta %.0f ms" % (1000 * latency, 1000 * abs(pts[1] - pts[0])))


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
    with tempfile.TemporaryDirectory(prefix="yqk-spire-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
