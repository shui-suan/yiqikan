"""Real, headless mpv sleep-timer acceptance. Local generated media only."""
import asyncio
from array import array
import io
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import wave

from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from test_market_playback import desktop
from yqk.sleep_timer import GAIN, SESSION


class Tone:
    """Paced, constant-level test signal. PCM output is never sent to a device."""
    def __init__(self):
        buffer = io.BytesIO()
        chunk = array("h", (round(3500 * math.sin(2 * math.pi * 300 * i / 48000)) for i in range(4800)))
        if sys.byteorder != "little":
            chunk.byteswap()
        with wave.open(buffer, "wb") as out:
            out.setparams((1, 2, 48000, 0, "NONE", ""))
            out.writeframes(chunk.tobytes() * 150)
        self.data = buffer.getvalue()

    async def serve(self, reader, writer):
        try:
            header = (await reader.readuntil(b"\r\n\r\n")).decode("latin1").lower()
            match = re.search(r"range: bytes=(\d+)-(\d*)", header)
            start = int(match[1]) if match else 0
            end = min(len(self.data), int(match[2]) + 1 if match and match[2] else len(self.data))
            status = ("206 Partial Content\r\nContent-Range: bytes %d-%d/%d"
                      % (start, end - 1, len(self.data))) if match else "200 OK"
            writer.write(("HTTP/1.1 %s\r\nContent-Type: audio/wav\r\nAccept-Ranges: bytes\r\n"
                          "Content-Length: %d\r\nConnection: close\r\n\r\n" % (status, end-start)).encode())
            for i in range(start, end, 9600):
                writer.write(self.data[i:min(end, i+9600)])
                await writer.drain()
                await asyncio.sleep(.10)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


async def ipc(b):
    async with desktop(b) as panel, desktop(b) as player:
        initial = (await panel.ask("sleep.get"))["data"]
        saved = await player.ask("sleep.set", mode="countdown", seconds=10, fade_seconds=8, rev=initial["rev"])
        assert saved["ok"] and saved["data"]["active"]
        stale = await panel.ask("sleep.cancel", rev=initial["rev"])
        assert stale["error"]["code"] == "STALE_TIMER"
        await until(lambda: bool(panel.seen("sleep.updated")))
        assert panel.seen("sleep.updated")[-1] == saved["data"]
        assert (await panel.ask("sleep.cancel", rev=saved["data"]["rev"]))["ok"]
        await until(lambda: len(player.seen("sleep.updated")) >= 2)
        assert not player.seen("sleep.updated")[-1]["active"]
        assert not b.sleep_timer.active
    print("ok  two real IPC sessions, change event, revision conflict and cancel", flush=True)


async def render(root, server):
    output = root / "fade.wav"
    options = ["--aid=auto", "--ao=pcm", "--ao-pcm-file=" + str(output), "--no-video", "--no-cache",
               "--audio-format=s16", "--audio-channels=mono", "--audio-samplerate=48000", "--volume=100",
               "--demuxer-readahead-secs=0.5", "--demuxer-lavf-probesize=32000", "--demuxer-lavf-analyzeduration=0.25"]
    http = await asyncio.start_server(Tone().serve, "127.0.0.1", 0)
    url = "http://127.0.0.1:%d/tone.wav" % http.sockets[0].getsockname()[1]
    async with http, client(root, "sound", server.port, extra=options, control=True) as (b, _):
        await ipc(b)
        await submit(b, "open", input=url)
        await until(lambda: b.frame_ready)
        await asyncio.sleep(.55)
        start = now()
        await submit(b, "sleep.set", mode="countdown", seconds=4, fade_seconds=3)
        await until(lambda: not b.sleep_timer.active and b.m["pause"] is True)
        elapsed = now() - start
        assert 3.85 <= elapsed < 4.8, elapsed
        assert await b.mpv.get("volume") == 100
        assert await b.mpv.get(GAIN) == 0 and await b.mpv.get(SESSION) is None
        await asyncio.sleep(.4)
        await submit(b, "control.play", scope="personal")
        await asyncio.sleep(1)
        await b.mpv.command("stop")
    with wave.open(str(output), "rb") as pcm:
        assert (pcm.getsampwidth(), pcm.getnchannels(), pcm.getframerate()) == (2, 1, 48000)
        samples = array("h", pcm.readframes(pcm.getnframes()))
        if sys.byteorder != "little":
            samples.byteswap()
    peaks = [max(map(abs, samples[i:i+9600])) for i in range(0, len(samples)-9599, 9600)]
    low = min(peaks)
    assert peaks[1] > 3300 and low < peaks[1] / 12 and abs(peaks[-2] - peaks[1]) < 5, peaks
    assert len(set(peaks[:peaks.index(low)])) >= 6, peaks
    print(json.dumps(dict(test="pcm", elapsed=round(elapsed, 3), before=peaks[1], low=low,
                          resumed=peaks[-2])), flush=True)


def observe_actions(b):
    sync = b.plugins["sync"]
    old = sync.net.send
    actions = []

    def record(msg):
        if msg.get("t") in ("ctl", "pl_next", "pl_prev", "pl_select", "pl_add"):
            actions.append(msg["t"])
        assert not any("sleep" in str(k) for k in msg)
        return old(msg)
    sync.net.send = record
    return actions


async def peers(owner, peer, room, origin):
    a, b = owner.plugins["sync"], peer.plugins["sync"]
    await a.on_call("add", {"input": origin + "/one.mkv", "play": True})
    await until(lambda: owner.frame_ready and peer.frame_ready and a._on_current() and b._on_current())
    await a.on_call("add", {"input": origin + "/two.mkv", "play": False})
    await until(lambda: len(b.items) == 2)
    await submit(owner, "control.play", scope="room")
    await until(lambda: (peer.pos or 0) > .15 and not room.paused)
    own_actions, peer_actions = observe_actions(owner), observe_actions(peer)
    before = await peer.mpv.get("time-pos")
    revision = room.rev
    await owner.mpv.set("volume", 37)
    await owner.mpv.set(GAIN, -3.5)
    await submit(owner, "sleep.set", mode="countdown", seconds=2, fade_seconds=2)
    await asyncio.sleep(1.3)
    assert await owner.mpv.get(GAIN) < -10
    await until(lambda: a.private and owner.m["pause"] and not owner.sleep_timer.active)
    await asyncio.sleep(.5)
    delta = await peer.mpv.get("time-pos") - before
    assert not own_actions and not room.paused and room.rev == revision and delta > 1.5, (delta, own_actions)
    assert await owner.mpv.get(GAIN) == -3.5 and await owner.mpv.get("volume") == 37
    await submit(owner, "control.play", scope="personal")
    await until(lambda: not owner.m["pause"])
    assert a.private and room.rev == revision
    await a.on_call("back", {})
    await until(lambda: a._on_current() and not a.after_load)
    print(json.dumps(dict(test="local timer as host", friend_progress=round(delta, 3))), flush=True)

    await a.on_call("control_mode", {"mode": "host"})
    await until(lambda: b.control_mode == "host")
    await submit(peer, "desktop.preferences", follow="always", end="next")
    # A non-owner can stop privately even while the owner locks the room.
    await submit(peer, "sleep.set", mode="countdown", seconds=1, fade_seconds=0)
    await until(lambda: b.private and peer.m["pause"])
    prior_session = b._room_session
    b.net.writer.transport.abort()
    await until(lambda: b._room_session and b._room_session != prior_session and b._in_room(), 12)
    await asyncio.sleep(.4)
    assert b.private and peer.m["pause"] and not room.paused and not owner.m["pause"]
    assert not peer_actions
    await b.on_call("back", {})
    await until(lambda: b._on_current() and not b.after_load and not peer.m["pause"])
    print("ok  personal pause survived reconnect in host-only mode", flush=True)

    old = peer.entry
    await submit(peer, "sleep.set", mode="episode", entry=old)
    await a.on_call("next", {})
    await until(lambda: b.private and owner.frame_ready and owner.m["path"] == origin + "/two.mkv")
    assert peer.entry == old and peer.sleep_timer.active
    if room.paused:
        await submit(owner, "control.play", scope="room")
    await until(lambda: not room.paused and not owner.m["pause"])
    revision = room.rev
    await submit(peer, "control.seek", pos=38.6, scope="personal")
    await until(lambda: peer.m["eof-reached"] and peer.m["pause"] and not peer.sleep_timer.active)
    assert peer.entry == old and not peer_actions and room.rev == revision and not room.paused
    assert not peer.store.load()["items"]
    print("ok  friend chose next; peer finished exactly the armed episode", flush=True)

    # Natural EOF race: host wants to sleep; a follower should still receive
    # the normal server-side autoplay transition, exactly once.
    await b.on_call("back", {})
    await until(lambda: b._on_current() and not b.after_load and not peer.m["pause"])
    await a.on_call("add", {"input": origin + "/three.mkv", "play": False})
    await until(lambda: len(b.items) == 3)
    await submit(owner, "desktop.preferences", end="next", follow="always")
    await submit(owner, "control.seek", pos=37, scope="room")
    await until(lambda: (owner.pos or 0) >= 36 and (peer.pos or 0) >= 36)
    own_actions.clear()
    held = owner.entry
    await submit(owner, "sleep.set", mode="episode", entry=held)
    await until(lambda: a.private and not owner.sleep_timer.active and owner.m["pause"])
    await until(lambda: b._on_current() and peer.m["path"] == origin + "/three.mkv"
                and peer.frame_ready and not peer.m["pause"] and (peer.pos or 0) > .2, 10)
    assert not room.paused and not own_actions and not peer_actions
    assert owner.entry == held and owner.m["eof-reached"] and owner.m["pause"]
    print("ok  host slept through EOF, server advanced the follower without a room command", flush=True)


async def solo(b, origin):
    urls = [origin + "/three.mkv", origin + "/four.mkv"]
    ids = (await submit(b, "queue.add", items=[dict(input=url) for url in urls]))["ids"]
    await submit(b, "queue.select", id=ids[0])
    await until(lambda: b.frame_ready)
    entry = b.entry
    await submit(b, "sleep.set", mode="episode", entry=entry)
    await submit(b, "control.seek", pos=38.7, scope="personal")
    await until(lambda: b.m["eof-reached"] and b.m["pause"] and not b.sleep_timer.active)
    await asyncio.sleep(.45)
    assert b.entry == entry and b.item_id == ids[0] and not b.loading
    await submit(b, "queue.select", id=ids[0])
    await until(lambda: b.frame_ready and not b.m["eof-reached"])
    await submit(b, "sleep.set", mode="episode", entry=b.entry)
    await submit(b, "sleep.cancel")
    await submit(b, "control.seek", pos=38.7, scope="personal")
    await until(lambda: b.frame_ready and b.item_id == ids[1] and not b.m["pause"])
    print("ok  personal queue stopped on EOF; cancel restored automatic next", flush=True)


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            await render(root, server)
            async with client(root, "owner", server.port) as (owner, _), \
                    client(root, "peer", server.port) as (peer, _):
                await peers(owner, peer, server.rooms["test"], origin)
                await solo(peer, origin)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-sleep-") as temp:
        asyncio.run(main(Path(temp)))
