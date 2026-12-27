"""Real WebView2 drag data on temporary profiles, without global mouse input."""
import asyncio
import _winapi
import json
from pathlib import Path
import shutil
import tempfile

import rig
from test_local_files import rejected, request, start


async def drop(page, *files, mode="play"):
    # Keep the demo's drop handler and real postMessageWithAdditionalObjects.
    # Capture its receipt and simulate each of the production page's targets.
    await page.js("""window.receipt = null;
        window.originalRequest ??= demo.client.request;
        demo.client.request = (type, payload, attachments) => {
            if (type !== 'window.drop') return originalRequest(type, payload, attachments);
            return originalRequest(type, {...payload, mode:%s}, attachments)
                .then(r => receipt = r, e => receipt = {error:e.code, message:e.message});
        }""" % json.dumps(mode))
    data = {"items": [], "files": [str(f) for f in files], "dragOperationsMask": 1}
    for kind in ("dragEnter", "dragOver", "drop"):
        await page.cdp.send("Input.dispatchDragEvent", {"type": kind, "x": 80, "y": 90, "data": data},
                            session=page.session)
    return await page.until("window.receipt", 16)


async def check(root, app):
    player = await start(app)
    season = root / "私有 春天 01"
    season.mkdir()
    for name in ("EP10.mkv", "EP2.mkv"):
        shutil.copyfile(rig.CHECK_VIDEO, season / name)
    other = season / "子目录"
    other.mkdir()
    (other / "EP03.mp4").write_bytes(b"x")
    (season / "EP03.ass").write_text("local", encoding="utf-8")
    queue = request("queue.list", {})
    await rejected(player, "window.drop", {"mode": "folder", "path": str(season)}, "BAD_REQUEST")
    await rejected(player, "window.drop", {"mode": "folder"}, "INVALID_FOLDER")
    for paths in ((season, other), (season, season / "EP03.ass"), (season / "EP2.mkv", season)):
        result = await drop(player, *paths)
        assert result.get("error") == "INVALID_FOLDER" and season.name not in result["message"], result
    assert (await drop(app, season / "EP2.mkv", mode="folder")).get("error") == "INVALID_FOLDER"
    link = root / "alias"
    _winapi.CreateJunction(str(season), str(link))
    assert (await drop(app, link, mode="folder")).get("error") == "INVALID_FOLDER"
    assert (await player.js(queue))["total"] == 0
    print("PASS rejected raw paths, missing attachments, mixed drops, multiple folders, junctions and mismatched files")

    first = await drop(app, season, mode="folder")
    assert set(first) == {"added", "duplicates", "total", "rev", "folder", "cancelled"}, first
    assert first["folder"] and not first["cancelled"] and first["added"] == first["total"] == 2, first
    for mode in ("queue", "play", "room"):
        repeat = await drop(player, season, mode=mode)
        assert repeat == dict(first, added=0, duplicates=2), repeat
    items = (await player.js(queue))["items"]
    assert [i["name"] for i in items] == ["EP2.mkv", "EP10.mkv"], items
    for page in {app, player}:
        assert not await page.js("Boolean(demo.play?.ready)")
        assert season.name not in await page.js("JSON.stringify(demo.events)")
    assert season.name not in app.log()
    print("PASS folder, queue, play and room targets only append to personal queue, natural order, no playback or paths")

    empty = root / "empty"
    empty.mkdir()
    assert (await drop(app, empty)).get("error") == "NO_VIDEOS"
    for n in range(201):
        (empty / f"E{n}.mkv").write_bytes(b"x")
    assert (await drop(app, empty)).get("error") == "FOLDER_LIMIT"
    assert (await player.js(queue))["total"] == 2
    (empty / "E200.mkv").unlink()
    assert (await drop(player, empty))["added"] == 200
    assert (await player.js(queue))["total"] == 202
    print("PASS empty and oversized folders leave queue unchanged, exactly 200 videos accepted")

    clip = root / "clip.mkv"
    shutil.copyfile(rig.CHECK_VIDEO, clip)
    assert await drop(app, clip, mode="queue") == {"opened": None, "added": 1}
    assert not await player.js("Boolean(demo.play?.ready)")
    opened = await drop(player, clip)
    assert opened.get("opened", {}).get("status") == "loaded", opened
    entry = await player.until("demo.play?.ready && demo.play.entry")
    subtitle = root / "local.srt"
    subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    assert await drop(player, subtitle) == {"subtitle": True}
    assert (await drop(app, other, mode="room"))["added"] == 1
    deep = root / ("A" * 110) / ("B" * 110) / ("C" * 50)
    deep.mkdir(parents=True)
    (deep / "EP04.mp4").write_bytes(b"x")
    assert (await drop(player, deep, mode="folder"))["added"] == 1
    assert await player.js("demo.play?.ready && demo.play.entry") == entry
    print("PASS video enqueue, playback, subtitle, long folder path and playback preserved during import")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-folder-drop-", ignore_cleanup_errors=True) as tmp:
        app = rig.App(tmp, "viewer")
        try:
            await check(Path(tmp), app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
