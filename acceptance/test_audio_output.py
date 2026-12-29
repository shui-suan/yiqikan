"""Opt-in silent WASAPI check with a real desktop bridge, not the null audio sink.

Set YQK_MPV to a trusted Windows build. Running the script alone tests the
default output. For a known stalled endpoint use --probe N --expect-stall
--recover M (indices in this test player's menu, 0 follows Windows). Only
this temporary mpv process changes its route. No device names are printed.
"""
import argparse
import asyncio
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import wave

from test_replay_playback import ok, solo
from test_room_stall import FLAGS, MPV, until


def silent_film(root):
    """Encode only a black test pattern and uncompressed zero-valued stereo PCM."""
    pcm = root / "silence.wav"
    with wave.open(str(pcm), "wb") as out:
        out.setparams((2, 2, 48000, 0, "NONE", "NONE"))
        out.writeframes(bytes(48000 * 4 * 60))
    movie = root / "clock.mkv"
    subprocess.run([MPV, "--no-config", "--load-scripts=no", "--no-terminal",
                    "--frames=1440", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=27,keyint=24",
                    "--of=matroska", "--oac=pcm_s16le", "--audio-file=" + str(pcm), "--o=" + str(movie),
                    "av://lavfi:color=size=192x96:rate=24:duration=60"],
                   cwd=root, capture_output=True, timeout=30, check=True, creationflags=FLAGS)
    return movie


def latest(view):
    events = view.seen("playback.updated")
    return events[-1] if events else {}


async def check(movie, bridge, panel, player, browser, options):
    mpv = bridge.mpv
    # The shared replay test harness starts mpv without audio. This isolated
    # fixture must actually use a shared-mode sound device, even with vo=null.
    assert await mpv.set("aid", "auto") and await mpv.set("ao", "wasapi")
    assert not await mpv.get("audio-exclusive")
    assert (await ok(panel, "hello"))["snapshot"]["player"]["capabilities"]["audio_devices"]
    method = "control.audio_devices"
    menu = await ok(panel, method)
    devices = menu["devices"]
    keys = [d["name"] for d in devices]
    assert len(keys) == len(set(keys)) and keys[0] == menu["current"] == "auto"
    assert all(set(d) == {"name", "label", "current"} and d["label"] for d in devices)
    assert [d["name"] for d in devices if d["current"]] == ["auto"]
    assert (await ok(player, method))["devices"] == devices
    assert (await browser.ask(method))["error"]["code"] == "FORBIDDEN"
    raw = [d["name"] for d in await mpv.get("audio-device-list") if d["name"] != "auto"]
    assert not any(name in panel.raw for name in raw if name.startswith("wasapi/"))
    for target in ["null", "pcm:file=forbidden", *raw]:
        assert not (await panel.ask(method, name=target))["ok"]
    assert await mpv.get("audio-device") == "auto"
    print("PASS two desktop sessions, opaque choices, denied non-desktop and raw targets", len(keys))

    async def choose(view, index):
        assert 0 <= index < len(keys), "Choose an available output index"
        selection = await ok(view, method, name=keys[index])
        assert selection["current"] == keys[index]
        assert [d["name"] for d in selection["devices"] if d["current"]] == [keys[index]]
        assert (await ok(panel, method))["current"] == keys[index]

    if options.probe:
        await choose(panel, options.probe)
    await ok(panel, "open", input=str(movie))
    await until(lambda: bridge.frame_ready and not bridge.m["pause"])
    assert await mpv.get("current-ao") == "wasapi" and await mpv.get("aid") == 1
    entry = bridge.entry
    views = panel, player

    def both(condition):
        return all(latest(v).get("entry") == entry and condition(latest(v)) for v in views)

    async def stalled():
        started = time.monotonic()
        await until(lambda: both(lambda s: s.get("audio_stalled") is True), 8)
        delay = time.monotonic() - started
        assert delay >= 2.5, "premature audio warning"
        assert both(lambda s: s["ready"] and not (s["buffering"] or s["paused"] or s["ended"]))
        pos, pts = await mpv.get("time-pos"), await mpv.get("audio-pts")
        await asyncio.sleep(.35)
        assert pos is not None and pos == await mpv.get("time-pos")
        assert pts is not None and pts == await mpv.get("audio-pts")
        print("PASS stalled %.2f s, sample rate %d Hz, playback %.3f s, audio %.3f s" %
              (delay, await mpv.get("audio-out-params/samplerate"), pos, pts))

    if options.expect_stall:
        await stalled()
    else:
        await until(lambda: both(lambda s: (s["pos"] or 0) > 4), 9)
        assert not any(s.get("audio_stalled") for v in views for s in v.seen("playback.updated"))
        print("PASS no warning while both views advance")

    await ok(panel, "control.pause")
    await until(lambda: both(lambda s: s["paused"] and not s.get("audio_stalled")), 2)
    if options.expect_stall:
        paused = len(panel.events)
        await asyncio.sleep(4.1)
        assert not any(e["payload"].get("audio_stalled") for e in panel.events[paused:]
                       if e["type"] == "playback.updated")
    await ok(player, "control.play")
    await until(lambda: both(lambda s: not s["paused"]), 2)
    if options.expect_stall:
        await stalled()
    pos = await mpv.get("time-pos")
    if options.recover is not None:
        start = time.monotonic()
        await choose(player, options.recover)
        await until(lambda: both(lambda s: not s.get("audio_stalled")), 2)
        print("PASS selection acknowledged, both warnings clear after %.1f ms" %
              ((time.monotonic() - start) * 1000))
    await until(lambda: both(lambda s: (s["pos"] or 0) > pos + 1), 6)
    assert bridge.entry == entry and await mpv.get("current-ao") == "wasapi"
    assert not any(latest(v).get("audio_stalled") for v in views)
    print("PASS same entry, pause clears warning, both views advancing at %d Hz (%.3f to %.3f s)" %
          (await mpv.get("audio-out-params/samplerate"), pos, latest(panel)["pos"]))


async def main(root, options):
    movie = silent_film(root)
    async with solo(root, "mpv", None) as (bridge, sessions):
        await check(movie, bridge, *sessions, options)
    bridge.mpv.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=int, default=0, help="Approved starting output index")
    parser.add_argument("--recover", type=int, help="Approved second output index")
    parser.add_argument("--expect-stall", action="store_true", help="Require a real stalled device")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This opt-in test requires Windows WASAPI")
    if args.expect_stall and (args.recover is None or args.recover == args.probe):
        parser.error("Provide a separate working output via --recover")
    with TemporaryDirectory(prefix="yqk-audio-") as folder:
        asyncio.run(main(Path(folder), args))
