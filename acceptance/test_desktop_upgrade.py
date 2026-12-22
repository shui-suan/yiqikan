"""Write fresh data using an actual prior desktop ZIP; test the upgrade in a new folder.

Never opens the regular player data. Set YQK_PREVIOUS to the Test15 or Test14-Dock4
archive directory and YQK_RELEASES to the Test16 dual directory.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_desktop_dual import click, pages, released, rig

STYLE = dict(size=44, area=0.35, duration=8, opacity=0.72)
ALIAS = "上一版观众"


async def call(panel, command, **args):
    expr = """([type,payload])=>new Promise((resolve,reject)=>{
        const id='upgrade-'+Math.random(), handler=({data:r})=>{
            if(r.id!==id) return;
            chrome.webview.removeEventListener('message',handler);
            clearTimeout(timeout);
            if(r.ok===false || r.error) reject(new Error(type+':'+(r.error?.code||'failed')));
            else resolve(r.data);
        };
        const timeout=setTimeout(()=>reject(new Error(type+' timed out')),9000);
        chrome.webview.addEventListener('message',handler);
        chrome.webview.postMessage({id,type,payload});
    })"""
    return await panel.js("(" + expr + ")(" + json.dumps([command, args]) + ")")


async def old(panel):
    rig.HOST = panel.host_dir
    try:
        await panel.start()
        player = await pages(panel)
        await panel.until("last.ready && !last.paused && last.pos>0 && last.item_id", 9)
        await call(panel, "control.seek", pos=18, mode="absolute")
        await panel.until("last.pos>17 && last.pos<25")
        await call(panel, "plugin.toggle", plugin_id="danmaku", enabled=True)
        await call(panel, "plugin.call", plugin_id="danmaku", action="settings", args=STYLE)
        await call(panel, "window.panel_dock", side="left")
        # Dock4 saves the selected side at the end of a user resize. Direct
        # these messages to the test window only, without moving the cursor.
        rig.user_resize(player.hwnd, 910, 600)
        await call(panel, "queue.add", items=[
            dict(input="https://example.org/demo%d?sign=private%d" % (n, n),
                 title="旧清单 " + str(n), driver="mpv", start_pos=0)
            for n in (1, 2)], select=False)
        items = (await call(panel, "queue.list"))["items"]
        assert len(items) == 3
        removed = items[-1]["id"]
        await call(panel, "queue.remove", id=removed)
        await panel.until("last.pos>=20")
        await call(panel, "control.pause")
        await panel.until("last.paused")
        hist = (await call(panel, "history.list"))["items"]
        assert len(hist) == 1 and hist[0]["pos"] >= 17
        await call(panel, "plugin.call", plugin_id="sync", action="room.create",
                   args=dict(mode="map", local_port=rig.free_port(), address="127.0.0.1",
                             name=ALIAS, room="仅本机"))
        await call(panel, "plugin.call", plugin_id="sync", action="room.leave", args={})
        return items[0]["id"], removed
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()


async def concurrent_edit(panel, player):
    """Keep the player edit open while the panel writes a different field."""
    await click(player, "#yqk-btn-sub")
    await player.until("q('#adjust-size')?.value==='44'")
    await player.js("q('#adjust-size').value='40'")
    await call(panel, "plugin.call", plugin_id="danmaku", action="settings", args={"area": .27})
    await click(player, "#yqk-tools [data-action=apply]")
    await player.until("!q('#adjust-size')?.offsetWidth")
    await click(player, "#yqk-btn-sub")
    await player.until("q('#adjust-size')?.value==='40' && q('#adjust-area')?.value==='27'")
    await click(player, "#yqk-tools [data-action=close]")
    # A change from another window must be visible on reopening even if no
    # edit is made in the player in the meantime.
    await call(panel, "plugin.call", plugin_id="danmaku", action="settings", args={"opacity": .63})
    await click(player, "#yqk-btn-sub")
    await player.until("q('#adjust-opacity')?.value==='63'", 3)
    print("通过  面板与放映窗交叉保存样式，重开弹幕设置时仍显示合并结果")


async def current(panel, selected, removed):
    rig.HOST = panel.host_dir
    try:
        await panel.start()
        player = await pages(panel)
        await panel.until("!!q('#yqk-landing [data-drag-scope=personal]')", 9)
        data = await call(panel, "hello")
        snap = data.get("snapshot", data)
        states = {p["plugin_id"]: p.get("ui") for p in snap["plugins"] if p["enabled"]}
        assert states["sync"]["me"] == ALIAS
        assert states["danmaku"]["settings"] == STYLE
        print("通过  旧版保存的昵称、弹幕字号、区域、时长与透明度保持一致")
        queue = snap["queue"]["items"]
        assert len(queue) == 2 and queue[0]["id"] == selected and queue[0]["played"]
        print("通过  保留旧片单 ID、顺序与已播标记")
        trash = await call(panel, "queue.trash.list")
        assert len(trash["items"]) == 1 and trash["items"][0]["id"] == removed
        assert not any(t in json.dumps([queue, trash]) for t in ("private1", "private2", "local_path"))
        await call(panel, "queue.trash.restore", id=removed)
        items = (await call(panel, "queue.list"))["items"]
        assert len(items) == 3 and items[-1]["id"] == removed
        print("通过  旧回收站可恢复，列表不暴露本地路径或签名参数")
        hist = (await call(panel, "history.list"))["items"]
        assert len(hist) == 1 and 17 <= hist[0]["pos"] < 40
        assert (await call(panel, "window.state"))["docked"] == "left"
        assert (await call(panel, "market.list", filter="installed"))["total"] == 0
        await call(panel, "history.resume", id=hist[0]["id"])
        await panel.until("last.ready && last.pos>0 && !last.paused", 9)
        start = await panel.js("last.pos")
        assert abs(start - (hist[0]["pos"] - 2)) < 1.5, (start, hist[0]["pos"])
        print("通过  左侧挂载和观看进度，旧记录 %.1fs，实际恢复 %.1fs" % (hist[0]["pos"], start))
        style_file = Path(panel.data) / "plugins/danmaku/settings.json"
        assert json.loads(style_file.read_bytes()) == STYLE
        await concurrent_edit(panel, player)
        assert json.loads(style_file.read_bytes()) == dict(STYLE, size=40, area=.27, opacity=.63)
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()


async def run(work):
    prior = Path(os.environ["YQK_PREVIOUS"]).resolve()
    prev, new = work / "上一版", work / "新版"
    old_panel = released(prev, prior)[0]
    new_panel = released(new)[1]
    assert old_panel.settings["windows"] == new_panel.settings["windows"] == "dual"
    media = work / "本地影片 旧版.mkv"
    # SyncCheck.mkv is 59.933 s. Both builds intentionally skip history for
    # clips shorter than one minute, so generate an ordinary 90 s video.
    encoder = Path(new_panel.config).parent / "app/mpv.exe"
    subprocess.run([str(encoder), "--no-config", "--load-scripts=no", "--no-audio",
                    "--frames=900", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=23",
                    "--of=matroska", "--o=" + str(media),
                    "av://lavfi:testsrc2=size=320x180:rate=10:duration=90"],
                   cwd=work, capture_output=True, check=True, timeout=30,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    old_panel.args = [str(media)]
    ids = await old(old_panel)
    before, dest = Path(old_panel.data), Path(new_panel.data)
    dest.mkdir(parents=True, exist_ok=True)
    names = ["queue.json", "history.json", "plugins.json", "window.json",
             "plugins/sync/profile.json", "plugins/danmaku/settings.json"]
    for name in names:
        assert (before / name).is_file(), name
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(before / name, dest / name)
    assert json.loads((dest / "plugins.json").read_bytes())["danmaku"] is True
    await current(new_panel, *ids)
    for name in ("plugins.json", "plugins/sync/profile.json"):
        assert (dest / name).read_bytes() == (before / name).read_bytes()
    assert not list(dest.rglob("*.broken-*"))
    print("通过  保留内置弹幕开关，旧数据无需修复")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yiqikan-upgrade-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(Path(tmp)))
