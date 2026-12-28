"""Exercise local poster isolation over two desktop pipes and real mpv."""
import asyncio
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from test_room_stall import MPV, Server, client, make_clip, now, until
from test_market_playback import desktop
from yqk.queue_store import make_item


async def poster(entry, **identity):
    reply = await entry.ask("queue.poster", **identity)
    assert reply["ok"], reply.get("error")
    data = reply["data"]
    image = data.pop("image")
    assert data == identity
    if image is not None:
        assert image.startswith("data:image/jpeg;base64,")
        content = base64.b64decode(image.split(",", 1)[1], validate=True)
        assert content.startswith(b"\xff\xd8") and content.endswith(b"\xff\xd9")
        return content


async def exercise(root):
    os.environ["YQK_RUNTIME_DIR"] = str(root)
    os.environ["YQK_DESKTOP_MPV"] = str(Path(MPV).resolve())
    make_clip(root)
    movie = root / "私人 离线 標本.mkv"
    (root / "test.mkv").rename(movie)
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        async with client(root, "first", server.port, control=True) as (host, _), \
                client(root, "second", server.port, control=True) as (guest, _), \
                desktop(host) as panel, desktop(guest) as peer:
            uid = host.store.add([make_item({"input": str(movie)})])["ids"][0]
            assert not (await panel.ask("queue.poster", id=uid, path=str(movie)))["ok"]
            start = now()
            image = await poster(panel, id=uid)
            assert image and len(image) <= 42000
            first = now()
            assert await poster(panel, id=uid) == image
            print("PASS personal JPEG %d B, first %.1f ms, cached %.1f ms" %
                  (len(image), (first - start) * 1000, (now() - first) * 1000))
            host_room = host.plugins["sync"]
            peer_room = guest.plugins["sync"]
            await host_room._share(uid, play=False, queue_only=True)
            await until(lambda: host_room.items and peer_room.items)
            key = str(host_room.items[0]["id"])
            assert await poster(panel, room_session=host_room._room_session, room_item_id=key) == image
            assert await poster(peer, room_session=peer_room._room_session, room_item_id=key) is None
            assert await poster(panel, room_session=peer_room._room_session, room_item_id=key) is None
            assert not host.m.get("path") and not guest.m.get("path")
            print("PASS two clients, shared source local only, stale session rejected, no playback")
            fake = root / "not-a-film.mp4"
            fake.write_bytes(b"#EXTM3U\n#EXTINF:1\nhttps://invalid.invalid/\n")
            bad_id = host.store.add([make_item({"input": str(fake)})])["ids"][0]
            assert await poster(panel, id=bad_id) is None
            movie.unlink()
            assert await poster(panel, id=uid) is None
            print("PASS no arbitrary path, fake playlist or stale cached image")
    finally:
        await server.stop()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-posters-") as work:
        asyncio.run(exercise(Path(work)))
