"""真实 mpv + WebView2，双端本机护盾隔离与单窗调色。所有输入定向送到测试窗口。"""
import asyncio
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_browse import drag
from test_desktop_dual import WAKE, action, call, click, released, rig
from test_desktop_ergonomics import prefs
from test_desktop_hall import keep
from test_desktop_marks import open_tool
from test_desktop_tools import near, value
from test_desktop_wave import ordinary

MOODS = {
    "original": ("原画", (0, 0, 0, 0)), "night": ("深夜暖影", (-12, -8, -12, 6)),
    "film": ("复古胶片", (4, 14, -24, -6)), "mono": ("黑白默片", (0, 16, -100, -4)),
}
FRAME = "!!q('#yqk-shield button')?.offsetWidth"


async def snap(page, name):
    await asyncio.sleep(.42)
    keep(page, name)


async def toggle(page, enabled):
    await page.js("document.activeElement?.blur()")
    for event in ("rawKeyDown", "keyUp"):
        await page.cdp.send("Input.dispatchKeyEvent", dict(type=event, key="x", code="KeyX",
                            windowsVirtualKeyCode=88), session=page.session)
    await page.until(("last.shield && " if enabled else "!last.shield && !") + "(" + FRAME + ")", 5)


async def visuals(pipe):
    return tuple([await pipe.get(prop) for prop in ("video-zoom", "volume", "mute")])


async def together(host, player, guest, viewer):
    for p in (player, viewer):
        await p.js("q('[data-act=rewind-ack]')?.click()")
    await ordinary(player)
    left, right = map(peers.player_pipe, (player, viewer))
    try:
        await left.connect(timeout=3)
        await right.connect(timeout=3)
        assert await left.get("pid") != await right.get("pid")
        await call(player, "control.volume", value=70)
        await value(left, "volume", near(70))
        original, friend = await visuals(left), await visuals(right)
        start = await right.get("time-pos")
        await player.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
        await snap(player, "护盾-01-开启前")
        await toggle(player, True)
        await value(left, "video-zoom", near(math.log2(.65), .0001))
        await value(left, "volume", near(28))
        await viewer.until("room.members.some(m=>m.name==='小橘' && m.shield)", 6)
        await guest.until("q('.yqk-member-state.shielded')?.textContent.includes('护盾中')", 6)
        assert not await viewer.js(FRAME)
        assert await viewer.js("q('#yqk-shell').classList.contains('hall-room')")
        await snap(player, "护盾-02-仅自己缩小")
        await snap(viewer, "护盾-03-朋友放映厅")
        await snap(guest, "护盾-04-朋友成员栏")
        assert friend == await visuals(right)
        assert (await right.get("time-pos")) > start and not await right.get("pause")
        print("通过  本机 %s → %s，朋友 %s 无变化，时钟推进" % (original, await visuals(left), friend))
        await toggle(player, False)
        await viewer.until("!room.members.some(m=>m.shield)", 5)
        await guest.until("!q('.yqk-member-state.shielded')", 5)
        assert original == await visuals(left) and friend == await visuals(right)
        print("通过  X 恢复本人原画幅和音量，两端成员状态复原")
        await viewer.js(WAKE)
        await viewer.js("q('#yqk-btn-hall').click()")
        await viewer.until("q('[data-foley=hall]')?.offsetWidth", 5)
        await snap(viewer, "影院拟音-放映厅")
        await toggle(player, True)
        await viewer.until("room.members.some(m=>m.shield)", 6)
        await action(host, "go-home")
        await player.until("hostState.player_visible===false && !last.shield", 5)
        await viewer.until("!room.members.some(m=>m.shield)", 6)
        assert original == await visuals(left) and friend == await visuals(right)
        print("通过  收起放映窗自动撤盾，原片继续，朋友端解除捂眼")
        await viewer.js("q('#yqk-tools [data-action=close]')?.click()")
        await toggle(viewer, True)
        await host.until("room.members.some(m=>m.name==='阿蓝' && m.shield)", 6)
        await viewer.js("hallCall('leave',{})")
        await viewer.until("!room.connected && !last.shield", 6)
        assert friend == await visuals(right)
        print("通过  来宾在放映厅开启护盾，退房时恢复缩放和音量")
        for p in (host, player, guest, viewer):
            assert not await p.js("problems"), await p.js("problems")
    finally:
        left.close()
        right.close()


def movie(app):
    folder = Path(app.config).parent
    path = folder / "media/暮色灯塔.mkv"
    assert not path.exists()
    shutil.copyfile(os.environ.get("YQK_WAVE_CLIP") or folder / "media/SyncCheck.mkv", path)
    if app.args:
        app.args = [str(path)]
    return path


async def dual(tmp):
    boot = peers.boot

    async def prepare(app):
        movie(app)
        return await boot(app)

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", together):
        await peers.run(tmp)


async def picture(page, pipe):
    await page.js(WAKE)
    await open_tool(page, "#yqk-btn-brightness")
    await page.until("q('[data-tune=mood]')?.offsetWidth", 6)
    for key, (name, values) in MOODS.items():
        selector = '[data-tune=mood][data-value=%s]' % key
        await click(page, selector)
        await page.until("q('%s').getAttribute('aria-pressed')==='true'" % selector, 5)
        for prop, n in zip(("brightness", "contrast", "saturation", "gamma"), values):
            await value(pipe, prop, n)
        await snap(page, "画面-" + name)
        print("通过  %s 实测四项 %s" % (name, values))
    await click(page, "#yqk-tools [data-action=reset]")
    for prop in ("brightness", "contrast", "saturation", "gamma"):
        await value(pipe, prop, 0)
    await click(page, "#yqk-tools [data-act=shield]")
    await page.until(FRAME, 4)
    entry = await page.js("last.entry")
    await call(page, "control.volume", value=61)
    await call(page, "control.video_view", entry=entry, zoom=.8)
    await value(pipe, "video-zoom", near(math.log2(.8), .0001))
    await page.js("q('#yqk-tools [data-action=close]')?.click()")
    await click(page, "#yqk-shield button")
    await page.until("!last.shield", 4)
    await value(pipe, "video-zoom", near(math.log2(.8), .0001))
    await value(pipe, "volume", near(61))
    print("通过  手调两项后由角标解除，保留音量 61 与 80% 画幅")


async def switch_movie(page, pipe):
    entry = await page.js("last.entry")
    await call(page, "control.mute", muted=True)
    await page.until("last.muted", 5)
    await toggle(page, True)
    assert await pipe.get("mute")
    second = Path(page.args[0]).with_name("月光电台.mkv")
    shutil.copyfile(page.args[0], second)
    await drag(page, {"items": [], "files": [str(second)]}, "play")
    await page.until("last.ready && last.entry && last.entry!==%d && !last.shield" % entry, 8)
    await value(pipe, "volume", near(61))
    await value(pipe, "video-zoom", near(0, .0001))
    assert await pipe.get("mute")
    print("通过  静音中开启护盾，拖入第二部后保持静音、音量复原、不带入上部缩放")


async def settings(page):
    await action(page, "drawer-settings")
    await page.until("q('[data-foley=prefs]')?.offsetWidth", 5)
    await page.js("q('[data-foley=prefs]').scrollIntoView({block:'center'})")
    await snap(page, "影院拟音-偏好")
    await page.js("""{const v=q('[data-foley=prefs] input');v.value=21;
        for (const name of ['input','change']) v.dispatchEvent(new Event(name,{bubbles:true}))}""")
    await prefs(page, "foley_volume", 21)
    await click(page, "[data-foley=prefs] button")
    await prefs(page, "foley_enabled", False)
    await page.until("q('[data-foley=prefs] input').disabled", 4)
    print("通过  拟音音量与开关写入临时偏好，关闭后音量控件停用")
    await action(page, "drawer-keys")
    await page.until("q('.key-sheet')?.textContent.includes('胆小鬼护盾')", 5)
    await page.js("""[...document.querySelectorAll('.key-sheet .key-group')]
        .find(node=>node.textContent.includes('护盾')).scrollIntoView({block:'center'})""")
    await snap(page, "护盾-05-快捷键卡")


async def single(tmp):
    page, _ = released(tmp)
    page.settings.pop("windows", None)
    page.args = [str(movie(page))]
    Path(page.data).mkdir(exist_ok=True)
    (Path(page.data) / "window.json").write_text('{"check_updates":false}', encoding="utf8")
    with (Path(page.config).parent / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
        f.write("\nao=null\n")
    old = rig.HOST
    try:
        rig.HOST = page.host_dir
        await page.start()
        await page.until("!!document.querySelector('#yqk-shell')", 10)
        await page.js("""window.q=s=>document.querySelector(s);window.last={};window.problems=[];
            window.addEventListener('error',e=>problems.push(e.message));
            window.addEventListener('unhandledrejection',e=>problems.push(String(e.reason)));
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='playback.updated')last=m.payload;
            })""")
        await page.until("last.ready && last.dur>10", 15)
        await call(page, "control.pause")
        await page.until("last.paused", 5)
        await call(page, "control.seek", pos=6, mode="absolute")
        await page.until("Math.abs(last.pos-6)<.4", 5)
        pipe = peers.player_pipe(page)
        try:
            await pipe.connect(timeout=3)
            await picture(page, pipe)
            await switch_movie(page, pipe)
            await settings(page)
            assert not await page.js("problems"), await page.js("problems")
        finally:
            pipe.close()
    finally:
        rig.HOST = old
        if getattr(page, "hwnd", None):
            await page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-cinema-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(single(tmp) if "--single" in sys.argv else dual(tmp))
