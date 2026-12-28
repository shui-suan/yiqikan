"""Real mpv, PCM levels and two tracks, no speakers or personal settings."""
import asyncio
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from preset_samples import signal_levels
from test_room_stall import client, Server, submit, until
from test_player import CHECK_VIDEO, SRC
from test_tracks import bilingual
from yqk.market.playback import LABEL, PlaybackPresets
from yqk.playback_tools import NIGHT_GRAPH, NIGHT_LABEL


def check_pcm(root):
    binary = os.environ.get("YQK_MPV") or shutil.which("mpv") or str(SRC / "packaging/deps/mpv.exe")
    raw, raw_peak = signal_levels(binary, root)
    out, peak = signal_levels(binary, root, NIGHT_GRAPH)
    print("PCM 440 Hz loud-quiet difference %.2f -> %.2f dB, peak %.2f -> %.2f dBFS" %
          (raw[3] - raw[2], out[3] - out[2], raw_peak, peak))
    assert out[3] - out[2] < raw[3] - raw[2] - 12
    assert raw[2] - 3 <= out[2] <= raw[2] + .01 and peak < -8
    levels, restored = signal_levels(binary, root)
    assert abs(restored - raw_peak) < .01 and all(abs(a-b) < .01 for a, b in zip(levels, raw))


async def check_ipc(b, root):
    await submit(b, "open", input=str(CHECK_VIDEO))
    await until(lambda: b.frame_ready)
    frame = root / "frame.jpg"
    await b.mpv.command("screenshot-to-file", str(frame), "video")
    movie = root / "test.mkv"
    movie.write_bytes(bilingual(frame.read_bytes()))
    await submit(b, "open", input=str(movie))
    await until(lambda: b.frame_ready)
    await b.mpv.set("pause", True)
    entry = b.entry

    async def night(**args):
        return (await submit(b, "control.loudness", entry=entry, **args))["enabled"]

    assert not await night()
    await b.mpv.command("af", "add", "@independent:lavfi=[volume=0.99]")
    baseline = await b.mpv.get("af")
    assert await night(enabled=True)
    assert await night(enabled=True)
    preset = PlaybackPresets(b)
    preset.audio = dict(compression=.1, ceiling=-1, voice=2, bass=0)
    await preset._audio()
    assert (await submit(b, "control.audio_delay", entry=entry, step=.1))["delay"] == .1
    for aid, rate in ((2, 24000), (1, 16000)):
        await submit(b, "control.audio_track", entry=entry, id=aid)
        await asyncio.sleep(.2)
        assert await b.mpv.get("audio-params/samplerate") == rate
        assert await b.mpv.get("audio-delay") == .1 and await night()
        assert sorted(r["label"] for r in await b.mpv.get("af")) == sorted([LABEL, NIGHT_LABEL, "independent"])
    assert not await night(enabled=False)
    assert LABEL in [r["label"] for r in await b.mpv.get("af")]
    assert await night(enabled=True)
    preset.audio = None
    await preset._audio()
    assert await night()
    assert not await night(enabled=False)
    assert await b.mpv.get("af") == baseline and await b.mpv.get("audio-delay") == .1
    print("PASS switched 16/24 kHz tracks, market preset toggled, preserved independent af and +100 ms delay")


async def main(root):
    check_pcm(root)
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        async with client(root, "night", server.port, extra=("--aid=auto", "--ao=null")) as (b, _):
            room = server.rooms["test"]
            before = room.rev
            await check_ipc(b, root)
            assert before == room.rev and not room.items
    finally:
        await server.stop()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-night-") as tmp:
        asyncio.run(main(Path(tmp)))
