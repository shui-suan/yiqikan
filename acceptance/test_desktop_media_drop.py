"""Real WinForms pickers and WebView2 drop attachments. Pass --dual to test both windows.

Uses temporary profiles and silent audio. No system-wide input or clipboard access.
Set YQK_MPV, YQK_CHECK_VIDEO and YQK_TEST_BIN as for desktop/host/tests/rig.py.
"""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop/host/tests"))
import rig  # noqa: E402
from test_folder_drop import drop  # noqa: E402
from test_local_files import choose, rejected, request, start  # noqa: E402


async def check(root, app):
    player = await start(app)
    audio, playlist = root / "私有配音.WAV", root / "私有清单.m3u8"
    with wave.open(str(audio), "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", ""))
        output.writeframes(b"\x00\x00" * (8000 * 60))
    for name in ("EP10.mkv", "EP2.mkv", "film.mkv"):
        shutil.copyfile(rig.CHECK_VIDEO, root / name)
    clip = root / "film.mkv"
    playlist.write_text("#EXTM3U\nEP10.mkv\nEP2.mkv\n", encoding="utf-8-sig")
    queue = request("queue.list", {})
    tracks = request("control.audio_tracks", {})
    for page in {app, player}:
        for kind in ("control.audio_file", "queue.import_playlist", "window.open_audio", "window.open_playlist",
                     "control.screenshot", "window.drop"):
            await rejected(page, kind, {"path": str(audio)}, "BAD_REQUEST")
            await rejected(page, kind, [], "BAD_REQUEST")
        for action in ("audio_file", "import_playlist", "Control.Audio_File", "queue.import_playlist", "screenshot"):
            await rejected(page, "plugin.call", {"action": action, "args": {"path": str(playlist)}}, "BAD_REQUEST")
    for files in ((clip, audio), (playlist, clip), (audio, playlist), (audio, audio)):
        assert (await drop(player, *files, mode="room")).get("error") == "BAD_REQUEST"
    assert (await drop(app, audio, mode="room")).get("error") == "NO_VIDEO"
    assert (await player.js(queue))["total"] == 0
    print("PASS both windows reject forged requests, aliases, mixed batches and idle room audio")

    assert await choose(app, "window.open_playlist", {}) == {"cancelled": True}
    assert await choose(player, "window.open_files", {"mode": "play"}, playlist) == {"error": "BAD_REQUEST"}
    first = await drop(player, playlist, mode="room")
    assert set(first) == {"added", "duplicates", "rev", "total", "cancelled", "playlist"}, first
    assert first["playlist"] and first["added"] == first["total"] == 2 and not first["cancelled"]
    again = dict(first, added=0, duplicates=2)
    picked = await choose(app, "window.open_playlist", {}, playlist)
    assert picked == again, (picked, again)
    assert await drop(player, playlist, mode="playlist") == again
    hls = root / "私有直播.m3u"
    hls.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\npart.ts\n", encoding="utf-8")
    result = await drop(app, hls, mode="play")
    assert result.get("error") == "HLS_PLAYLIST" and hls.stem not in result["message"], result
    assert [i["name"] for i in (await player.js(queue))["items"]] == ["EP10.mkv", "EP2.mkv"]
    assert not await player.js("Boolean(demo.play?.ready)")
    print("PASS native playlist picker, preserved order, idempotent personal queue and HLS rejection")

    assert (await drop(player, clip))["opened"]["status"] == "loaded"
    entry = await player.until("demo.play?.ready && demo.play.entry")
    await app.js(request("control.pause", {}))
    before = await app.js(queue)
    shot = await player.js(request("control.screenshot", {}))
    assert set(shot) == {"filename"} and Path(shot["filename"]).name == shot["filename"], shot
    saved = Path(app.data) / "screenshots" / shot["filename"]
    assert saved.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    initial = (await player.js(tracks))["tracks"]
    assert await choose(player, "window.open_audio", {}) == {"cancelled": True}
    attached = await choose(app, "window.open_audio", {}, audio)
    assert attached == {"audio": True}, attached
    active = await player.js(tracks)
    assert len(active["tracks"]) == len(initial) + 1 and active["entry"] == entry, active
    assert any(t["selected"] and t["id"] not in {i["id"] for i in initial} for t in active["tracks"]), active
    for page, mode in ((player, "audio"), (app, "play"), (player, "room"), (app, "queue")):
        assert await drop(page, audio, mode=mode) == {"audio": True}
    assert active == await app.js(tracks) and (await app.js(queue))["total"] == before["total"]
    assert await player.js("demo.play?.paused && demo.play.entry") == entry
    print("PASS native audio picker and automatic attachment on play, queue and room targets preserve playback")

    async def switch():
        await rejected(player, "window.open_playlist", {}, "BUSY")
        assert (await drop(player, root / "EP2.mkv"))["opened"]["status"] == "loaded"
        await player.until(f"demo.play?.ready && demo.play.entry !== {entry}")

    stale = await choose(app, "window.open_audio", {}, audio, switch)
    assert stale == {"error": "STALE_MEDIA"}, stale
    assert len((await player.js(tracks))["tracks"]) == len(initial)
    # Only the dedicated desktop track reply may contain the selected basename.
    selected, = [t for t in active["tracks"] if t["selected"]]
    assert selected.pop("local_title") == audio.name
    public = app.log() + json.dumps(active, ensure_ascii=False)
    for page in {app, player}:
        public += await page.js("JSON.stringify([demo.play,demo.events])")
    for private in (audio.stem, playlist.stem, hls.stem, root.name):
        assert private not in public, private
    print("PASS stale audio rejected after switching films, no private names or paths in events and logs")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-media-drop-", ignore_cleanup_errors=True) as tmp:
        app = rig.App(tmp, "viewer")
        try:
            await check(Path(tmp), app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
