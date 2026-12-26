"""Two local desktop IPC sessions, an independent viewer and a live TLS room.

Tests real installs and grants during playback without opening any windows.
All app data and synthetic HLS segments live in an isolated temporary folder.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from test_room_live import (Entry, RollingStream, Server, client, command, generate, interaction,
                            room_transport, runtime, stamp, until)
from yqk.common import MAX_LINE
from yqk.queue_store import make_item


@asynccontextmanager
async def desktop(bridge):
    entry = Entry(runtime.instances(bridge.store.dir)[0], "entry:desktop")
    try:
        assert (await entry.connect())["ok"]
        assert (await entry.ask("subscribe", topics=["plugins", "playback"]))["ok"]
        yield entry
        assert entry.longest <= MAX_LINE
    finally:
        entry.close()


async def call(entry, action, **payload):
    result = await entry.ask("market." + action, **payload)
    assert result["ok"], (action, result.get("error"))
    return result["data"]


async def install(panel, pid):
    info = await call(panel, "detail", id=pid)
    obj = info["manifest"]
    await call(panel, "install", id=pid, version=obj["version"], grants=obj["permissions"],
               sha256=info["sha256"], revision=info["revision"])
    return obj


async def change_outfit(panel, player):
    grid = await call(panel, "list", section="avatars", thumbnails=True)
    assert grid["items"] and all(i["thumbnail"] and "png" not in i for i in grid["items"])
    pid = grid["items"][0]["id"]
    obj = await install(panel, pid)
    assert (await call(player, "avatar", id=pid))["png"] == obj["png"]
    old = await call(player, "list", section="avatars", filter="enabled", thumbnails=True)
    assert old["total"] == 1 and old["capacity"]["avatars"]["used"] == 1
    await call(panel, "permissions", id=pid, revision=old["revision"], grants=[])
    stale = await player.ask("market.toggle", id=pid, enabled=True, revision=old["revision"])
    assert not stale["ok"] and stale["error"]["code"] == "STALE"
    assert not (await call(player, "avatars"))["items"]
    denied = await player.ask("market.avatar", id=pid)
    assert not denied["ok"] and denied["error"]["code"] == "NOT_FOUND"
    await call(player, "uninstall", id=pid)
    return obj


async def exercise(host, guest, room, url):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await a.on_call("add", dict(input=url, play=True))
    await until(lambda: host.frame_ready and guest.frame_ready and a._on_current() and b._on_current(), 10)
    await command(host, "play", scope="room")
    await until(lambda: room.live and not room.paused and not host.m["pause"] and not guest.m["pause"])
    assert host.playback_state()["live"] and guest.playback_state()["live"]
    before = host.entry, guest.entry, room.rev
    outgoing, original = [], a.net.send

    def record(message):
        outgoing.append(json.dumps(message, ensure_ascii=False))
        return original(message)

    a.net.send = record
    try:
        marker = "only-on-this-device"
        host.store.add([make_item({"input": "https://example.invalid/" + marker})])
        async with desktop(host) as panel, desktop(host) as player, desktop(guest) as other:
            start = await stamp(host)
            first = await install(panel, "yiqikan.hunter")
            theme = await install(player, "yiqikan.night")
            wave = await install(panel, "yiqikan.wilds")
            await until(lambda: all(e.seen("appearance.updated") and
                                    e.seen("appearance.updated")[-1].get("wavebar") for e in (panel, player)))
            for e in (panel, player):
                style = e.seen("appearance.updated")[-1]
                assert style == dict(theme=theme["defaults"], wavebar=wave["defaults"], seekbar=None)
            page = await call(player, "list", section="features")
            assert page["slots"]["seekbar"]["id"] == wave["id"]
            assert not (await call(panel, "detail", id=first["id"]))["enabled"]
            avatar = await change_outfit(panel, player)
            broken = await player.ask("market.inspect", package="{}")
            assert not broken["ok"] and broken["error"]["code"] == "INVALID_PACKAGE"
            await asyncio.gather(interaction(host, guest, "cinema-check"),
                                 *(call(panel, "list", section="avatars", thumbnails=True) for _ in range(4)))
            for obj in (wave, theme, first):
                await call(player, "uninstall", id=obj["id"])
            await until(lambda: not any(host.market.appearance().values()))
            assert not (await call(other, "list", filter="installed"))["installed"]
            await asyncio.sleep(1.5)
            assert (host.entry, guest.entry, room.rev) == before and not room.paused
            assert await stamp(host) - start > 1 and abs(await stamp(host) - await stamp(guest)) < 1.5
            assert any("cinema-check" in msg for msg in outgoing)
            # Installing or inspecting an image must not dress the wearer or
            # distribute their local library. Sharing an outfit is a separate action.
            traffic = "\n".join(outgoing)
            for key in (marker, first["id"], theme["id"], wave["id"], avatar["id"], avatar["png"]):
                assert key not in traffic and key not in other.raw
            print("PASS local grants, stale edit, slot change, privacy, live playback and gestures",
                  "max IPC bytes", max(e.longest for e in (panel, player, other)))
    finally:
        a.net.send = original


async def main():
    with TemporaryDirectory(prefix="yqk-market-room-") as tmp:
        root = Path(tmp)
        generate(root, 1)
        stream = RollingStream(root, SimpleNamespace(window=8, segment_seconds=1, media_delay_ms=0,
                                                     lost_segment=False))
        http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
        url = "http://127.0.0.1:%d/stream" % http.sockets[0].getsockname()[1]
        server = Server()
        async with http:
            code = room_transport.new_key()
            await server.start(host="127.0.0.1", port=0, tls=room_transport.context(code, server=True))
            try:
                invite = room_transport.invite("server", "127.0.0.1:%d" % server.port, code, "test")
                async with client(root, "host", server.port, hall=True, invitation=invite) as (host, hs), \
                        client(root, "guest", server.port, hall=True, invitation=invite) as (guest, gs):
                    await exercise(host, guest, server.rooms["test"], url)
                    assert not hs and not gs
            finally:
                await server.stop()


if __name__ == "__main__":
    asyncio.run(main())
