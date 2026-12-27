"""真窗口里的播控唤醒和组件页：鼠标在画面中间不叫醒，靠近下沿才出播控，mpv 只给露出来的那一条让位。

位置消息按宿主的格式发给测试页面，不动真鼠标。组件页只看状态，不联网、不下载、不登记浏览器。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import WAKE, call, click, released
from test_desktop_preview import check_region

IDLE = "q('#yqk-shell').matches('.idle:not(.show-top)')"


async def aim(player, **zones):
    spot = {"active": True, "inside": True, "x": .5, "y": .5, "top": False, "bottom": False, "left": False, "right": False, **zones}
    await player.js("chrome.webview.dispatchEvent(new MessageEvent('message',{data:{event:true,type:'window.pointer',payload:%s}}))" % json.dumps(spot))


async def middle(player, selector):
    """这一条正中间，换算成 mpv 窗口里的像素。"""
    return await player.js("""(() => {
        const r = q('%s').getBoundingClientRect(), s = q('#video-slot').getBoundingClientRect(), k = devicePixelRatio;
        return [r.left + r.width / 2 - s.left, r.top + r.height / 2 - s.top].map(n => Math.round(n * k));
    })()""" % selector)


async def wake(player):
    await player.js(WAKE)
    await player.until("!q('#yqk-shell').matches('.idle,.tucking')", 3)
    top, deck = await middle(player, "#yqk-header"), await middle(player, "#yqk-deck")
    await check_region(player, top, cut=True)
    await check_region(player, deck, cut=True)

    async def expect(up, down, why, **zones):
        await player.until(IDLE, 7)
        await check_region(player, deck, cut=False)
        await aim(player, **zones)
        await asyncio.sleep(.45)
        await check_region(player, top, cut=up)
        await check_region(player, deck, cut=down)
        assert await player.js("q('#yqk-shell').classList.contains('idle')") == (not down), why

    await expect(False, False, "在画面中间动，播控不该出来")
    await expect(False, False, "靠边只露锁，播控不该出来", left=True)
    assert await player.js("q('#yqk-shell').classList.contains('show-locks')"), "靠边没有露出锁"
    await expect(True, False, "碰上沿只露标题栏", top=True)
    await expect(True, True, "靠近下沿该出播控", bottom=True)
    print("通过  中间和两侧不叫出播控，上沿只露标题栏，靠近下沿才全出来，mpv 让位的地方对得上")


async def parts(panel):
    got = await call(panel, "window.components")
    assert [item["id"] for item in got["items"]] == ["mpv", "yt-dlp", "deno", "browser"], got
    await click(panel, "[data-act=drawer-plugins]")
    await click(panel, "[data-tab=parts]")
    await panel.until("document.querySelectorAll('[data-part]').length===4", 5)
    text = await panel.js("Object.fromEntries(Array.from(document.querySelectorAll('[data-part]'),e=>[e.dataset.part,e.innerText]))")
    say = {"installed": "已就绪", "missing": "还没装", "mismatch": "对不上", "unsafe": "动不了"}
    for item in got["items"][:3]:
        want = "你播放器旁边那份" if item["id"] == "yt-dlp" and item["status"] == "missing" and got["resolver_source"] == "adjacent" else say[item["status"]]
        assert want in text[item["id"]], (item, text[item["id"]])
    assert "Chrome" in text["browser"] and "Edge" in text["browser"], text
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.6)
        panel.shot().save(str(Path(os.environ["YQK_SHOTS"]) / "组件页.png"))
    # 登记浏览器会改系统设置，先问一句；这里只看它问，不点确认
    if await panel.js("!!q('[data-pt=get][data-id=browser]')"):
        await click(panel, "[data-pt=get][data-id=browser]")
        await panel.until("!!q('[data-pt=yes][data-id=browser]')", 3)
        await click(panel, "[data-pt=no][data-id=browser]")
    assert (await call(panel, "window.components"))["task"]["phase"] == "idle", "只看状态，不该动到什么"
    print("通过  组件页照宿主的真实状态写，连浏览器先问一句：", {i["id"]: i["status"] for i in got["items"]})


async def run(tmp):
    panel, _ = released(tmp)
    try:
        player = await peers.boot(panel)
        await player.until("last.ready && last.dur>40", 15)
        await player.until("last.pos>.3", 8)
        await wake(player)
        await parts(panel)
        for page in (panel, player):
            assert await page.js("problems") == []
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-wake-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
