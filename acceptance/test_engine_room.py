"""Real mpv host + external player guest, using a synthetic clip and loopback room.

Set YQK_MPV and one or more of YQK_TEST_VLC, YQK_TEST_MPC_HC, YQK_TEST_MPC_BE
to trusted executable paths. Run python -B acceptance/test_engine_room.py.
Use --previous <v0.12.0 source tree> for an older host and server.
Use --multitrack <sample.mkv> for a 40+ second local fixture with two
audio tracks. It will be copied under a mixed CJK/full-width-space filename.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import statistics
from tempfile import TemporaryDirectory

from test_room_stall import Bridge, Config, Server, client, make_clip, submit, until
from yqk.player_adapter import ExternalAdapter
from yqk.remote_players import create_remote


ENGINES = ("vlc", "mpc-hc", "mpc-be")


@asynccontextmanager
async def external(root, port, kind, exe):
    data = root / "guest"
    data.mkdir()
    cfg = Config(dict(name="guest", room="test", server="127.0.0.1:%d" % port,
                      auto_connect="yes", plugins="sync", ready_at_start="yes",
                      media_dirs=str(root / "media")))
    pipe = "yiqikan-desktop-test-" + kind
    adapter = ExternalAdapter(pipe, kind, lambda: create_remote(kind, exe))
    guest = Bridge(pipe, cfg, data_dir=str(data), script_dir=str(data), adapter=adapter)
    task = asyncio.create_task(guest.run())
    try:
        await until(lambda: task.done() or ("sync" in guest.plugins
                    and guest.plugins["sync"]._in_room() and guest.plugins["sync"]._room_session), 18)
        if task.done():
            task.result()
            raise AssertionError("guest stopped before connecting")
        assert guest.plugins["sync"]._desktop
        proc = adapter._remote.process
        yield guest
    finally:
        adapter.close()
        try:
            await asyncio.wait_for(task, 5)
        finally:
            await adapter.shutdown()
    assert proc.poll() is not None


async def pair(host, guest):
    # Sample both native players. The adapter can already expose a requested
    # destination while a decoder still has an old frame on screen.
    async with guest.mpv._lock:
        a, b = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv._remote.status())
    assert b["loaded"] and not b.get("changed"), b
    return a, b


async def landed(host, guest, expected, local=None):
    local = expected if local is None else local
    for _ in range(60):
        a, b = await pair(host, guest)
        if b["paused"] and abs(a - expected) < .15 and abs(b["position"] - local) < .2:
            return
        await asyncio.sleep(.08)
    raise AssertionError((expected, local, a, b))


async def local_audio(host, guest, room):
    rev, entry = room.rev, guest.entry
    if guest.engine == "vlc":
        saved = await host.mpv.get("audio-delay")
        for args, expected in ((dict(step=.05), .05), (dict(step=-.1), -.05), (dict(reset=True), 0.)):
            await submit(guest, "control.audio_delay", entry=entry, **args)
            assert abs(await guest.mpv.get("audio-delay") - expected) < .001
        assert await host.mpv.get("audio-delay") == saved
        print("VLC delay confirmed +50ms, -50ms, reset", flush=True)
    else:
        original = await host.mpv.get("aid")
        before = await submit(guest, "control.audio_tracks")
        assert len(before["tracks"]) == 2, before
        for track in (2, 1, 2):
            await submit(guest, "control.audio_track", entry=entry, id=track)
            confirmed = await submit(guest, "control.audio_tracks")
            assert [t["id"] for t in confirmed["tracks"] if t["selected"]] == [track]
            assert "path" not in str(confirmed)
            assert await host.mpv.get("aid") == original
        print(guest.engine, "audio 2, 1, 2 confirmed", flush=True)
    assert room.rev == rev and room.paused


async def exercise(host, guest, room, clip, *, multitrack=False):
    owner, peer = host.plugins["sync"], guest.plugins["sync"]
    await owner.on_call("add", {"input": str(clip), "play": True})
    await until(lambda: host.frame_ready and guest.frame_ready and owner._on_current()
                and peer._on_current() and not peer.after_load, 15)
    assert await guest.mpv.get("path") == str(clip)
    if not room.paused:
        await submit(host, "control.pause", scope="room")
    await until(lambda: room.paused and host.m["pause"] and guest.m["pause"])
    await submit(host, "control.seek", scope="room", pos=8)
    await landed(host, guest, 8)
    if multitrack:
        await local_audio(host, guest, room)
        await landed(host, guest, 8)
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and not guest.m["pause"] and (host.pos or 0) > 8.65)
    samples = []
    for _ in range(12):
        a, b = await pair(host, guest)
        assert not b["paused"]
        samples.append((a, b["position"]))
        await asyncio.sleep(.14)
    errors = [abs(b - a) for a, b in samples]
    stats = dict(engine=guest.engine, samples=len(errors), max_skew_s=round(max(errors), 3),
                 median_skew_s=round(statistics.median(errors), 3))
    print(json.dumps(stats), flush=True)
    assert all(end - start > 1 for start, end in zip(samples[0], samples[-1])), samples
    assert max(errors) < .65, samples
    await submit(host, "control.pause", scope="room")
    await until(lambda: room.paused and host.m["pause"] and guest.m["pause"])
    await submit(host, "control.seek", scope="room", pos=16)
    await landed(host, guest, 16)
    rev = room.rev
    identity = dict(room_session=peer._room_session, room_item_id=str(peer.current), entry=guest.entry)
    for change, target in ((dict(offset=2.25), 18.25), (dict(reset=True), 16)):
        await submit(guest, "plugin.call", plugin_id="sync", action="room.source_offset",
                     args=dict(identity, **change))
        await landed(host, guest, 16, target)
        assert room.rev == rev
    marker = "private-note"
    mark = await submit(guest, "bookmark.add", entry=guest.entry, pos=5.5, note=marker)
    await submit(guest, "bookmark.jump", entry=guest.entry, id=mark["item"]["id"])
    await until(lambda: peer.private)
    await landed(host, guest, 16, 5.5)
    if isinstance(host, Bridge):  # The v0.12.0 host predates bookmarks.
        assert not (await submit(host, "bookmark.list", entry=host.entry))["items"]
    await submit(guest, "control.play", scope="personal")
    await until(lambda: not guest.m["pause"])
    timer = await submit(guest, "sleep.get")
    await submit(guest, "sleep.set", rev=timer["rev"], mode="countdown", seconds=1, fade_seconds=0)
    await until(lambda: not guest.sleep_timer.active and guest.m["pause"])
    a, b = await pair(host, guest)
    assert b["paused"] and b["position"] > 5.9 and abs(a - 16) < .15, (a, b)
    assert room.paused and room.rev == rev and marker not in json.dumps(room.members["guest"].public())
    print("ok", guest.engine, "room pause, seek, resume, local offset, private bookmark and sleep", flush=True)


async def sibling(guest, clip, room):
    """The companion switches native files, with no side effects on the room."""
    revision = room.rev
    first = clip.with_name("星　夜 第 02 話.mkv")
    second = clip.with_name("星　夜 第 10 話.mkv")
    for path in (first, second):
        shutil.copyfile(clip, path)
    assert guest.snapshot()["player"]["capabilities"]["next_episode"]
    await submit(guest, "open", input=str(first))
    await until(lambda: guest.frame_ready and guest.m["path"] == str(first))
    offer = await submit(guest, "control.next_episode", entry=guest.entry)
    assert offer["episode"] == 10 and str(first.parent) not in str(offer)
    before = guest.entry
    answer = await submit(guest, "control.next_episode", entry=before, token=offer["token"])
    assert answer["driver"] == guest.engine and answer["status"] == "loaded"
    await until(lambda: guest.frame_ready and guest.entry != before and guest.m["path"] == str(second))
    async with guest.mpv._lock:
        status = await guest.mpv._remote.status()
    assert status["loaded"] and not status.get("changed")
    assert room.rev == revision
    assert not (await submit(guest, "control.next_episode", entry=guest.entry))["available"]
    print("ok", guest.engine, "EP2 -> EP10, native playback, no more siblings, room unchanged", flush=True)


async def run(kind, exe, owner_cls, server_cls, multitrack=None):
    with TemporaryDirectory(prefix="yqk-engine-room-") as folder:
        root = Path(folder).resolve()
        media = root / "media"
        media.mkdir()
        if multitrack:
            clip = media / "第 02 話　ネコたち [中文] ✨ #A%20 & 予告 (HD).mkv"
            shutil.copyfile(multitrack, clip)
        else:
            make_clip(media)
            clip = media / "test.mkv"
        server = server_cls()
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "owner", server.port, bridge=owner_cls) as (host, _), \
                    external(root, server.port, kind, exe) as guest:
                await exercise(host, guest, server.rooms["test"], clip, multitrack=bool(multitrack))
                await sibling(guest, clip, server.rooms["test"])
        finally:
            await server.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=ENGINES)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--multitrack", type=Path)
    args = parser.parse_args()
    versions = (Bridge, Server)
    if args.previous:
        from test_room_live import released
        versions = released(args.previous)
    configured = {kind: os.environ.get("YQK_TEST_" + kind.upper().replace("-", "_")) for kind in ENGINES}
    kinds = [args.engine] if args.engine else [kind for kind, path in configured.items() if path]
    if not kinds or not all(configured[kind] for kind in kinds):
        parser.error("Set the corresponding YQK_TEST_* executable path")
    for engine in kinds:
        asyncio.run(run(engine, configured[engine], *versions, multitrack=args.multitrack))
