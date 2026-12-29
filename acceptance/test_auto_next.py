"""Real keep-open EOF with two desktop subscribers and a legacy host."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from test_replay_playback import ok, solo
from test_room_stall import Server, make_clip, now, until
from yqk.queue_store import make_item


def latest(client):
    events = client.seen("playback.updated")
    return events[-1] if events else {}


async def check(b, panel, player, browser, ids):
    first, second, third = ids
    views = (panel, player)

    async def ended(next_id, name):
        # Seek short of EOF; let the real decoder reach the last frame.
        await ok(player, "control.seek", pos=39, entry=b.entry)
        await until(lambda: all(latest(c).get("ending_next") for c in views))
        for c in views:
            state = latest(c)
            assert state["ended"] and state["entry"] == b.entry and state["item_id"] == b.item_id
            pending = state["ending_next"]
            assert pending["id"] == next_id and pending["title"] == name
            assert 0 < pending["remaining_ms"] <= pending["total_ms"] == 4000
        return now()

    async def cleared():
        await until(lambda: all("ending_next" not in latest(c) for c in views))

    async def running(item):
        await until(lambda: b.frame_ready and b.item_id == item and not b.m.get("pause")
                    and not b.m.get("eof-reached"))

    await ok(panel, "desktop.preferences", end="next")
    await ok(panel, "queue.select", id=first)
    await running(first)
    entry = b.entry
    await ended(second, "EP2.mkv")
    assert (await browser.ask("control.auto_next", op="now", entry=entry))["error"]["code"] == "FORBIDDEN"
    await ok(panel, "control.auto_next", op="cancel", entry=entry)
    await cleared()
    await asyncio.sleep(4.2)
    assert b.entry == entry and b.m["eof-reached"]
    print("ok  two IPC views, cancel holds last frame past deadline")

    await ok(player, "control.toggle_pause", entry=entry)
    await running(first)
    await until(lambda: b.pos is not None and 0 < b.pos < 3)
    await ended(second, "EP2.mkv")
    await ok(panel, "control.seek", pos=5, entry=entry)
    await cleared()
    await until(lambda: not b.m.get("eof-reached") and 4 <= (b.pos or 0) <= 7)
    await ok(player, "control.play", entry=entry)
    await running(first)
    await ended(second, "EP2.mkv")
    await ok(panel, "control.play", entry=entry)
    await cleared()
    await running(first)
    await until(lambda: b.pos is not None and 0 < b.pos < 3)
    print("ok  replay from a held EOF, seek back and replay during countdown")

    await ended(second, "EP2.mkv")
    start = now()
    await ok(panel, "control.auto_next", op="now", entry=entry)
    await running(second)
    await cleared()
    immediate = now() - start
    assert b.entry != entry and immediate < 2, immediate
    start = await ended(third, "EP3.mkv")
    for op in ("cancel", "now"):
        reply = await player.ask("control.auto_next", op=op, entry=entry)
        assert reply["error"]["code"] == "STALE_MEDIA"
    await until(lambda: all(0 < latest(c).get("ending_next", {}).get("remaining_ms", 0) < 3000
                            for c in views))
    await running(third)
    elapsed = now() - start
    await cleared()
    assert 3.7 <= elapsed < 6, elapsed
    assert all(name not in browser.raw for name in ("EP1.mkv", "EP2.mkv", "EP3.mkv"))
    print(f"ok  now {immediate:.3f}s, stale cancel/now refused, natural transition {elapsed:.3f}s")

    # An extension listening for playback doesn't opt into desktop countdowns.
    for c in views:
        await ok(c, "subscribe", topics=[])
    await ok(panel, "queue.select", id=first)
    await running(first)
    start = now()
    await ok(panel, "control.seek", entry=b.entry, pos=39)
    await running(second)
    assert now() - start < 3
    print("ok  no desktop subscription, immediate legacy advance")

    # Go online during the last frame. A late timer must neither open the
    # following personal item nor insert an entry in the new room.
    for c in views:
        await ok(c, "subscribe", topics=["playback", "plugins"])
    await ok(panel, "plugin.toggle", plugin_id="sync", enabled=True)
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        await ended(third, "EP3.mkv")
        await ok(panel, "plugin.call", plugin_id="sync", action="room.connect",
                 args={"server": "127.0.0.1:%d" % server.port, "room": "check", "name": "test"})
        await until(lambda: b.plugins["sync"]._in_room())
        await cleared()
        await asyncio.sleep(4.2)
        assert not server.rooms["check"].items
        assert b.item_id != third and b.loading is None
        print("ok  room connection interrupts countdown without advancing either queue")
    finally:
        await ok(panel, "plugin.call", plugin_id="sync", action="room.disconnect")
        await server.stop()


async def main(root):
    clip = make_clip(root)
    files = [root / f"EP{i}.mkv" for i in range(1, 4)]
    for path in files:
        path.write_bytes(clip)
    async with solo(root, "mpv", None) as (bridge, clients):
        ids = bridge.store.add([make_item({"input": str(p)}) for p in files])["ids"]
        await check(bridge, *clients, ids)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-auto-next-") as temp:
        asyncio.run(main(Path(temp)))
