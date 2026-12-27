"""Two local files, identical images five seconds apart. No shared media directory.

Use --previous with a trusted v0.12.0 tree to exercise a released host and
server against the same new guest. No data folder, user video or network needed.
"""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from test_market_playback import desktop
from test_room_live import released
from test_room_stall import Bridge, FLAGS, MPV, Server, client, submit, until


def make_versions(root):
    files = root / "room.mkv", root / "PrivateEdition.mkv"
    for video, intro in zip(files, (0, 5)):
        # Exactly matching frames after the black intro. Intra-only lossless
        # video avoids GOP rounding or encoder differences in screenshot checks.
        src = "av://lavfi:testsrc2=size=224x126:rate=10:duration=36"
        if intro:
            src += ",tpad=start_duration=5:color=black"
        subprocess.run([MPV, "--no-config", "--load-scripts=no", "--no-audio", "--ovc=ffv1",
                        "--of=matroska", "--o=" + str(video), src], cwd=root, capture_output=True,
                       check=True, timeout=40, creationflags=FLAGS)
    assert files[0].stat().st_size != files[1].stat().st_size
    return files


async def shot(b, dest):
    await b.mpv.command("screenshot-to-file", str(dest), "video")
    return dest.read_bytes()


async def request(panel, action, **args):
    result = await panel.ask("plugin.call", plugin_id="sync", action="room." + action, args=args)
    assert result["ok"], (action, result.get("error"))
    return result["data"]


async def exercise(root, room, host, guest, panel, original, alternate):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    sent = []
    send = b.net.send

    def trace(msg):
        sent.append(msg.copy())
        return send(msg)

    b.net.send = trace
    await a.on_call("add", {"input": str(original), "play": True})
    await until(lambda: host.frame_ready and a._on_current() and b._missing_now())
    if not room.paused:
        await submit(host, "control.pause", scope="room")
        await until(lambda: room.paused and host.m.get("pause"))
    await submit(host, "control.seek", scope="room", pos=8)
    await until(lambda: abs((host.pos or 0) - 8) < .15 and abs(b._expected() - 8) < .15)
    print("ok  follower missing, owner at 8s", flush=True)

    ids = {"room_session": b._room_session, "room_item_id": str(b.current)}
    await request(panel, "substitute", **ids, path=str(alternate))
    await until(lambda: guest.frame_ready and b._on_current() and guest.m.get("pause")
                and abs((guest.pos or 0) - 8) < .15)
    assert guest.is_substitute() and not guest.history.session
    # Explicit local notes are allowed. Neither the file nor its private title
    # should reach a public share, a ticket title or a room member report.
    share = await panel.ask("plugin.call", plugin_id="sync", action="room.share",
                            args={"entry": guest.entry, "room_session": b._room_session})
    assert not share["ok"] and share["error"]["code"] == "FORBIDDEN"
    for note in ("伏笔 <br> **留意**", "https://media.invalid/x?token=Confidential"):
        assert (await panel.ask("bookmark.add", entry=guest.entry, note=note))["ok"]
    plain = await panel.ask("bookmark.export", entry=guest.entry)
    rich = await panel.ask("bookmark.export", entry=guest.entry, include_notes=True)
    assert plain["ok"] and rich["ok"]
    assert "伏笔" not in plain["data"]["markdown"]
    assert r"伏笔 &lt;br&gt; \*\*留意\*\*" in rich["data"]["markdown"]
    for ticket in (plain, rich):
        assert "本机影片" in ticket["data"]["markdown"]
        assert all(s not in ticket["data"]["markdown"] for s in ("Confidential", alternate.stem))
    # Simulate reattaching the desktop backend to the same live mpv. It
    # should recover the privacy marker, never the room or the offset.
    adopted = Bridge(guest.mpv.path, guest.cfg, data_dir=str(root / "adopted"), control=False)
    adopted.mpv = guest.mpv
    await adopted._adopt()
    assert adopted.is_substitute() and adopted.playback_state()["title"] == "本机替代片源"
    assert adopted.history.session is None and not adopted.plugins
    original_frame = await shot(host, root / "reference.png")
    assert await shot(guest, root / "before.png") != original_frame
    ident = dict(ids, entry=guest.entry)

    async def change(**args):
        return await request(panel, "source_offset", **ident, **args)

    # A local offset can be set even if only the owner controls the room.
    await a.on_call("control_mode", {"mode": "host"})
    await until(lambda: b.control_mode == "host")
    rev = room.rev
    assert (await change(offset=4.875))["source_offset"] == 4.875
    assert (await change(step=.125))["source_offset"] == 5
    await until(lambda: guest.frame_ready and abs((guest.pos or 0) - 13) < .05)
    assert await shot(guest, root / "aligned.png") == original_frame
    assert (await change(reset=True))["source_offset"] == 0
    await until(lambda: abs((guest.pos or 0) - 8) < .05)
    await submit(guest, "control.seek", scope="personal", pos=13)
    await until(lambda: b.private and abs((guest.pos or 0) - 13) < .05)
    state = await change(calibrate=True)
    assert state["source_offset"] == 5 and state["substitute"]
    assert state["playback"]["room_pos"] == 8 and state["playback"]["pos"] == 13
    assert not b.private and room.rev == rev and room.paused
    assert await shot(guest, root / "clap.png") == original_frame
    assert not any(m["t"] in ("ctl", "pl_select", "pl_add") for m in sent)
    print("ok  frame comparison different before, identical after +5s and clap", flush=True)

    await submit(host, "control.play", scope="room")
    await until(lambda: not guest.m["pause"] and (host.pos or 0) > 9.1)
    delta = await guest.mpv.get("time-pos") - await host.mpv.get("time-pos")
    assert abs(delta - 5) <= .35, delta
    await submit(host, "control.pause", scope="room")
    await until(lambda: room.paused and guest.m["pause"] and host.m["pause"])
    await submit(host, "control.seek", scope="room", pos=15)
    await until(lambda: abs((guest.pos or 0) - 20) < .05 and abs((host.pos or 0) - 15) < .05)
    assert await shot(guest, root / "seek.png") == await shot(host, root / "peer.png")
    await until(lambda: abs(((room.members["guest"].report or {}).get("pos") or 0) - 15) < .05)
    print("ok  play delta", round(delta, 3), "pause + host seek, local 20 -> room report 15", flush=True)

    await a.on_call("control_mode", {"mode": "free"})
    await until(lambda: b.control_mode == "free")
    await submit(guest, "control.seek", scope="room", pos=22)
    await until(lambda: abs((host.pos or 0) - 17) < .05 and abs((guest.pos or 0) - 22) < .05)
    await submit(guest, "control.seek", scope="room", mode="relative", pos=-2)
    await until(lambda: abs((host.pos or 0) - 15) < .05 and abs((guest.pos or 0) - 20) < .05)
    rev = room.rev
    await submit(guest, "control.seek", scope="personal", pos=18)
    await until(lambda: b.private and abs((guest.pos or 0) - 18) < .05)
    chase = await request(panel, "catchup", id=b.current, room_session=b._room_session)
    assert chase["catchup"]["active"]
    await until(lambda: b._on_current() and not b._chase and guest.m["pause"]
                and abs((guest.pos or 0) - 20) <= .16, 10)
    assert room.rev == rev and room.paused
    print("ok  reverse seek + relative jump + personal catch-up", flush=True)

    # Reuse the same numeric selection after a real transport loss. A stale
    # dialog must not be allowed to revive a local mapping or its offset.
    b.net.writer.close()
    await until(lambda: b._in_room() and b._room_session != ids["room_session"], 14)
    await until(lambda: not b._on_current() and b.lookup.play is None)
    state = b.get_ui_state()
    assert state["source_offset"] == 0 and not state["substitute"]
    for action, args in (("room.source_offset", dict(ident, offset=4)),
                         ("room.substitute", dict(ids, path=str(alternate)))):
        rejection = await panel.ask("plugin.call", plugin_id="sync", action=action, args=args)
        assert not rejection["ok"] and rejection["error"]["code"] == "STALE_ROOM", rejection
    await request(panel, "disconnect")
    assert not b.get_ui_state()["substitute"] and guest.is_substitute()
    assert guest.history.session is None and not guest.store.load()["items"]
    wire = json.dumps(sent, ensure_ascii=False)
    for private in (alternate.stem, "伏笔", "Confidential", str(root), "source_offset", "substitute"):
        assert private not in wire, private
    assert alternate.name not in panel.raw
    assert all(not {"size", "dur"}.intersection(m.get("file") or {}) for m in sent)
    assert alternate.stem not in (root / "guest" / "bookmarks.json").read_text("utf8")
    print("ok  reconnect and leave cleared mapping, no private title, size, path or offset on wire")


async def boundaries(root, room, host, guest, panel, short, long):
    """The member's film lacks the five second opening. Do not end the other playback."""
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await a.on_call("add", {"input": str(long), "play": True})
    await until(lambda: host.frame_ready and a._on_current() and b._missing_now())
    if not room.paused:
        await submit(host, "control.pause", scope="room")
        await until(lambda: room.paused and host.m.get("pause"))
    ids = {"room_session": b._room_session, "room_item_id": str(b.current)}
    await request(panel, "substitute", **ids, path=str(short))
    await until(lambda: guest.frame_ready and b._on_current() and not b.after_load)
    await submit(host, "control.seek", scope="room", pos=3)
    await until(lambda: abs((guest.pos or 0) - 3) < .1)
    await request(panel, "source_offset", **ids, entry=guest.entry, offset=-5)
    await until(lambda: (guest.pos or 0) < .1 and guest.m["pause"])
    await submit(host, "control.play", scope="room")
    await until(lambda: (host.pos or 0) >= 3.6)
    assert guest.m["pause"] and not room.paused and (guest.pos or 0) < .15
    await until(lambda: not guest.m["pause"] and (guest.pos or 0) > .4)
    await submit(host, "control.pause", scope="room")
    await until(lambda: guest.m["pause"] and host.m["pause"])
    await submit(host, "control.seek", scope="room", pos=10)
    await until(lambda: abs((guest.pos or 0) - 5) < .05 and abs((host.pos or 0) - 10) < .05)
    assert await shot(guest, root / "negative.png") == await shot(host, root / "long.png")
    print("ok  omitted opening held at zero, resumed, identical at 10s and 5s", flush=True)

    # Force the shorter cut to end first. The member must not end the room,
    # even with the owner watching privately, nor restart in a seek loop.
    await request(panel, "source_offset", **ids, entry=guest.entry, reset=True)
    await submit(host, "control.seek", scope="room", pos=35)
    await until(lambda: abs((guest.pos or 0) - 35) < .1)
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and not guest.m["pause"])
    await submit(host, "control.pause", scope="personal")
    await until(lambda: a.private and guest.m["eof-reached"])
    await asyncio.sleep(1.3)
    assert not room.paused and not room.ended and b.current == room.current
    await request(panel, "disconnect")
    assert not b.get_ui_state()["substitute"]
    print("ok  short cut EOF kept the room clock running while owner watched privately", flush=True)


async def main(root, owner_cls, server_cls, check):
    clips = make_versions(root)
    server = server_cls()
    await server.start(host="127.0.0.1", port=0)
    try:
        async with client(root, "owner", server.port, bridge=owner_cls) as (host, _), \
                client(root, "guest", server.port, control=True) as (guest, _), desktop(guest) as panel:
            await check(root, server.rooms["test"], host, guest, panel, *clips)
    finally:
        await server.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    versions = released(args.previous) if args.previous else (Bridge, Server)
    for check in (exercise, boundaries):
        with TemporaryDirectory(prefix="yqk-offset-") as tmp:
            asyncio.run(main(Path(tmp), *versions, check))
