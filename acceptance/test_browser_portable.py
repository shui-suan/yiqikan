"""Native Messaging port, two mpv clients and a real temporary room.

Only the Bilibili metadata is supplied locally. No profile or registration changes.
"""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from test_series_room import BASE, metadata, url, _Lookup
from test_room_stall import SRC, Server, Stream, client, make_clip, submit, until

sys.path.insert(0, str(SRC / "tests"))
from test_native_host import Browser


async def exercise(root, host, friend, room):
    sync, peer = host.plugins["sync"], friend.plugins["sync"]
    timeline = room.rev, room.current, host.entry, friend.entry
    start = friend.pos
    sent, send = [], sync.net.send

    def watch(message):
        sent.append(message)
        return send(message)

    native = Browser(str(SRC / "scripts/yiqikan/native_host.py"), str(root / "owner"))
    native.env["YQK_BROWSER_PORTABLE"] = "1"
    await native.open()

    async def ok(kind, **args):
        reply = await native.ask(kind, timeout=8, **args)
        assert reply["ok"], (kind, reply["error"])
        return reply["data"]

    try:
        hello = await ok("hello")
        assert hello["mode"] == "live"
        state = next(p for p in hello["snapshot"]["plugins"] if p["plugin_id"] == "sync")["ui"]
        session = state["room_session"]
        assert session == sync._room_session
        with patch.object(sync.net, "send", watch), patch.object(_Lookup, "fetch", metadata):
            await ok("queue.add", items=[{"input":url(4), "client_item_id":"browser-portable-1"}], select=False)
            assert [r["uri"] for r in host.store.load()["items"]] == [url(4)]
            assert not friend.store.load()["items"] and len(room.items) == 1
            for params, code in ((dict(url=url(3), room_session="stale"), "STALE_ROOM"),
                                 (dict(url=BASE+"?p=3&token=sample", room_session=session), "INVALID_MEDIA")):
                r = await native.ask("browser.room.add", **params)
                assert r["error"]["code"] == code, r
            assert not any(m["t"] == "pl_add" for m in sent)
            for n, link in enumerate([url(3), "https://live.bilibili.com/12345"], 2):
                await ok("browser.room.add", url=link, room_session=session)
                await until(lambda: len(peer.items) == n)
                assert peer.items[-1]["uri"] == link
            page = await ok("browser.series.resolve", url=BASE)
            assert page["count"] == 200 and page["room_session"] == session
            assert "PrivateHeaders" not in str(page) and "PrivateStreamURL" not in str(page)
            chosen = dict(token=page["token"], indices=[2, 1], target="room", room_session=session)
            assert (await ok("browser.series.add", **chosen))["submitted"] == 2
            await until(lambda: len(peer.items) == 5)
            assert [r["uri"] for r in peer.items[-2:]] == [url(1), url(2)]
            await until(lambda: friend.pos and friend.pos > start + .4)
            adds = [m for m in sent if m["t"] == "pl_add"]
            assert len(adds) == 3 and all(m["queue_only"] and not m["select"] for m in adds)
            assert not any(m["t"] == "ctl" for m in sent)
            assert not any(value in json.dumps(sent) for value in (
                url(4), "token=sample", "PrivateHeaders", "PrivateStreamURL", page["token"], session))
            assert timeline == (room.rev, room.current, host.entry, friend.entry)
            print("PASS private P4, P3 and live page + P1/P2 queued, no seeks or interruptions")
            print("PASS stale session and private URL blocked, metadata filtered")
    finally:
        await native.close()


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "owner", server.port, control=True) as (host, _), \
                    client(root, "friend", server.port, control=True) as (friend, _):
                await host.plugins["sync"].on_call("add", {"input": origin + "/film.mkv", "play": True})
                await until(lambda: host.frame_ready and friend.frame_ready)
                await submit(host, "control.play", scope="room")
                await until(lambda: not host.m["pause"] and (friend.pos or 0) > .2)
                await exercise(root, host, friend, server.rooms["test"])
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-browser-portable-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
