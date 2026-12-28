"""Exercise local tracks in a real room, without opening windows or speakers."""
import asyncio
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

from test_room_stall import client, Server, submit, until, Stream
from test_player import CHECK_VIDEO, make_wave
from yqk import danmaku
from yqk.common import BridgeError


def bilingual(jpeg):
    """One JPEG still and two different mono PCM sample rates in Matroska."""
    def element(tag, data):
        size = len(data)
        width = (size + 1).bit_length() // 7 + 1
        return bytes.fromhex(tag) + (size | (1 << (7 * width))).to_bytes(width, "big") + data

    def track(number, kind, codec, extra):
        return element("ae", element("d7", bytes([number])) + element("73c5", bytes([number])) +
                       element("83", bytes([kind])) + element("86", codec) + extra)

    header = element("1a45dfa3", element("4282", b"matroska"))
    info = element("1549a966", element("2ad7b1", b"\x0f\x42\x40") + element("4489", struct.pack(">d", 8000.)))
    size = element("e0", element("b0", b"\x02\x80") + element("ba", b"\x01\x68"))
    tracks = track(1, 1, b"V_MJPEG", size)
    rates = [16000, 24000]
    for i, rate in enumerate(rates):
        audio = element("e1", element("b5", struct.pack(">d", rate)) + element("9f", b"\1") +
                        element("6264", b"\x10"))
        tracks += track(i + 2, 2, b"A_PCM/INT/LIT", audio + element("22b59c", [b"jpn", b"zho"][i]) +
                        element("536e", b"file:///C:/sensitive/clip.wav?key=private-code"))
    blocks = []
    for t in range(0, 8000, 250):
        for i, data in enumerate((jpeg, bytes(rates[0] // 2), bytes(rates[1] // 2))):
            blocks.append(element("a3", struct.pack(">BhB", 129 + i, t, 128) + data))
    cluster = element("1f43b675", element("e7", b"\0") + b"".join(blocks))
    return header + element("18538067", info + element("1654ae6b", tracks) + cluster)


async def local_media(b, root, ass):
    m, entry = b.mpv, b.entry
    audio = make_wave(root / "私人 配音.WAV")
    state = await submit(b, "control.audio_file", path=audio)
    assert state == await submit(b, "control.audio_file", entry=entry, path=audio)
    assert state == await submit(b, "control.audio_tracks")
    assert len(state["tracks"]) == 3 and state["tracks"][2]["selected"]
    assert [t.get("local_title") for t in state["tracks"]] == [None, None, Path(audio).name]
    assert root.name not in str(state) and str(state).count("私人") == 1
    await asyncio.sleep(.2)
    assert await m.get("audio-params/samplerate") == 8000
    await submit(b, "control.audio_track", entry=entry, id=1)
    assert state == await submit(b, "control.audio_track", entry=entry, id=3)
    alt = make_wave(root / "私人 讲评.WAV")
    pair = await submit(b, "control.audio_file", entry=entry, path=alt)
    assert [t.get("local_title") for t in pair["tracks"]] == [None, None, Path(audio).name, Path(alt).name]
    assert pair["tracks"][-1]["selected"] and root.name not in str(pair)
    assert await submit(b, "control.audio_tracks") == pair

    extra = root / "私人 翻译.srt"
    extra.write_text("1\n00:00:00,000 --> 00:00:07,000\n译文\n", encoding="utf-8")
    await submit(b, "control.subtitle_file", entry=entry, path=str(extra))
    secondary = await m.get("sid")
    await submit(b, "control.subtitle_file", entry=entry, path=str(root / "source.srt"))
    primary = await m.get("sid")
    state = await submit(b, "control.secondary_subtitle", entry=entry, id=secondary)
    assert not state["secondary_blocked"] and state["secondary_id"] == secondary
    assert {t["id"]: t["local_title"] for t in state["tracks"]} == {primary: "source.srt", secondary: extra.name}
    assert root.name not in str(state) and str(state).count("私人") == 1
    assert "私人" not in str(b.snapshot(local_names=True))
    await m.command("seek", 2, "absolute+exact")
    await asyncio.sleep(.2)
    assert await m.get("sub-text") == "Before" and await m.get("secondary-sub-text") == "译文"
    try:
        await b.set_overlay("danmaku/danmaku", str(ass), "弹幕")
    except BridgeError as err:
        assert err.code == "SUBTITLE_BUSY"
    else:
        raise AssertionError("danmaku replaced bilingual captions")
    assert await m.get("sid") == primary and await m.get("secondary-sid") == secondary
    await submit(b, "control.secondary_subtitle", entry=entry, id=None)
    assert await m.get("sid") == primary and not await m.get("secondary-sid")
    await b.set_overlay("danmaku/danmaku", str(ass), "弹幕")
    overlay = await m.get("secondary-sid")
    state = await submit(b, "control.subtitles")
    assert state["secondary_blocked"] and state["secondary_id"] is None
    for target in (None, secondary):
        try:
            await submit(b, "control.secondary_subtitle", entry=entry, id=target)
        except BridgeError as err:
            assert err.code == "SUBTITLE_BUSY"
        else:
            raise AssertionError("secondary subtitle command replaced danmaku")
        assert await m.get("sid") == primary and await m.get("secondary-sid") == overlay
    print("ok  two external WAV labels, bilingual labels, danmaku exclusion and local 8000 Hz WAV")


async def exercise(b, root):
    m = b.mpv
    await submit(b, "open", input=str(CHECK_VIDEO))
    await until(lambda: b.frame_ready)
    frame = root / "frame.jpg"
    await m.command("screenshot-to-file", str(frame), "video")
    movie = root / "first.mkv"
    other = root / "next.mkv"
    movie.write_bytes(bilingual(frame.read_bytes()))
    shutil.copyfile(movie, other)
    await submit(b, "open", input=str(movie))
    await until(lambda: b.frame_ready)
    await m.set("pause", True)
    entry = b.entry
    tracks = await submit(b, "control.audio_tracks")
    assert await m.get("audio-params/samplerate") == 16000
    assert [t["language"] for t in tracks["tracks"]] == ["jpn", "zho"]
    assert "sensitive" not in str(tracks) and "private-code" not in str(tracks)
    assert tracks["tracks"][0]["selected"]
    selected = await submit(b, "control.audio_track", entry=entry, id=2)
    await asyncio.sleep(.2)
    print("audio jpn 16000 -> zho", await m.get("audio-params/samplerate"))
    assert selected["tracks"][1]["selected"] and await m.get("audio-params/samplerate") == 24000

    sub = root / "source.srt"
    sub.write_text("1\n00:00:01,750 --> 00:00:02,500\nBefore\n", encoding="utf-8")
    ass = root / "overlay.ass"
    lines = [(0, 1, 25, 0xff00ff, "Moving Danmaku")]
    ass.write_text(danmaku.to_ass(lines, size=60, opacity=1)[0], encoding="utf-8-sig")
    await local_media(b, root, ass)

    async def shot(name, t):
        await m.command("seek", t, "absolute+exact")
        await asyncio.sleep(.2)
        primary, secondary = await m.get("sub-text"), await m.get("secondary-sub-text")
        print(name, await m.get("time-pos"), repr(primary), repr(secondary))
        assert "Moving Danmaku" in secondary and await m.get("secondary-sub-delay") == 0
        path = root / (name + ".png")
        await m.command("screenshot-to-file", str(path), "subtitles")
        return path.read_bytes(), primary

    before, primary = await shot("both", 2)
    assert primary == "Before"
    await m.set("sub-visibility", False)
    alone, _ = await shot("only-secondary", 2)
    blank = root / "video.png"
    await m.command("screenshot-to-file", str(blank), "video")
    assert alone != before and alone != blank.read_bytes()
    # Every video frame is the same JPEG. A change here must be the moving ASS.
    assert (await shot("moving", 3))[0] != alone
    await m.set("sub-visibility", True)
    result = await submit(b, "control.subtitle", entry=entry, step=1)
    assert result["can_delay"] and result["delay"] == 1
    delayed, primary = await shot("shifted", 2)
    assert delayed == alone and not primary
    assert (await shot("later", 3))[1] == "Before"
    await submit(b, "control.subtitle", entry=entry, reset=True)
    assert (await shot("reset", 2))[0] == before
    await submit(b, "control.subtitle", entry=entry, step=-.1)
    await submit(b, "open", input=str(other))
    await until(lambda: b.frame_ready and b.entry != entry)
    print("next", await m.get("aid"), await m.get("sub-delay"))
    assert await m.get("aid") == 1 and await m.get("sub-delay") == 0
    assert len((await submit(b, "control.audio_tracks"))["tracks"]) == 2
    assert not await m.get("secondary-sid")
    try:
        await submit(b, "control.audio_track", entry=entry, id=2)
    except BridgeError as exc:
        assert exc.code == "STALE_MEDIA"
    else:
        raise AssertionError("stale track change accepted")


async def in_room(owner, peer, room, url, sub):
    a, b = owner.plugins["sync"], peer.plugins["sync"]
    await a.on_call("add", {"input": url, "play": True})
    await until(lambda: owner.frame_ready and peer.frame_ready and a._on_current() and b._on_current())
    await a.on_call("control_mode", {"mode": "host"})
    await until(lambda: b.control_mode == "host")
    await submit(owner, "control.play", scope="room")
    await until(lambda: (peer.pos or 0) > .15 and not room.paused)
    outgoing = []
    real = b.net.send

    def record(message):
        outgoing.append(message.copy())
        return real(message)

    b.net.send = record
    revision = room.rev
    try:
        await submit(peer, "control.audio_track", entry=peer.entry, id=2)
        audio = await submit(peer, "control.audio_file", path=str(sub.parent / "私人 配音.WAV"))
        assert audio["tracks"][-1]["local_title"] == "私人 配音.WAV"
        await submit(peer, "control.subtitle_file", entry=peer.entry, path=str(sub.parent / "私人 翻译.srt"))
        secondary = await peer.mpv.get("sid")
        await submit(peer, "control.subtitle_file", entry=peer.entry, path=str(sub))
        caps = await submit(peer, "control.secondary_subtitle", entry=peer.entry, id=secondary)
        assert {t["local_title"] for t in caps["tracks"]} == {sub.name, "私人 翻译.srt"}
        await submit(peer, "control.audio_delay", entry=peer.entry, step=-.1)
        await submit(peer, "control.subtitle", entry=peer.entry, step=-.25)
        await asyncio.sleep(.55)
    finally:
        b.net.send = real
    assert await peer.mpv.get("aid") == 3 and await peer.mpv.get("sub-delay") == -.25
    assert await peer.mpv.get("secondary-sid") == secondary
    assert await peer.mpv.get("audio-delay") == -.1 and await owner.mpv.get("audio-delay") == 0
    assert await owner.mpv.get("aid") == 1 and await owner.mpv.get("sub-delay") == 0
    assert not await owner.mpv.get("sid") and not await owner.mpv.get("secondary-sid")
    for view in (peer.snapshot(local_names=True), owner.snapshot(local_names=True),
                 await b.on_call("diagnostics", {}), await a.on_call("diagnostics", {})):
        assert "私人" not in str(view) and sub.name not in str(view)
    assert not any(msg.get("t") in ("ctl", "pl_add", "pl_select") for msg in outgoing)
    assert all(label not in str(outgoing) for label in (
        sub.name, "私人", "local_title", "private-code", "sub-delay", "audio_track", "audio_file",
        "secondary_subtitle", "audio_delay", "audio-delay"))
    assert room.rev == revision and not room.paused
    assert b._on_current() and a._on_current() and not b.private
    print("ok  follower changed audio track, audio delay and dual captions locally in a host-only room")


async def main(root):
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    audio = ("--aid=auto", "--ao=null")
    try:
        async with client(root, "tracks", server.port, extra=audio) as (b, _):
            room = server.rooms["test"]
            before = room.rev
            await exercise(b, root)
            assert room.rev == before and not room.items
        stream = Stream((root / "first.mkv").read_bytes())
        stream.resume.set()
        http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
        url = "http://127.0.0.1:%d/first.mkv" % http.sockets[0].getsockname()[1]
        async with http, client(root, "owner", server.port, extra=audio) as (owner, _), \
                client(root, "peer", server.port, extra=audio) as (peer, _):
            await in_room(owner, peer, server.rooms["test"], url, root / "source.srt")
    finally:
        await server.stop()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-tracks-") as folder:
        asyncio.run(main(Path(folder)))
