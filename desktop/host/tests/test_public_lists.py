"""Native public-list workflow in a fresh profile. No real user media or network.

Use --dual to check the file-dialog lock and confirmation across windows.
"""
import asyncio
import json
from pathlib import Path
import tempfile

import rig
from test_local_files import choose, rejected, request, start


LOAD = "window.open_list"
SAVE = "window.save_list"
VIDEO = "https://www.bilibili.com/video/BV17Ky6zqETA/?p="


async def check(root, app):
    player = await start(app)
    path = root / "周末的片单 🎬.yqk-list.json"
    for op in ("queue.public.import", " QUEUE.PUBLIC.EXPORT ", "public.import", "queue_public_export"):
        await rejected(app, op, {"text": "private"}, "BAD_REQUEST")
    for args in ({"ids": []}, {"ids": ["a", "a"]}, {"text": "{}"}, {"path": str(path)}):
        await rejected(player, SAVE, args, "BAD_REQUEST")
    await rejected(app, LOAD, {"path": str(path)}, "BAD_REQUEST")

    async def busy():
        await rejected(player, SAVE, {}, "BUSY")
        await rejected(player, "window.open_replay", {"entry": 1}, "BUSY")

    assert await choose(app, LOAD, {}, while_open=busy) == {"cancelled": True}
    assert await choose(player, SAVE, {}) == {"saved": False, "cancelled": True}
    print("PASS native list command boundary and cross-dialog cancellation")

    local = root / "本地视频.avi"
    local.touch()
    await rejected(player, "queue.add", {"items": [{"input": str(local)}]}, "BAD_REQUEST")
    picked = await choose(player, "window.open_files", {"mode": "queue"}, local)
    assert picked["added"] == 1 and picked["opened"] is None, picked
    queued = await player.js(request("queue.list", {}))
    assert queued["total"] == 1 and queued["items"][0]["name"] == local.name, queued
    rows = [{"input": VIDEO + "7&token=NeverExport", "title": "PrivateURL"},
            {"input": VIDEO + "3", "title": "第 3 集 🎬"}, {"input": VIDEO + "4", "title": str(local)}]
    current = await player.js(request("queue.add", {"items": rows}))
    ids = [queued["items"][0]["id"], *current["ids"]]
    assert len(ids) == len(set(ids)) == 4
    saved = await choose(player, SAVE, {"ids": ids}, path)
    assert saved == {"saved": True, "cancelled": False, "count": 2, "skipped": 2}, saved
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert all(s not in raw.decode("utf-8") for s in ("NeverExport", "PrivateURL", local.name, str(root)))
    doc = json.loads(raw)
    assert set(doc) == {"format", "version", "items"}
    assert all(set(item) == {"url", "title"} for item in doc["items"])
    assert doc["items"][0]["title"] == rows[1]["title"]
    await player.js(request("queue.clear", {}))
    assert (await app.js(request("queue.list", {})))["total"] == 0
    print("PASS host export omits local files, credentials and private title")

    path.write_bytes(raw.ljust(65536))
    preview = await choose(app, LOAD, {}, path)
    assert set(preview) == {"cancelled", "count", "token", "items"} and preview["count"] == 2, preview
    assert preview["items"] == [dict(row, index=i + 1) for i, row in enumerate(doc["items"])]
    assert (await player.js(request("queue.list", {})))["total"] == 0
    for bad in (raw.ljust(65537), b"\xff", raw.replace(b"https://www.bilibili.com", b"http://127.0.0.1")):
        path.write_bytes(bad)
        assert await choose(player, LOAD, {}, path) == {"error": "INVALID_LIST"}
    assert (await app.js(request("queue.list", {})))["total"] == 0
    args = {"token": preview["token"], "indices": [2], "group": "周末", "tags": ["打卡"]}
    added = await player.js(request("queue.public.add", args))
    assert added["added"] == 1 and added["total"] == 1
    assert (await app.js(request("queue.public.add", args)))["added"] == 0
    saved = root / "重新导出.yqk-list.json"
    assert (await choose(player, SAVE, {}, root / "重新导出"))["count"] == 1
    assert json.loads(saved.read_bytes())["items"] == doc["items"][1:]
    print("PASS 65536-byte preview is opt-in, invalid input has no effect, selected-only add is idempotent")

    # Both the escaped import frame and indexed preview exceed the normal 64 KiB pipe limit.
    doc["items"] = [dict(url=VIDEO + str(i), title="星" * 83) for i in range(1, 201)]
    large = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    assert 63500 < len(large) <= 65536, len(large)
    path.write_bytes(large.ljust(65536))
    preview = await choose(app, LOAD, {}, path)
    assert preview["count"] == 200 and len(preview["items"]) == 200
    assert len(json.dumps(preview, ensure_ascii=False, separators=(",", ":")).encode()) > 65536
    await rejected(player, "queue.public.add", dict(args, token="unknown"), "STALE_LIST")
    await rejected(player, "queue.public.add", dict(args, target="room"), "BAD_REQUEST")
    assert (await app.js(request("queue.list", {})))["total"] == 1
    await app.js(request("queue.clear", {}))
    add_all = {"token": preview["token"], "indices": list(range(200, 0, -1))}
    assert (await app.js(request("queue.public.add", add_all)))["added"] == 200
    big_out = root / "全部分集.yqk-list.json"
    assert await choose(player, SAVE, {}, big_out) == {
        "saved": True, "cancelled": False, "count": 200, "skipped": 0}
    exported = json.loads(big_out.read_bytes())
    assert [row["url"] for row in exported["items"]] == [row["url"] for row in preview["items"]]
    for page in {app, player}:
        events = await page.js("JSON.stringify(demo.events)")
        assert path.name not in events and preview["token"] not in events
        assert path.name not in app.log() and saved.name not in app.log()
        assert not await page.js("Boolean(demo.play && demo.play.ready)")
    print("PASS 200-row preview, large framing, invalid token refused, no playback, no path in logs or events")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-list-picker-", ignore_cleanup_errors=True) as tmp:
        app = rig.App(tmp, "viewer")
        try:
            await check(Path(tmp), app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
