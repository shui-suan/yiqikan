"""Exercise two real players via the desktop pipe with no audio or visible windows."""
import asyncio
import os
from pathlib import Path
import tempfile

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, submit, until


async def exercise(host, peer, room, url, embedded):
    sync = host.plugins["sync"]
    await sync.on_call("add", {"input": url, "play": True})
    await until(lambda: host.frame_ready and peer.frame_ready and sync._on_current())
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and (peer.pos or 0) > .3 and (host.pos or 0) > .3)
    await submit(host, "control.pause", scope="room")
    await until(lambda: room.paused and host.m["pause"] and peer.m["pause"] and not sync.pending_ctl)
    rev, frozen = room.rev, peer.pos
    async with desktop(host) as panel:
        frame = await panel.ask("control.screenshot")
        assert frame["ok"] and set(frame["data"]) == {"filename"}, frame.get("error")
        filename = frame["data"]["filename"]
        assert filename == Path(filename).name and filename.endswith(".png")
        png = (Path(host.store.dir) / "screenshots" / filename).read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[-8:-4] == b"IEND"
        assert str(Path(host.store.dir)) not in str(frame) and not (Path(peer.store.dir) / "screenshots").exists()
        assert room.rev == rev and abs(peer.pos - frozen) < .15
        print("PASS local video-only PNG, room unchanged", len(png))

        async def ask(method, **kw):
            if method != "hwdec":
                kw["entry"] = host.entry
            reply = await panel.ask("control." + method, **kw)
            assert reply["ok"], (method, reply.get("error"))
            return reply["data"]

        for cmd, args in (("ab_loop", dict(a=1, b=2)), ("frame_step", dict(step=1))):
            response = await panel.ask("control." + cmd, entry=host.entry, **args)
            assert response["error"]["code"] == "PERSONAL_ONLY"
        assert (await ask("audio_delay", step=.05))["delay"] == .05
        assert (await ask("audio_delay", step=-.1))["delay"] == -.05
        assert await peer.mpv.get("audio-delay") == 0
        assert (await ask("audio_delay", reset=True))["delay"] == 0
        for aspect in ("4:3", "16:9", "21:9", "original"):
            assert (await ask("video_view", aspect=aspect))["aspect"] == aspect
        for turn in (90, 180, 270, 0):
            assert (await ask("video_view", rotation=turn))["rotation"] == turn
        before = (await ask("video_view"))["tuning"]
        for name, number in (("contrast", 16), ("saturation", -11), ("gamma", 12),
                             ("panscan", .65), ("zoom", 1.35)):
            tuned = (await ask("video_view", **{name: number}))["tuning"]
            assert abs(tuned[name] - number) < .0001, (name, tuned)
            assert await peer.mpv.get("video-zoom" if name == "zoom" else name) == 0
        assert (await ask("video_view", reset=True))["tuning"] == before
        print("PASS personal color levels, panscan, 135% zoom, restore with peer untouched")
        binding = dict(room_session=sync._room_session, room_item_id=str(sync.current))
        info = await ask("chapters")
        print("chapter-list", info)
        if embedded:
            assert info["intro_end"] == 3.5 and len(info["chapters"]) == 4
            result = await ask("skip_intro", **binding)
            assert result["chapter"] and result["target"] == 3.5
            await until(lambda: sync.private and abs(host.pos - 3.5) < .1)
            for direction, expected in (("next", 7.2), ("previous", 3.5)):
                reply = await ask("chapter", direction=direction)
                assert reply["start"] == expected
                await until(lambda: abs(host.pos - expected) < .1)
        else:
            assert not info["chapters"]
            assert not (await ask("skip_intro", seconds=3, smart=True, **binding))["chapter"]
        await until(lambda: sync.private and host.m["pause"] and not host.seek_stalled)
        await asyncio.sleep(.25)
        start = await host.mpv.get("time-pos")
        await ask("frame_step", step=1)
        await asyncio.sleep(.35)
        forward = await host.mpv.get("time-pos")
        await ask("frame_step", step=-1)
        await asyncio.sleep(.45)
        back = await host.mpv.get("time-pos")
        print("frames", start, forward, back)
        assert start < forward < start + .1 and abs(back-start) < .002
        result = await ask("ab_loop", a=2., b=2.6)
        assert result["a"] == 2. and result["b"] == 2.6
        await submit(host, "control.play", scope="personal")
        positions = []
        for _ in range(35):
            await asyncio.sleep(.05)
            positions.append(await host.mpv.get("time-pos"))
        wraps = sum(a-b > .35 for a, b in zip(positions, positions[1:]))
        print("wraps", wraps, "range", min(positions), max(positions))
        assert wraps >= 2 and max(positions) < 2.75
        assert room.rev == rev and abs(peer.pos - frozen) < .15
        await sync.on_call("back", {})
        await until(lambda: sync._on_current() and host.m["pause"] and abs(host.pos - frozen) < .2)
        assert await host.mpv.get("ab-loop-a") == await host.mpv.get("ab-loop-b") == "no"
        assert (await ask("hwdec"))["mode"] == "auto-safe"
        for mode in ("no", "d3d11va", "auto-safe"):
            reply = await ask("hwdec", mode=mode)
            print("decoder", reply, await host.mpv.get("hwdec"))
            assert reply["mode"] == mode
        assert room.rev == rev
        print("PASS local controls, chapter skip, frame step, A/B wraps, back to shared clock")


async def main(root):
    # Optional four-chapter integration fixture. The default suite uses mpv only.
    embedded = os.environ.get("YQK_TEST_OP_MKV")
    stream = Stream(Path(embedded).read_bytes() if embedded else make_clip(root))
    stream.resume.set()
    server = Server()
    async with await asyncio.start_server(stream.serve, "127.0.0.1", 0) as http:
        url = "http://127.0.0.1:%d/film.mkv" % http.sockets[0].getsockname()[1]
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port, control=True) as (host, _), \
                    client(root, "peer", server.port) as (peer, _):
                await exercise(host, peer, server.rooms["test"], url, embedded)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-playback-tools-") as temp:
        asyncio.run(main(Path(temp)))
