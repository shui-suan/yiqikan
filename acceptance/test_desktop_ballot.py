"""真窗口里的投票选片：两个双窗客户端从小面板塞片、投票、否决和开牌，不联网，也不打断正在放的影片。

规则、限流和旧版混连由 test_room_ballot*.py 验收，这里看真界面能不能走通。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click

CARDS = "Array.from(document.querySelectorAll('.bal-card'),c=>c.innerText.replace(/\\s+/g,' '))"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.6)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("ballot-" + name + ".png")))


async def put(page, url, title):
    await page.until("!!q('.bal-form')", 6)
    await page.js("{const f=q('.bal-form');f.elements.url.value=%s;f.elements.title.value=%s;f.requestSubmit()}" % (json.dumps(url), json.dumps(title)))
    await page.until("room.ballot?.submitted!=null", 6)


async def verify(host, player, guest, viewer):
    before = await player.js("[room.current.id,last.entry]")
    for page in (host, guest):
        await page.until("!!room.ballot && !!q('[data-act=drawer-ballot]')?.offsetWidth", 8)
        await page.js("q('[data-act=drawer-ballot]').click()")
        await page.until("!!q('.yqk-ballot')", 4)
    assert not await guest.js("!!q('[data-bal=start]')"), "only the host opens a round"
    await click(host, "[data-bal=start]")
    await put(host, "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3&spm_id_from=333.1", "周末先看这个")
    await put(guest, "https://youtu.be/7UJ4CFRGd-U?t=3", "线性代数访谈")
    for page in (host, guest):
        await page.until("document.querySelectorAll('.bal-card').length===2", 6)
    seen = await guest.js(CARDS)
    assert any("周末先看这个 不知道谁塞的" in card for card in seen) and "小橘" not in "".join(seen), seen
    await shot(guest, "投票中")
    mine = "Array.from(document.querySelectorAll('.bal-card')).find(c=>c.innerText.includes('%s')).querySelector('[data-bal=%s]').click()"
    await host.js(mine % ("线性代数访谈", "pick"))
    await guest.until("room.ballot.items.some(i=>i.title==='线性代数访谈'&&i.votes===1)", 6)
    await guest.js(mine % ("周末先看这个", "ban"))
    assert await guest.js("room.ballot.banned") is None, "one tap must not spend the only veto"
    await guest.js(mine % ("周末先看这个", "ban"))
    await host.until("room.ballot.items.some(i=>i.banned)", 6)
    await click(host, "[data-bal=reveal]")
    for page in (host, guest):
        await page.until("q('.bal-win')?.innerText.includes('阿蓝 塞的，1 票')", 6)
    await shot(guest, "开牌")
    await shot(player, "全场打call")
    await click(host, "#yqk-drawer [data-act=drawer-close]")
    await host.until("Array.from(document.querySelectorAll('.yqk-row-title'),e=>e.textContent).join().includes('线性代数访谈')", 6)
    assert await player.js("[room.current.id,last.entry]") == before and not await player.js("last.paused")
    print("通过  两人匿名塞片，投票和否决都等房间确认，开牌揭晓，胜出的排进片单，当前影片没被打断")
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-ballot-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
