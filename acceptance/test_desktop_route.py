"""真窗口里的房间放映路线：两个双窗客户端把房间片单排成路线，投岔路、匿名塞盲盒，一直走完。
再把片子放到头，两边的画面上都摆出下一站，直接在画面上投票。

不联网。规则和旧版混连由 test_spire.py 等后端程序验收，这里看真界面能不能走通。
单人那条在 test_desktop_tools.py 的整季导入后面接着走。
"""
import asyncio
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import call, click
from test_desktop_preview import check_region
from test_desktop_wake import middle

SECRET = "BV1qW4y1a7fU"
WAY = "(q('.sp-way')?.innerText||'')"
CARD = "!q('#yqk-next').hidden"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.8)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("route-" + name + ".png")))


async def press(page, op):
    where = ".yqk-landing [data-act=route-%s]:not(:disabled)" % op
    await page.until("!!q('%s')?.offsetWidth" % where, 8)
    await click(page, where)


async def seen(host):
    """路线照常要等片子放完才走下一站。这几部链接不联网放不了，直接替房主说一声看完了。"""
    await host.js("hallCall('spire',{op:'complete',round:room.spire.round,room_session:room.room_session})")


async def verify(host, player, guest, viewer):
    before = await player.js("[room.current.id,last.entry]")
    for n in range(5):
        await host.js("hallCall('add',{input:'https://www.bilibili.com/video/BV1xx411c7m%d/',title:'放映第%d部',play:false})" % (n, n + 1))
    await host.until("q('.sp-door')?.innerText.includes('排成路线')", 10)
    assert not await guest.js("!!q('.sp-door')"), "排路线是房主的事，成员这边不出现入口"
    await press(host, "on")
    await host.until("document.querySelectorAll('.sp-stop').length===4", 6)
    assert await host.js("q('.sp-stop .yqk-row').classList.contains('chosen')"), "正在放的打头"
    assert not await guest.js("!!q('.sp-way')"), "房主还在排，没发给大家"
    await press(host, "open")
    await shot(host, "先摆给自己看")
    await press(host, "start")
    for page in (host, guest):
        await page.until("document.querySelectorAll('.sp-stop').length===4 && room.spire.phase==='watching'", 8)
    assert not await guest.js("!!q('[data-act=route-count],[data-act=route-cancel]')"), "定哪部、收掉都只有房主有"
    assert await player.js("[room.current.id,last.entry]") == before
    # 没放完就先投下一部
    await press(host, "early")
    for page in (host, guest):
        await page.until("document.querySelectorAll('.sp-fork .lit').length===2", 6)
    assert await player.js(CARD) is False and await viewer.js(CARD) is False, "片子还在放，不挡画面"
    side = ".sp-fork > .yqk-row:last-child .yqk-row-pick"
    await click(guest, side)
    await host.until(WAY + ".includes('1 票')", 6)
    await click(host, side)
    await guest.until(WAY + ".includes('2 票，你投的')", 6)
    await shot(guest, "成员投票")
    await press(host, "count")
    for page in (host, guest):
        await page.until("!q('.sp-fork') && " + WAY + ".includes('排在下一位')", 6)
    assert await player.js("[room.current.id,last.entry]") == before
    await seen(host)
    await guest.until("!!q('.sp-form-slot form')", 6)
    await click(host, ".sp-box .yqk-row-pick")
    await guest.js("{const f=q('.sp-form');f.elements.url.value='https://www.bilibili.com/video/%s/?p=3&spm_id_from=333.1';f.requestSubmit()}" % SECRET)
    await guest.until("room.spire.submitted===true && " + WAY + ".includes('你的塞进去了')", 6)
    await host.until(WAY + ".includes('里面有 1 部')", 6)
    for page in (host, player, guest, viewer):
        assert SECRET not in await page.js("document.body.innerText+JSON.stringify(room)"), "没开盒之前，谁的窗口里都不该有这部"
    await shot(guest, "盲盒已塞")
    await click(host, ".sp-box .yqk-row-pick")
    for page in (host, guest):
        await page.until("!q('.sp-box') && " + WAY + ".includes('盲盒')", 8)       # 谁塞的不说，只写盲盒
    await shot(host, "开盒")
    await seen(host)
    await host.until("!!q('.sp-next.lit [data-act=route-go]')", 6)
    await click(host, ".sp-next.lit .yqk-row-pick")
    await host.until("room.spire.phase==='watching'", 6)
    await seen(host)
    for page in (host, guest):
        await page.until("q('.sp-head')?.innerText.includes('今晚走完了')", 8)
    await shot(guest, "走完了")
    assert await player.js("[room.current.id,last.entry]") == before and not await player.js("last.paused")
    print("通过  两人在片单里投岔路、匿名塞盲盒，票数和结果都等房间确认，开盒前四个窗口都看不到塞了什么，当前影片没被打断")

    # 片尾：再排一条，放到头，两边画面上都能选
    await press(host, "off")
    await press(host, "on")
    await press(host, "start")
    await guest.until("room.spire.phase==='watching' && room.spire.level===1", 8)
    await call(player, "control.seek", pos=await player.js("last.dur") - 2, mode="absolute")
    for page in (player, viewer):
        await page.until(CARD + " && document.querySelectorAll('#yqk-next .sp-opt').length===2", 15)
    assert await guest.js("[room.spire.level,room.spire.phase]") == [2, "choosing"], "只报一次"
    for page in (player, viewer):
        await asyncio.sleep(.3)
        await check_region(page, await middle(page, "#yqk-next"), cut=True)
    assert not await viewer.js("!!q('#yqk-next [data-act=route-count]')"), "拍板的按钮只有房主有"
    await click(viewer, ".sp-opts > .sp-opt:last-child")
    await player.until("q('.sp-opts > .sp-opt:last-child').innerText.includes('1 票')", 6)
    await shot(viewer, "片尾成员投票")
    await shot(player, "片尾房主拍板")
    print("通过  放到头以后，两边的画面上都摆出下一站，mpv 给它让了位，成员在画面上投的票房主看得到")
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
