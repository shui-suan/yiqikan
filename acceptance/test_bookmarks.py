"""Real headless desktop controls in a two-player room, with isolated books."""
import asyncio
import json
from pathlib import Path
import tempfile

from test_market_playback import desktop
from yqk.mpvipc import MpvError
from test_room_live import Entry, runtime
from test_room_stall import Server, Stream, client, make_clip, submit, until


async def request(session, action, **args):
    result = await session.ask("bookmark." + action, **args)
    assert result["ok"], (action, result.get("error"))
    return result["data"]


async def exercise(host, friend, room, origin):
    owner, peer = host.plugins["sync"], friend.plugins["sync"]
    await owner.on_call("add", {"input": origin + "/film.mkv", "play": True})
    await until(lambda: host.frame_ready and friend.frame_ready and owner._on_current() and peer._on_current())
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and not host.m["pause"] and (friend.pos or 0) > .2)
    rev = room.rev
    entry = host.entry
    sent = []
    send = owner.net.send

    def trace(msg):
        sent.append(json.dumps(msg, ensure_ascii=False))
        return send(msg)

    owner.net.send = trace
    other = Entry(runtime.instances(host.store.dir)[0], "entry:host")
    assert (await other.connect())["ok"]
    assert (await other.ask("subscribe", topics=["playback"]))["ok"]
    other.origin = "entry:desktop"
    for method in ("hello", "bookmark.list", "control.audio_tracks"):
        assert (await other.ask(method))["error"]["code"] == "FORBIDDEN"
    async with desktop(host) as p, desktop(host) as panel:
        before = await host.mpv.get("time-pos")
        first = await request(p, "add", entry=entry, note="OnlyMe")
        after = await host.mpv.get("time-pos")
        mark = first["item"]
        assert before - .1 <= mark["pos"] <= after + .1
        await until(lambda: bool(panel.seen("bookmark.updated")))
        assert panel.seen("bookmark.updated") == [{"entry": entry}]
        assert "OnlyMe" not in panel.raw
        assert (await request(panel, "list", entry=entry))["items"] == [mark]
        tap = await request(panel, "add", entry=entry, pos=17.231, note="PrivateHighlight", highlight=True)
        target = tap["item"]
        receipt = await request(p, "export", entry=entry)
        assert receipt["filename"].endswith(".md")
        assert "00:17" in receipt["markdown"] and "OnlyMe" not in receipt["markdown"]
        assert "127.0.0.1" not in receipt["markdown"]
        assert "高能" in receipt["markdown"] and "PrivateHighlight" not in receipt["markdown"]
        removed = await request(p, "remove", entry=entry, id=mark["id"])
        assert removed["items"] == [target]
        assert owner._on_current() and not owner.private
        assert not (await p.ask("bookmark.jump", entry=entry, id=target["id"], scope="room"))["ok"]
        assert not (await p.ask("bookmark.jump", entry=entry, id=mark["id"]))["ok"]
        assert owner._on_current() and not owner.private
        real = host.mpv.command

        async def reject(*args, **kwargs):
            if args[0] == "seek":
                raise MpvError("not seekable", "seek")
            return await real(*args, **kwargs)

        host.mpv.command = reject
        try:
            assert not (await p.ask("bookmark.jump", entry=entry, id=target["id"]))["ok"]
            assert owner._on_current() and not owner.private and room.rev == rev
        finally:
            host.mpv.command = real
        peer_before = await friend.mpv.get("time-pos")
        await request(p, "jump", entry=entry, id=target["id"])
        await until(lambda: abs((host.pos or 0) - 17.231) < 1.25)
        await asyncio.sleep(1.1)
        peer_delta = await friend.mpv.get("time-pos") - peer_before
        assert .65 < peer_delta < 4 and abs(host.pos - friend.pos) > 5, peer_delta
        print(json.dumps({"target": 17.231, "host": host.pos, "peer_advance": round(peer_delta, 3)}))
        assert owner.private and peer._on_current()
        assert room.rev == rev and not room.paused
        owner._report(17)
        reports = [msg for s in sent if (msg := json.loads(s)).get("t") == "report"]
        assert reports and reports[-1]["pos"] is None and reports[-1]["item"] is None
        assert not any("OnlyMe" in s or "bookmark" in s or '"t": "ctl"' in s for s in sent)
        assert (await submit(friend, "bookmark.list", entry=friend.entry))["items"] == []
        print("ok  two IPC clients and two real mpv instances, local bookmark and room isolation")
        assert not other.seen("bookmark.updated") and "OnlyMe" not in other.raw
        other.close()
        await owner.on_call("back", {})
        await until(lambda: owner._on_current() and not owner.after_load and not host.m["pause"])
        await until(lambda: abs((host.pos or 0) - (friend.pos or 0)) < .7)
        assert room.rev == rev
        print("ok  host rejoined without moving the shared timeline")

        async def lost_ack(*args, **kwargs):
            response = await real(*args, **kwargs)
            if args[0] == "seek":
                raise MpvError("timeout", "seek")
            return response

        host.mpv.command = lost_ack
        try:
            failed = await p.ask("bookmark.jump", entry=host.entry, id=target["id"])
            assert failed["error"]["code"] == "PLAYER_UNAVAILABLE"
            assert owner.private and peer._on_current()
            owner._report(17)
            report = json.loads(sent[-1])
            assert report["t"] == "report" and report["pos"] is None and report["item"] is None
            assert room.rev == rev and not room.paused
            print("ok  lost local seek acknowledgement kept the position private")
        finally:
            host.mpv.command = real
            owner.net.send = send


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
                    client(root, "peer", server.port) as (friend, _):
                await exercise(host, friend, server.rooms["test"], origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-bookmarks-") as tmp:
        asyncio.run(main(Path(tmp)))
