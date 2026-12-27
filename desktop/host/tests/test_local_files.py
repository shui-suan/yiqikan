"""Exercise the real WebView2, Windows dialogs, bridge and two loopback mpv clients.

Use --dual to pick from the panel and save from the player. Uses temporary profiles. No global keyboard, mouse, clipboard or desktop capture.
"""
import asyncio
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile

import rig

sys.path.insert(0, str(Path(rig.PROJECT) / "acceptance"))
from test_room_stall import Server, client  # noqa: E402
from test_source_alignment import make_versions  # noqa: E402


def request(kind, args):
    return "demo.client.request(%s,%s)" % (json.dumps(kind), json.dumps(args))


STATE = request("plugin.call", {"plugin_id": "sync", "action": "room.state", "args": {}})


async def rejected(app, kind, args, code):
    got = await app.js(request(kind, args) + ".then(()=>null, e=>e.code)")
    assert got == code, (kind, got)


async def choose(app, kind, args, path=None, while_open=None):
    """Only send messages to this process's own common file dialog."""
    await app.js("window.answer=null; " + request(kind, args) +
                 ".then(data=>answer=data,e=>answer={error:e.code}); true")
    await rig.file_dialog(app, path, while_open)
    return await app.until("window.answer", 10)


async def missing(app, number):
    state = await app.until(STATE + ".then(s=>!s.loading && s.missing?.id===" + str(number) + " && s)", 15)
    return {"room_session": state["room_session"], "room_item_id": str(state["current"]["id"])}


async def start(app):
    dual = "--dual" in sys.argv
    if dual:
        app.settings["windows"] = "dual"
    await app.start()
    ready = "window.demo && demo.state && demo.state.bridge"
    await app.until(ready, 25)
    if not dual:
        return app
    # WM_CLOSE on the player alone hides it. Close the owning panel at cleanup.
    forms = {hwnd for hwnd in rig.windows() if rig.pid_of(hwnd) == app.proc.pid
             and rig.class_of(hwnd).startswith("WindowsForms")}
    app.hwnd = next((rig.u.GetWindow(hwnd, 4) for hwnd in forms if rig.u.GetWindow(hwnd, 4) in forms), app.hwnd)
    player = copy.copy(app)
    for _ in range(80):
        targets = (await app.cdp.send("Target.getTargets", {}))["targetInfos"]
        pages = {p["url"].split("role=")[1]: p["targetId"] for p in targets if p["type"] == "page"
                 and p["url"].startswith("https://ui.yiqikan.example/") and "role=" in p["url"]}
        if "panel" in pages and "player" in pages:
            break
        await asyncio.sleep(.1)
    else:
        raise AssertionError("未找到放映窗与面板")
    for role, page in (("panel", app), ("player", player)):
        r = await app.cdp.send("Target.attachToTarget", {"targetId": pages[role], "flatten": True})
        page.session = r["sessionId"]
        await page.until(ready, 15)
    return player


async def exercise(root, app, owner, original, alternate):
    player = await start(app)
    # An over-nested web message must not end the WinForms event loop.
    await app.js("chrome.webview.postMessage({type:'window.save_text',payload:Array(45).fill(0).reduce(v=>[v],0)})")
    sync = owner.plugins["sync"]
    await sync.on_call("add", {"input": str(original), "play": True})
    ids = await missing(app, 1)
    picker = "window.open_substitute"
    forged = dict(ids, path=str(alternate))
    for action in ("room.substitute", "substitute", "ROOM.SUBSTITUTE", "Substitute"):
        await rejected(app, "plugin.call", {"plugin_id": "sync", "action": action, "args": forged}, "BAD_REQUEST")
    await rejected(app, picker, forged, "BAD_REQUEST")
    assert await choose(app, picker, ids) == {"cancelled": True}
    assert await missing(app, 1) == ids
    print("通过  网页直传路径与别名被拦截，取消选片仍保持缺片")

    async def switch():
        await rejected(player, "window.open_files", {}, "BUSY")
        other = root / "next.mkv"
        shutil.copyfile(original, other)
        await sync.on_call("add", {"input": str(other), "play": True})
        await missing(app, 2)

    assert await choose(app, picker, ids, alternate, switch) == {"error": "STALE_MEDIA"}
    ids = await missing(app, 2)
    empty = root / "empty.mkv"
    empty.touch()
    assert await choose(app, picker, ids, empty) == {"error": "INVALID_MEDIA"}
    assert await missing(app, 2) == ids
    reply = await choose(app, picker, ids, alternate)
    assert reply == {"substitute": True}, reply
    await app.until(STATE + ".then(s=>s.substitute && !s.missing && !s.loading && demo.play.ready)", 12)
    assert len(sync.items) == 2 and sync.current == 2
    print("通过  选择时房主换片，旧请求失效。重新选片后真实 mpv 跟播，公共片单不变")

    entry = await player.until("demo.play.ready && demo.play.entry")
    await app.js(request("bookmark.add", {"entry": entry, "note": "台词 🎬"}))
    ticket = await player.js(request("bookmark.export", {"entry": entry, "include_notes": True}))
    text = ticket["markdown"]
    assert "台词 🎬" in text and alternate.stem not in text
    save = "window.save_text"
    dest = root / "本地票根.md"
    await rejected(app, save, {"path": str(dest), "text": text}, "INVALID_TEXT")
    assert await choose(player, save, {"text": text}) == {"saved": False, "cancelled": True}
    assert not dest.exists()
    assert await choose(player, save, {"text": text}, dest) == {"saved": True, "cancelled": False}
    assert dest.read_bytes() == text.encode("utf-8")
    public = ""
    for page in {app, player}:
        public += await page.js("JSON.stringify([demo.events,demo.play])")
    for name in (alternate.stem, dest.stem):
        assert name not in public and name not in app.log(), name
    print("通过  真实票根取消和保存，中文与表情逐字节一致。网页事件和宿主日志未含私有文件名")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-dialogs-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        videos = make_versions(root)
        server = Server()
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "owner", server.port) as (owner, _):
                app = rig.App(tmp, "viewer", conf=f"server = 127.0.0.1:{server.port}\nroom = test\n"
                                                  "auto_connect = yes\nready_at_start = yes\n")
                try:
                    await exercise(root, app, owner, *videos)
                finally:
                    if hasattr(app, "hwnd"):
                        await app.close()
                    elif getattr(app, "proc", None) and app.proc.poll() is None:
                        app.proc.terminate()
        finally:
            await server.stop()


if __name__ == "__main__":
    asyncio.run(main())
