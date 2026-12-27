"""End-to-end live/VOD tests with two headless players and a rolling loopback HLS feed.

No third-party streams or browser cookies. Optional --previous points at a
trusted v0.12.0 checkout to test a legacy participant and a legacy server.
"""
import argparse
import asyncio
import importlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from test_room_stall import Bridge, client, FLAGS, MPV, Server, until
from yqk import room_transport, runtime
from yqk.common import BridgeError, now

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_bridge import Entry
from test_integration import start_lag_proxy


def generate(root, segment, name="live", size="256x144"):
    """Use the bundled encoder. One independently decodable GOP per segment."""
    duration = max(24 * segment, 12 * segment + 80)
    subprocess.run([MPV, "--no-config", "--load-scripts=no", "--no-audio", f"--frames={10 * duration}",
                    "--ovc=libx264", f"--ovcopts=preset=ultrafast,crf=25,g={10 * segment},sc_threshold=0",
                    "--of=hls", f"--ofopts=hls_time={segment},hls_list_size=0", f"--o={name}.m3u8",
                    f"av://lavfi:testsrc2=size={size}:rate=10:duration={duration}"],
                   cwd=root, capture_output=True, check=True, timeout=60, creationflags=FLAGS)
    assert (root / f"{name}23.ts").is_file(), "mpv must support HLS output"


class RollingStream:
    def __init__(self, root, args):
        self.window = args.window
        self.segment = args.segment_seconds
        self.media_delay = args.media_delay_ms / 1000
        self.root = root
        self.start = now()
        self.hold_guest = False
        self.lost_segment = args.lost_segment
        self.held_segment = None
        self.blocked = asyncio.Event()
        self.release = asyncio.Event()

    def edge(self):
        return 12 * self.segment + now() - self.start

    async def serve(self, reader, writer):
        try:
            req = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 4)).decode("latin1")
            name = req.split(" ", 2)[1].lstrip("/").split("?", 1)[0]
            if self.media_delay:
                await asyncio.sleep(self.media_delay)
            if (self.hold_guest and name.endswith(".ts")
                    and "user-agent: guest" in req.lower().splitlines()):
                if self.held_segment is None:
                    self.held_segment = name
                if not self.lost_segment or name == self.held_segment:
                    self.blocked.set()
                    await self.release.wait()
            if name == "master.m3u8":
                body = (b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=300000,RESOLUTION=256x144\nlive.m3u8\n"
                        b"#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=480x270\nhigh.m3u8\n")
                mime = "application/vnd.apple.mpegurl"
            elif name in ("live.m3u8", "high.m3u8", "stream", "movie.m3u8", "private.m3u8", "replay.m3u8", "archive"):
                fixed = {"movie.m3u8": 45, "archive": 75}
                vod = name in fixed or name == "replay.m3u8"
                if name in fixed:
                    start, end = 0, fixed[name] // self.segment
                else:
                    end = 24 if vod else int(self.edge() / self.segment)
                    start = end - self.window
                assert end < 90, "scenario exceeded synthetic clip duration"
                text = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{self.segment}\n"
                        f"#EXT-X-MEDIA-SEQUENCE:{start}\n")
                prefix = "high" if name == "high.m3u8" else "live"
                text += "".join(f"#EXTINF:{self.segment}.000000,\n{prefix}{i}.ts\n" for i in range(start, end))
                body = (text + ("#EXT-X-ENDLIST\n" if vod else "")).encode()
                mime = "application/vnd.apple.mpegurl"
            elif re.fullmatch(r"(?:live|high)[0-9]{1,2}\.ts", name):
                body = (self.root / name).read_bytes()
                mime = "video/mp2t"
            else:
                return
            writer.write(("HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                          "Cache-Control: no-store\r\nConnection: close\r\n\r\n" %
                          (mime, len(body))).encode() + body)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()


def released(path):
    # Keep each version's relative imports and plugin factory inside its own
    # module tree. Never copy/edit the released code or use a user's data.
    folder = path.resolve() / "scripts" / "yiqikan" / "yqk"
    spec = importlib.util.spec_from_file_location("oldyqk", folder / "__init__.py")
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = pkg
    spec.loader.exec_module(pkg)
    plugin = importlib.import_module("oldyqk.plugin")
    plugin.BUILTIN = {k: (mod.replace("yqk.", "oldyqk."), cls, label)
                      for k, (mod, cls, label) in plugin.BUILTIN.items()}
    old = importlib.import_module("oldyqk.bridge")
    assert old.APP_VERSION == "0.12.0"
    return old.Bridge, importlib.import_module("oldyqk.server").Server


async def command(b, op, **kw):
    answer = await b.command("control." + op, kw, "entry:desktop")
    if asyncio.isfuture(answer):
        answer = await asyncio.wait_for(answer, 12)
        if isinstance(answer, Exception):
            raise answer
    return answer


async def rejected(code, b, op, **kw):
    try:
        await command(b, op, **kw)
    except BridgeError as exc:
        assert exc.code == code, (exc.code, code)
    else:
        raise AssertionError("accepted " + op)


async def interaction(host, guest, text="live-room"):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await until(lambda: a._has_hall() and b._has_hall() and a._can_point() and b._can_point())
    received = []
    relay = []
    original_a, original_b = a.ctx.emit_plugin_event, b.ctx.emit_plugin_event

    def capture(store, emit):
        def handle(kind, data):
            if kind == "room.act":
                store.append(data)
            emit(kind, data)
        return handle

    a.ctx.emit_plugin_event = capture(relay, original_a)
    b.ctx.emit_plugin_event = capture(received, original_b)
    try:
        await a.on_call("room.chat", {"text": text})
        await a.on_call("room.look", {"room_session": a._room_session, "look": {"kind": "cat", "hue": 75}})
        for act in (dict(a="pet", to=b.my_name), dict(a="popcorn", to=b.my_name),
                    dict(a="point", on=True, pts=[[.35, .25]])):
            result = await a.on_call("room.act", dict(act, room_session=a._room_session))
            assert result["sent"], (act, result)
        await until(lambda: {"pet", "popcorn", "point"} <= {p["a"] for p in received})
        await b.on_call("room.act", dict(a="popcorn", to=a.my_name, room_session=b._room_session))
        await until(lambda: any(p.get("relay") == 2 for p in relay))
        await until(lambda: b.members[a.my_name].get("look") and
                    any(e.get("text") == text for e in b._chat_log))
    finally:
        a.ctx.emit_plugin_event, b.ctx.emit_plugin_event = original_a, original_b


async def stamp(b):
    return (await b.mpv.get("time-pos")) + (await b.mpv.get("demuxer-start-time"))


async def stall(host, guest, stream, room):
    # Hold just one client's media. Its control socket and the other player's
    # connection stay healthy. Catching up must not send a shared transition.
    b = guest.plugins["sync"]

    def recovered():
        return (guest.entry != old and guest.frame_ready and b._on_current()
                and not guest.m["paused-for-cache"] and b._can_point())

    before, old, revision = host.entry, guest.entry, room.rev
    stream.hold_guest = True
    try:
        await asyncio.wait_for(stream.blocked.wait(), stream.segment + 5)
        await until(lambda: guest.m.get("paused-for-cache"), stream.segment * 3 + 5)
        start = now()
        await until(lambda: room.members[b.my_name].public()["buffering"], 2)
        assert not b._can_point()
        running, frozen = await asyncio.gather(stamp(host), stamp(guest))
        await asyncio.sleep(3.3)
        assert guest.entry == old and not room.paused
        x, z = await asyncio.gather(stamp(host), stamp(guest))
        assert x - running >= 2.8 and abs(z - frozen) <= .2, (running, frozen, x, z)
        gap = abs(x - z)
        if stream.lost_segment:
            # Never return a response to this segment. Chat and other media
            # requests still work. The new window must open without it.
            await b.on_call("room.chat", {"text": "still-here"})
            await until(lambda: any(e.get("text") == "still-here" for e in host.plugins["sync"]._chat_log))
            await until(recovered, 9)
            assert not stream.release.is_set()
            print("lost segment bypassed while blocked in %.3f s" % (now() - start), flush=True)
    finally:
        stream.hold_guest = False
        stream.release.set()
    if not stream.lost_segment:
        start = now()
        await until(recovered, 7)
    elapsed = now() - start
    entry = guest.entry
    await asyncio.sleep(1.1)
    after = abs(await stamp(host) - await stamp(guest))
    assert guest.entry == entry and host.entry == before and room.rev == revision
    assert not room.paused and after < stream.segment + .5, (gap, after)
    print("one guest stalled: %.3f -> %.3f s, recovered in %.3f s" % (gap, after, elapsed), flush=True)


async def private_broadcast(host, guest, room, movie):
    # Private watching during a shared movie must not toggle the room mode,
    # leak the URL or relative start, or enable catch-up on an unrelated feed.
    b = guest.plugins["sync"]
    m = room.members[b.my_name]
    source = movie.rsplit("/", 1)[0] + "/private.m3u8?key=local-marker"
    before = room.rev, room.current, host.entry
    personal = guest.store.load()
    await command(guest, "rate", scope="personal", rate=1.75)
    await until(lambda: guest.m.get("speed") == 1.75 and b.private)
    # A v0.12 bookmark can be many minutes beyond a short sliding window.
    loaded = await guest.command("open", {"input": source, "start_pos": 410,
                                          "add_to_queue": False}, "entry:desktop")
    result = await asyncio.wait_for(loaded, 10)
    assert result["status"] == "loaded", result
    await until(lambda: guest.frame_ready and guest.playback_state()["live"] and guest.m["speed"] == 1)
    await until(lambda: m.report and m.report.get("view") == "away")
    assert not b.get_ui_state()["playback"]["live"] and not b._same_video()
    assert not room.live and not m.report["file"] and m.report["pos"] is None and not room.legacy_offset
    assert "local-marker" not in json.dumps(room.snapshot(now()))
    old = guest.entry
    await rejected("BAD_REQUEST", guest, "live_edge", entry=old, url=movie)
    await command(guest, "live_edge", entry=old)
    await until(lambda: guest.entry != old and guest.frame_ready and guest.m["path"] == source)
    await command(guest, "pause")
    await until(lambda: guest.m["pause"] and guest.live_window.paused_at)
    old = guest.entry
    await asyncio.sleep(3.25)
    await command(guest, "toggle_pause")
    await until(lambda: guest.entry != old and guest.frame_ready and not guest.m["pause"])
    assert (room.rev, room.current, host.entry) == before and not room.paused and not room.live
    assert guest.history.session is None and guest.store.load() == personal
    assert guest.m["speed"] == 1 and guest.m["path"] == source and b.private
    await b.on_call("back", {})
    await until(lambda: b._on_current() and guest.frame_ready and not b.after_load and guest.m["path"] == movie)
    assert not guest.playback_state()["live"]
    await rejected("NOT_LIVE", guest, "live_edge", entry=guest.entry)
    await asyncio.sleep(1)
    x, z = await asyncio.gather(stamp(host), stamp(guest))
    assert abs(x - z) < .65, (x, z)
    # A VOD under slow HTTP may be trimming a small lag on this heartbeat.
    # Verify that the correction expires and the original room rate returns.
    if guest.m["speed"] != 1:
        assert guest.m["speed"] == b._trim_rate and .88 <= guest.m["speed"] <= 1.25
        await until(lambda: guest.m["speed"] == 1 and b._trim_rate is None, 6)
        x, z = await asyncio.gather(stamp(host), stamp(guest))
        assert abs(x - z) < .65, (x, z)
    print("private broadcast, speed, pause, source isolation and room return: OK", flush=True)


async def desktop_edge(guest):
    # Exercise the exact local request and target binding over a named pipe.
    desktop = Entry(runtime.instances(guest.store.dir)[0], "entry:desktop")
    try:
        hello = await desktop.connect()
        snap = hello["data"]["snapshot"]
        pb = snap["playback"]
        sync = next(p["ui"] for p in snap["plugins"] if p["plugin_id"] == "sync")
        assert pb["live"] and sync["playback"]["live"] and pb["dur"] is None
        assert (await desktop.ask("subscribe", topics=["playback"]))["ok"]
        target = dict(entry=pb["entry"], room_session=sync["room_session"], room_item_id=str(sync["current"]["id"]))
        result = await desktop.ask("control.live_edge", **target)
        assert result["ok"] and result["data"]["handled_by"] == "sync", result
        await until(lambda: any(e.get("live") and e.get("entry") != pb["entry"] and e.get("ready")
                               for e in desktop.seen("playback.updated")))
        stale = await desktop.ask("control.live_edge", **target)
        assert not stale["ok"] and stale["error"]["code"] == "STALE_MEDIA"
    finally:
        desktop.close()


async def private_bookmark(guest, movie):
    # Keep the original history test's untrusted-domain check and also run
    # the full write / read / resume path against an actual mpv playlist ID.
    archive = movie.rsplit("/", 1)[0] + "/archive"
    old = guest.entry
    loaded = await guest.command("open", {"input": archive, "start_pos": 24,
                                          "add_to_queue": False}, "entry:desktop")
    assert (await asyncio.wait_for(loaded, 10))["status"] == "loaded"
    await until(lambda: guest.entry != old and guest.frame_ready and 23.8 <= (guest.pos or 0) <= 25.5, 8)
    assert not guest.playback_state()["live"] and guest.plugins["sync"].private
    await command(guest, "pause")
    await until(lambda: guest.m["pause"] and any(x.get("uri") == archive for x in guest.history.load()))
    saved = next(x for x in guest.history.load() if x.get("uri") == archive)
    assert not saved.get("done") and 23.8 <= saved["pos"] < 27, saved["pos"]
    old = guest.entry
    resume = await guest.command("history.resume", {"id": saved["id"]}, "entry:desktop")
    assert (await asyncio.wait_for(resume, 10))["status"] == "loaded"
    expected = saved["pos"] - 2
    await until(lambda: guest.entry != old and guest.frame_ready and guest.m["path"] == archive
                and expected - .3 <= (guest.pos or 0) <= expected + 1.5, 8)
    assert not guest.playback_state()["live"]
    print("private HLS movie bookmark after live: %.1f s, resumed %.1f s" %
          (saved["pos"], guest.pos), flush=True)


async def legacy_host(root, server, stream, url, old_cls, invitation):
    """New server, old owner. The server has not heard a live report."""
    async with client(root, "host", server.port, hall=True, invitation=invitation, bridge=old_cls) as (host, _):
        owner = host.plugins["sync"]
        await owner.on_call("add", dict(input=url, play=True))
        await until(lambda: host.frame_ready, 10)
        room = server.rooms["test"]
        await command(host, "play", scope="room")
        await until(lambda: not room.paused and not host.m["pause"])
        await until(lambda: room.pos_now(now()) > 12.5, 16)
        assert not room.live
        start = now()
        async with client(root, "guest", server.port, hall=True, invitation=invitation) as (guest, gs):
            b = guest.plugins["sync"]
            if b.waiting or b.private:
                await b.on_call("back", {})
            await until(lambda: guest.frame_ready and b._on_current() and not b.after_load, 6)
            elapsed = now() - start
            assert guest.playback_state()["live"] and b.get_ui_state()["playback"]["live"]
            assert not room.live and not gs
            await interaction(host, guest)
            before = host.entry, room.rev
            await desktop_edge(guest)
            await until(lambda: b._on_current() and not b.after_load and not guest.m["pause"])
            assert before == (host.entry, room.rev) and not gs
            behind = stream.edge() - await stamp(guest)
            assert -.5 < behind < stream.segment * 5 + 2
            print("old owner, extensionless channel, hall and local edge: OK, "
                  "joined %.3f s, guest %.2f s behind source" % (elapsed, behind), flush=True)


async def exercise(root, server, stream, url, peer_cls, mode, invitation):
    if mode == "old-host":
        return await legacy_host(root, server, stream, url, peer_cls, invitation)
    async with client(root, "host", server.port, hall=True, invitation=invitation) as (host, hs):
        a = host.plugins["sync"]
        await a.on_call("add", dict(input=url, play=True))
        await until(lambda: host.frame_ready and host.playback_state().get("live"), 10)
        room = server.rooms["test"]
        await command(host, "play", scope="room")
        await until(lambda: not room.paused and not host.m["pause"])
        await asyncio.sleep(5.3)
        assert host.playback_state()["dur"] is None and host.history.session is None
        assert not hs and a.get_ui_state()["playback"]["live"]
        if mode != "old-server":
            assert room.live and room.pos_now(now()) == 0
        async with client(root, "guest", server.port, hall=True, invitation=invitation, bridge=peer_cls) as (guest, gs):
            b = guest.plugins["sync"]
            assert all(s.net.writer.get_extra_info("ssl_object") for s in (a, b))
            if b.waiting or b.private:
                await b.on_call("back", {})
            await until(lambda: guest.frame_ready and b._on_current() and not b.after_load, 10)
            await until(lambda: not guest.m["pause"])
            await asyncio.sleep(1)
            assert not gs, gs
            if mode != "old-client":
                assert guest.playback_state()["live"] and b.get_ui_state()["playback"]["live"]
                assert not gs and not b.lags
                await rejected("LIVE_STREAM", guest, "seek", pos=20, scope="room")
                await rejected("LIVE_STREAM", guest, "rate", rate=1.75)
                await rejected("LIVE_STREAM", guest, "boost", rate=2)
            await interaction(host, guest)
            deltas = []
            behind = []
            for _ in range(5):
                await asyncio.sleep(.5)
                x, z = await asyncio.gather(stamp(host), stamp(guest))
                deltas.append(round(abs(x - z), 3))
                behind.append(round(stream.edge() - min(x, z), 3))
            assert not hs and not gs, (hs, gs)
            # The local fixture has one random-access point per segment.
            assert max(deltas) <= stream.segment + .5 and max(behind) <= 4 * stream.segment + 1, (deltas, behind)
            assert all(abs((p.m["speed"] or 1) - 1) < .001 for p in (host, guest))
            print(json.dumps(dict(mode=mode, window=stream.window, segment_s=stream.segment,
                                  late_join_gap_s=deltas, live_delay_s=behind,
                                  host_seeks=len(hs), guest_seeks=len(gs), hall=True)), flush=True)
            if mode == "old-client":
                await asyncio.sleep(2)
                assert b._can_point() and not gs
                await command(host, "pause", scope="room")
                await until(lambda: guest.m["pause"])
                await command(host, "play", scope="room")
                await until(lambda: not guest.m["pause"])
            else:
                # One guest can go to the edge without reopening the host.
                before, old, rev = host.entry, guest.entry, room.rev
                await desktop_edge(guest)
                await until(lambda: guest.entry != old and guest.frame_ready and b._on_current())
                assert host.entry == before and room.rev == rev and not room.paused
                await rejected("STALE_MEDIA", guest, "live_edge", entry=old)
                await rejected("STALE_ROOM", guest, "live_edge", entry=guest.entry, room_session="gone")
                if mode == "current":
                    await command(host, "pause", scope="room")
                    await until(lambda: guest.m["pause"] and host.m["pause"])
                    before = host.entry, guest.entry
                    await rejected("LIVE_PAUSED", guest, "live_edge", entry=guest.entry,
                                   room_session=b._room_session, room_item_id=str(b.current))
                    await asyncio.sleep(3.3)
                    await command(host, "play", scope="room")
                    await until(lambda: host.entry != before[0] and guest.entry != before[1] and
                                host.frame_ready and guest.frame_ready and a._on_current() and b._on_current(), 10)
                    await until(lambda: not host.m["pause"] and not guest.m["pause"])
                    await asyncio.sleep(.5)
                    assert abs(await stamp(host) - await stamp(guest)) <= stream.segment + .5
                    # Disconnect just the control socket. The local broadcast
                    # is still playing and the new snapshot must not seek it.
                    old_session, old_entry = b._room_session, guest.entry
                    room.members[b.my_name].conn.close()
                    await until(lambda: b._room_session and b._room_session != old_session and b._on_current(), 10)
                    assert guest.entry == old_entry and b._room_live()
                    await until(lambda: b._can_point())
                    assert not gs and not hs
                    print("pause/edge/reconnect: OK", flush=True)
                    await stall(host, guest, stream, room)
                    await interaction(host, guest, "playing-again")
                    assert not gs and not hs
            # No sticky mode. A finite HLS VOD can seek and uses the room clock.
            old = room.current
            movie = url.rsplit("/", 1)[0] + "/movie.m3u8"
            await a.on_call("add", dict(input=movie, play=True))
            await until(lambda: room.current != old and host.m.get("path") == movie and guest.m.get("path") == movie
                        and a._on_current() and b._on_current() and host.frame_ready and guest.frame_ready, 10)
            assert not host.playback_state()["live"] and not a.get_ui_state()["playback"]["live"]
            assert not guest.playback_state().get("live") and host.playback_state()["dur"] > 30
            await command(host, "seek", scope="room", pos=12)
            await until(lambda: all(abs((p.pos or 0) - 12) < 1 for p in (host, guest)))
            await command(host, "play", scope="room")
            await asyncio.sleep(1.5)
            x, z = await asyncio.gather(stamp(host), stamp(guest))
            assert abs(x - z) < .65 and x > 12.5, (x, z)
            print("live -> finite HLS, seek/play: OK, %.3f s" % abs(x - z), flush=True)
            if mode == "current":
                await private_broadcast(host, guest, room, movie)
                replay = movie.replace("movie.m3u8", "replay.m3u8")
                await a.on_call("add", dict(input=replay, play=True))
                await until(lambda: all(p.m.get("path") == replay and p.frame_ready for p in (host, guest)))
                assert not room.live
                for p in (host, guest):
                    state = p.playback_state()
                    assert not state["live"] and abs(state["dur"] - stream.window * stream.segment) < .5
                print("finite replay with same number of segments and shifted origin: OK", flush=True)
                await private_bookmark(guest, movie)
                assert host.m["path"] == replay


async def variants(root, server, stream, url, invitation):
    """Switch a real HLS rendition, then absorb a brief guest-only outage."""
    async with (client(root, "host", server.port, hall=True, invitation=invitation) as (host, hs),
                client(root, "guest", server.port, hall=True, invitation=invitation) as (guest, gs)):
        await host.plugins["sync"].on_call("add", dict(input=url, play=True))
        await until(lambda: all(p.frame_ready and p.live_window.live for p in (host, guest)), 12)
        await command(host, "play", scope="room")
        await until(lambda: not host.m["pause"] and not guest.m["pause"])
        await asyncio.sleep(2)
        room = server.rooms["test"]
        before = host.entry, guest.entry, room.rev
        data = await command(guest, "qualities")
        print("master tracks", data, flush=True)
        tracks = data["tracks"]
        assert len(tracks) == 2
        first = next(t for t in tracks if t["selected"])
        other = next(t for t in tracks if not t["selected"])
        for track in (other, first):
            start = now()
            await command(guest, "quality", id=track["id"], entry=guest.entry)
            await until(lambda: guest.m["vid"] == track["id"] and guest._quality.active is None
                        and guest.m["height"] == track["height"], 12)
            print("decoded", guest.m["height"], "in", round(now() - start, 3), "s", flush=True)
        assert before == (host.entry, guest.entry, room.rev) and room.live and not hs and not gs
        await interaction(host, guest)
        stream.hold_guest = True
        try:
            await asyncio.wait_for(stream.blocked.wait(), 6)
            await until(lambda: guest.m.get("paused-for-cache"), 10)
            await asyncio.sleep(1.45)
            initial = await stamp(host) - await stamp(guest)
        finally:
            stream.hold_guest = False
            stream.release.set()
        await until(lambda: not guest.m.get("paused-for-cache"), 6)
        print("guest lag", round(initial, 3), flush=True)
        await until(lambda: 1.0 < guest.m["speed"] <= 1.08, 7)
        peak = guest.m["speed"]
        # The host can independently buffer and correct its own latency. Do
        # not sample the pair while either decoder is still recovering.
        await until(lambda: all(p.m["speed"] == 1.0 and p.live_window.trim_rate == 1.0
                                and not p.m.get("paused-for-cache") for p in (host, guest)), 46)
        final = await stamp(host) - await stamp(guest)
        print("guest-only trim", peak, "to", guest.m["speed"], "final gap", round(final, 3), flush=True)
        print("unchanged transport", before, (host.entry, guest.entry, room.rev),
              "seeks", len(hs), len(gs), "host speed", host.m["speed"],
              "paused", room.paused, "live", room.live, flush=True)
        assert abs(final) < stream.segment + .5 and final < initial - .6
        assert (room.rate == 1 and host.m["speed"] == 1 and before == (host.entry, guest.entry, room.rev)
                and not hs and not gs and not room.paused and room.live)


async def run(root, peer_cls, server_cls, mode, args):
    stream = RollingStream(root, args)
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    url = "http://127.0.0.1:%d/" % http.sockets[0].getsockname()[1]
    url += "master.m3u8" if mode == "variants" else "live.m3u8" if mode == "old-client" else "stream"
    folder = root / mode
    folder.mkdir()
    server = server_cls()
    async with http:
        code = room_transport.new_key()
        await server.start(host="127.0.0.1", port=0, tls=room_transport.context(code, server=True))
        proxy = None
        try:
            port = server.port
            if args.delay_ms:
                proxy, port = await start_lag_proxy(port, args.delay_ms / 1000, args.delay_ms / 4000)
            invite = room_transport.invite("server", "127.0.0.1:%d" % port, code, "test")
            if mode == "variants":
                await variants(folder, server, stream, url, invite)
            else:
                await exercise(folder, server, stream, url, peer_cls, mode, invite)
        finally:
            if proxy:
                proxy.close()
                await proxy.wait_closed()
            await server.stop()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--mode", choices=("current", "old-client", "old-host", "old-server", "variants"))
    parser.add_argument("--window", type=int, default=8, choices=range(3, 13))
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--segment-seconds", type=int, choices=range(1, 7), default=1)
    parser.add_argument("--media-delay-ms", type=int, default=0)
    parser.add_argument("--lost-segment", action="store_true",
                        help="one HLS segment never responds, keep the room connection and newer segments available")
    args = parser.parse_args()
    if args.lost_segment and args.mode not in (None, "current"):
        parser.error("--lost-segment needs --mode current")
    if args.mode not in (None, "current", "variants") and not args.previous:
        parser.error("use --previous with a trusted v0.12.0 checkout")
    with tempfile.TemporaryDirectory(prefix="yqk-live-") as d:
        root = Path(d)
        generate(root, args.segment_seconds)
        if args.mode == "variants":
            generate(root, args.segment_seconds, "high", "480x270")
            return await run(root, Bridge, Server, "variants", args)
        if args.mode in (None, "current"):
            await run(root, Bridge, Server, "current", args)
        if args.previous:
            old_bridge, old_server = released(args.previous)
            if args.mode in (None, "old-client"):
                await run(root, old_bridge, Server, "old-client", args)
            if args.mode in (None, "old-host"):
                await run(root, old_bridge, Server, "old-host", args)
            if args.mode in (None, "old-server"):
                await run(root, Bridge, old_server, "old-server", args)


if __name__ == "__main__":
    asyncio.run(main())
