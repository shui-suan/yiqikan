"""A real pair of mpv clients. Prove that undo cannot move a newer timeline."""
import asyncio
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, submit, until


async def exercise(host, friend, room, origin):
    owner, peer = host.plugins["sync"], friend.plugins["sync"]
    await owner.on_call("add", {"input": origin + "/film.mkv", "play": True})
    await until(lambda: host.frame_ready and friend.frame_ready and owner._on_current() and peer._on_current())
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and (friend.pos or 0) > .4 and (host.pos or 0) > .4)
    await submit(host, "control.pause", scope="room")
    await until(lambda: room.paused and host.m["pause"] and friend.m["pause"] and not owner.pending_ctl)
    await submit(host, "control.seek", scope="room", pos=4)
    await until(lambda: abs((host.pos or 0)-4)<.2 and abs((friend.pos or 0)-4)<.2)
    rev = room.rev
    assert owner.seek_undo
    binding = dict(entry=host.entry, room_session=owner._room_session, room_item_id=str(owner.current))
    async with desktop(host) as panel:
        async def skip(scope):
            response = await panel.ask("control.skip_intro", seconds=11, scope=scope, **binding)
            assert response["ok"], response.get("error")
            return response["data"]["undo"]["undo_id"]

        async def undo(ticket):
            return await panel.ask("control.undo_seek", entry=host.entry, undo_id=ticket)

        token = await skip("personal")
        await until(lambda: owner.private and abs(host.pos-15)<.2)
        assert room.rev == rev and abs(friend.pos-4)<.2
        assert (await undo(token))["ok"]
        await until(lambda: abs(host.pos-4)<.2)
        assert owner.private and abs(friend.pos-4)<.2 and room.rev == rev
        assert (await undo(token))["error"]["code"] == "STALE_SEEK"
        print("ok personal skip 4 -> 15 -> 4, no public revision, duplicate undo refused")
        await owner.on_call("back", {})
        await until(lambda: owner._on_current() and not owner.after_load and host.m["pause"])
        token = await skip("room")
        await until(lambda: abs(host.pos-15)<.2 and abs(friend.pos-15)<.2 and room.rev == rev+1)
        assert (await undo(token))["ok"]
        await until(lambda: abs(host.pos-4)<.2 and abs(friend.pos-4)<.2 and room.rev == rev+2)
        print("ok shared skip and guarded undo on both clients, final", host.pos, friend.pos)
        await submit(host, "control.seek", pos=21, scope="room")
        await until(lambda: abs(host.pos-21)<.2 and abs(friend.pos-21)<.2)
        state = await panel.ask("control.seek_state", entry=host.entry)
        token = state["data"]["undo"]["undo_id"]
        await submit(friend, "control.seek", pos=24, scope="room")
        await until(lambda: abs(host.pos-24)<.2 and abs(friend.pos-24)<.2)
        assert (await undo(token))["error"]["code"] == "STALE_SEEK"
        assert room.rev == rev+4 and abs(room.pos-24)<.2
        print("ok friend moved room to 24, outdated undo refused, both stayed at 24")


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
    with tempfile.TemporaryDirectory(prefix="yqk-undo-") as tmp:
        asyncio.run(main(Path(tmp)))
