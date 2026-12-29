"""Two real, hidden mpv processes. No external sites or real media required."""
import asyncio
import json
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, client, make_clip, submit, until


async def exercise(root, clip, host, guest, window, room):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await until(lambda: len(a.members) == len(b.members) == 2)
    # Match the packaged desktop policy instead of the standalone mpv plug-in default.
    for sync in (a, b):
        sync.privacy = sync.finder.privacy = "hash"
    assert a.get_ui_state()["pulse"] and b.get_ui_state()["pulse"]
    assert a._episode_capable and b._presence_capable
    assert guest.capabilities["diary"]
    wires = []
    real_send = b.net.send

    def record(frame):
        wires.append(frame.copy())
        return real_send(frame)

    b.net.send = record

    async def ask(action, error=None, **args):
        args.setdefault("room_session", b._room_session)
        res = await window.ask("plugin.call", plugin_id="sync", action="room." + action, args=args)
        if error:
            assert not res["ok"] and res["error"]["code"] == error, res.get("error")
        else:
            assert res["ok"], res.get("error")
            return res["data"]

    async def diary(action, **args):
        res = await window.ask("diary." + action, **args)
        assert res["ok"], res.get("error")
        return res["data"]

    def presence(name):
        return next(m for m in a.get_ui_state()["members"] if m["name"] == b.my_name).get("activity") == name

    # Both files have different names; no shared media directories.
    media = root / "local-only-directory"
    media.mkdir()
    for i in (1, 2):
        original = root / ("OwnersShow S01E%02d.mkv" % i)
        original.write_bytes(clip)
        (media / ("PrivateVersion EP%02d.mkv" % i)).write_bytes(clip)
        await submit(host, "plugin.call", plugin_id="sync", action="room.add",
                     args={"input": str(original), "play": i == 1})
    await until(lambda: len(b.items) == 2 and host.frame_ready and b._missing_now())
    await until(lambda: presence("missing"))
    assert b.items[0]["series_id"] == b.items[1]["series_id"] and b.items[1]["episode"] == 2
    assert "OwnersShow" not in json.dumps(b.items)
    first = b.current
    await ask("substitute", room_item_id=str(first), path=str(media / "PrivateVersion EP01.mkv"))
    await until(lambda: b._on_current() and guest.frame_ready)
    await submit(host, "control.pause", scope="room")
    await submit(host, "control.seek", scope="room", pos=12)
    await until(lambda: abs((guest.pos or 0) - 12) < .3 and presence("ready"))
    await submit(guest, "control.seek", scope="personal", pos=3, mode="absolute")
    await until(lambda: presence("rewinding") and a.members[b.my_name].get("lag_s") == 9)
    await ask("pulse", "NOT_FOLLOWING", kind="tap")
    assert room.current == first and room.paused
    await ask("back")
    await until(lambda: presence("ready") and b._on_current())
    print("PASS missing, ready, independent replay 9s, blocked pulse, back")
    await ask("pulse", "BAD_REQUEST", kind="hold", strength=True)
    await ask("pulse", "BAD_REQUEST", kind="tap", text="arbitrary")
    await ask("pulse", "STALE_ROOM", room_session="old", kind="tap")
    await submit(host, "plugin.call", plugin_id="sync", action="room.pulse",
                 args={"room_session": a._room_session, "kind": "hold", "strength": 3})
    assert (await ask("pulse", kind="tap"))["sent"]
    assert not (await ask("pulse", kind="tap"))["sent"]
    await until(lambda: bool(guest.journal.current["moments"]) and bool(host.journal.current["moments"]))
    assert 'room.pulse' in window.raw
    face = await diary("list")
    assert face["stats"]["sessions"] == face["stats"]["resonance_count"] == 1
    key = face["items"][0]["id"]
    event = (await diary("get", id=key))["moments"][0]
    assert event["kind"] == "resonance" and len(event["peers"]) == 2 and abs(event["pos"] - 12) < .3
    md = (await diary("export", id=key))["markdown"]
    assert "同频" in md and not any(x in md for x in (a.my_name, b.my_name, "PrivateVersion"))
    print("PASS paired pulse, cooldown, local ticket and anonymous export")
    await submit(host, "plugin.call", plugin_id="sync", action="room.select", args={"id": b.items[1]["id"]})
    await until(lambda: b.current != first and b.get_ui_state()["episode_available"])
    assert b._missing_now() and not b._on_current()
    fields = {"room_item_id": str(b.current)}
    offer = (await ask("episode_candidate", **fields))["candidate"]
    assert offer["episode"] == 2 and str(media) not in str(offer)
    await ask("match_episode", "STALE_MEDIA", **fields, token="wrong")
    await ask("match_episode", **fields, token=offer["token"])
    await until(lambda: guest.frame_ready and b._on_current() and guest.m["path"].endswith("EP02.mkv"))
    assert guest.is_substitute()
    await ask("match_episode", "STALE_MEDIA", **fields, token=offer["token"])
    await submit(host, "control.play", scope="room")
    await until(lambda: not guest.m["pause"] and (guest.pos or 0) > .2)
    for data in (json.dumps(wires), (root / "guest/diary.json").read_text(encoding="utf-8")):
        assert "PrivateVersion" not in data and "local-only-directory" not in data and offer["token"] not in data
    await diary("delete", id=key)
    assert (await diary("list"))["stats"]["sessions"] == 0
    await diary("prefs", enabled=False)
    assert guest.journal.current is None and not (await diary("list"))["enabled"]
    print("PASS confirmed EP02 only once, resumed both players, protected paths, delete and disable")


async def main(root):
    clip = make_clip(root)
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        async with client(root, "host", server.port, control=True) as (host, _), \
                client(root, "guest", server.port, control=True) as (guest, _), desktop(guest) as window:
            await exercise(root, clip, host, guest, window, server.rooms["test"])
    finally:
        await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-room-extras-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
