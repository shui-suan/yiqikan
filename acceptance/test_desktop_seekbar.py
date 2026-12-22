"""用 YQK_RELEASES 下的双窗口包、随包测试片和临时档案验证进度条插件。"""
import asyncio
import tempfile

from test_desktop_market import pages, released, rig
from test_desktop_upgrade import call


HUNTER = "yiqikan.hunter"
SLANT = "yiqikan.slant"
GRANTS = ["ui.seekbar"]


async def install(panel, pid):
    info = await call(panel, "market.detail", id=pid, version="1.0.0")
    obj = info["manifest"]
    assert obj["kind"] == "seekbar" and obj["permissions"] == GRANTS
    await call(panel, "market.install", id=pid, version=obj["version"], grants=GRANTS,
               sha256=info["sha256"], revision=info["revision"])
    return obj["defaults"]


async def check(panel, player, expected, *, initial=False):
    for view in (panel, player):
        if not initial:
            await view.until("skinEvents.length > 0", 5)
            events = await view.js("skinEvents.splice(0)")
            assert events == [{"seekbar": expected}], events
        hello = await call(view, "hello")
        snap = hello.get("snapshot", hello)
        assert snap["appearance"]["seekbar"] == expected
        assert snap["playback"]["ready"] and not snap["playback"]["paused"]
        pb = snap["playback"]
        end = pb["buffered_until"]
        assert end is None or (type(end) in (int, float) and 0 <= end <= pb["dur"])

    # 检查实际应用到放映窗的样式，停用后同时清除自定义属性和类名。
    painted = await player.js("""(() => {
        const el = q('#yqk-shell');
        return [el.classList.contains('bar-skin'), ...['hue','mine','tint','h','slant']
            .map(name => el.style.getPropertyValue('--bar-' + name))];
    })()""")
    wanted = [False, "", "", "", "", ""]
    if expected:
        wanted = [True, str(expected["hue"]), str(expected["mine"]), f"{expected['tint'] * 100:g}%",
                  f"{expected['height']}px", f"{-expected['slant']}deg"]
    assert painted == wanted, (painted, wanted)


async def exercise(panel):
    player = await pages(panel)
    for view in (panel, player):
        await view.until("last.ready && !last.paused && last.pos>0 && last.item_id", 9)
        await view.js("""window.skinEvents=[];window.interrupted=false;
            const entryAtStart=last.entry;
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='appearance.updated')skinEvents.push(m.payload);
                if(m.type==='playback.updated' && (m.payload.paused || !m.payload.ready ||
                   m.payload.entry!==entryAtStart))window.interrupted=true;
            })""")
    await check(panel, player, None, initial=True)
    height = await player.js("q('#video-slot').offsetHeight")
    assert height > 0
    hunter = await install(panel, HUNTER)
    await check(panel, player, hunter)
    custom = dict(hunter, hue=222, height=6, trail=0)
    info = await call(player, "market.detail", id=HUNTER)
    await call(player, "market.configure", id=HUNTER, revision=info["revision"],
               grants=GRANTS, settings=custom)
    await check(panel, player, custom)
    assert await player.js("q('#video-slot').offsetHeight") == height
    slant = await install(panel, SLANT)
    await check(panel, player, slant)
    assert not (await call(panel, "market.detail", id=HUNTER))["enabled"]
    print("通过  双窗口外观事件、快照、实际样式、自定义参数和同类互斥")

    await call(panel, "market.permissions", id=SLANT, grants=[])
    await check(panel, player, None)
    await call(panel, "market.toggle", id=HUNTER, enabled=True)
    await check(panel, player, custom)
    await call(panel, "market.uninstall", id=HUNTER)
    await check(panel, player, None)
    await call(panel, "market.uninstall", id=SLANT)
    assert (await call(panel, "market.list", category="seekbar", filter="installed"))["total"] == 0
    start = await player.js("last.pos")
    await player.until("last.pos>%s" % (start + .4), 5)
    for view in (panel, player):
        assert await view.js("!window.interrupted && !skinEvents.length")
    print("通过  撤权与卸载恢复默认，重新启用保留自定义样式，播放不中断")


async def run(panel):
    rig.HOST = panel.host_dir
    assert panel.settings.get("windows") == "dual" and panel.args
    try:
        await panel.start()
        await exercise(panel)
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-seekbar-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[0]))
