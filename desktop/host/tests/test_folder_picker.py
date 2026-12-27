"""Exercise the native season picker. Only message the dialog of the temporary test app."""
import asyncio
from pathlib import Path
import shutil
import tempfile

import rig
from test_local_files import choose, rejected, request, start


async def check(root, app):
    player = await start(app)
    season = root / "春天 季節 01"
    season.mkdir()
    for name in ("EP10.mkv", "EP2.mkv"):
        shutil.copyfile(rig.CHECK_VIDEO, season / name)
    (season / "EP03.ass").write_text("local", encoding="utf-8")
    folder = "window.open_folder"
    for kind in (folder, "queue.import_folder"):
        await rejected(player, kind, {"path": str(season)}, "BAD_REQUEST")
    assert await choose(app, folder, {}) == {"cancelled": True}
    assert (await player.js(request("queue.list", {})))["total"] == 0
    print("PASS user cancellation and direct web path rejection")
    reply = await choose(player, folder, {}, season)
    assert set(reply) == {"added", "duplicates", "rev", "total", "cancelled"} and reply["added"] == 2, reply
    again = await choose(app, folder, {}, season)
    assert again["duplicates"] == 2 and again["added"] == 0 and again["rev"] == reply["rev"]
    items = (await player.js(request("queue.list", {})))["items"]
    assert [i["name"] for i in items] == ["EP2.mkv", "EP10.mkv"], items
    assert season.name not in app.log()
    for page in {app, player}:
        assert season.name not in await page.js("JSON.stringify(demo.events)")
        assert not await page.js("Boolean(demo.play && demo.play.ready)")
    print("PASS native picker, Unicode directory, EP2 before EP10, idempotent, no path in events or logs, no play")
    req = request("link.extract", {"text": "【新番】 https://b23.tv/Abc012?private=demo 推荐"})
    assert await player.js(req) == {"url": "https://b23.tv/Abc012", "host": "b23.tv", "short": True}
    assert (await player.js(request("queue.list", {})))["total"] == 2
    print("PASS link extraction response, no auto-open or enqueue")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-folder-picker-", ignore_cleanup_errors=True) as tmp:
        app = rig.App(tmp, "viewer")
        try:
            await check(Path(tmp), app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
