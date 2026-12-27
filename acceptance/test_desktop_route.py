"""真窗口里的房间放映路线：两个双窗客户端排线、投岔路、匿名塞盲盒，一直走到散场战报。

不联网，也不打断正在放的影片。规则和旧版混连由 test_spire.py 等后端程序验收，这里看真界面能不能走通。
单人那条在 test_desktop_tools.py 的整季导入后面接着走。
"""
import asyncio
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click

SECRET = "只有塞的人知道"
STRIP = ".sp-strip[data-scope=room]"
MAP = "(q('.sp-map')?.innerText||'')"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.8)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("route-" + name + ".png")))


async def press(page, op):
    await page.until("!!q('[data-sp=%s]:not(:disabled)')" % op, 8)
    await click(page, "[data-sp=%s]" % op)


async def verify(host, player, guest, viewer):
    before = await player.js("[room.current.id,last.entry]")
    for n in range(5):
        await host.js("hallCall('add',{input:'https://www.bilibili.com/video/BV1xx411c7m%d/',play:false})" % n)
    await host.until("!!q('%s')?.offsetWidth" % STRIP, 10)
    assert not await guest.js("!!q('%s')" % STRIP), "还没开始，成员这边不出现入口"
    await click(host, STRIP)
    await host.until("document.querySelectorAll('.sp-map .sp-layer').length===4 && !!q('[data-sp=start]:not(:disabled)')", 6)
    await shot(host, "点开就有")
    await press(host, "mine")
    await press(host, "none")
    ids = await host.js("Array.from(document.querySelectorAll('.sp-pick')).map(b=>b.dataset.value).filter(i=>+i!==room.current.id).slice(0,4)")
    for i in ids:
        await host.js("q('.sp-pick[data-value=\"%s\"]').click()" % i)
    await press(host, "plan")
    await host.until("document.querySelectorAll('.sp-map .sp-layer').length===3 && !!q('[data-sp=open]')", 6)
    await click(host, "[data-sp=open]")
    await press(host, "start")
    await guest.until("!!q('%s.live')?.offsetWidth" % STRIP, 8)
    await click(guest, STRIP)
    await guest.until("document.querySelectorAll('.sp-shelf span').length===3", 5)
    assert not await guest.js("!!q('[data-sp=resolve],[data-sp=cancel]')"), "定哪部、收掉都只有房主有"
    # 第一层只有一部，出发时一起定下，排到下一位，正在放的不动
    await host.until(MAP + ".includes('排在下一位')", 6)
    assert await player.js("[room.current.id,last.entry]") == before
    await press(host, "complete")
    for page in (host, guest):
        await page.until("document.querySelectorAll('[data-sp=pick]').length===2", 6)
    await click(guest, "[data-sp=pick][data-value=\"2\"]")
    await host.until(MAP + ".includes('1 票')", 6)
    await click(host, "[data-sp=pick][data-value=\"2\"]")
    await guest.until(MAP + ".includes('2 票，你投的')", 6)
    await shot(guest, "成员投票")
    await press(host, "resolve")
    for page in (host, guest):
        await page.until("!!q('.sp-node.miss')", 6)
    await press(host, "complete")
    await guest.until("!!q('.sp-foot form')", 6)
    assert await host.js("q('.sp-foot [data-sp=resolve]').disabled"), "空盒子开不了"
    await guest.js("{const f=q('.sp-foot form');f.elements.url.value='https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3&spm_id_from=333.1';f.elements.title.value='%s';f.requestSubmit()}" % SECRET)
    await guest.until("room.spire.submitted===true", 6)
    await host.until(MAP + ".includes('盒里有 1 部')", 6)
    for page in (host, player, guest, viewer):
        assert SECRET not in await page.js("document.body.innerText+JSON.stringify(room)"), "没开盒之前，谁的窗口里都不该有这部"
    await shot(guest, "盲盒已塞")
    await press(host, "resolve")
    for page in (host, guest):
        await page.until(MAP + ".includes('%s')" % SECRET, 8)
    await shot(host, "开盒")
    await press(host, "complete")
    for page in (host, guest):
        await page.until("q('.sp-report')?.innerText.includes('遗憾岔路')", 8)
        assert SECRET in await page.js("q('.sp-report').innerText")
    await shot(guest, "散场战报")
    assert await player.js("[room.current.id,last.entry]") == before and not await player.js("last.paused")
    print("通过  两人投岔路、匿名塞盲盒，票数和结果都等房间确认，开盒前四个窗口都看不到塞了什么，当前影片没被打断")
    for p in (host, player, guest, viewer):
        problems = await p.js("problems")
        assert not problems, problems


async def run(tmp):
    original = peers.verify
    try:
        peers.verify = verify
        await peers.run(tmp)
    finally:
        peers.verify = original


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-route-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
