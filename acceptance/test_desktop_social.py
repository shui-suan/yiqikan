"""真窗口里的散场短评和观影接龙，顺带看自己换的形象有没有跟进大画面。两个双窗客户端，一台本机服务器。

片源只有本机起的 127.0.0.1 小服务，不联网，不碰系统鼠标、键盘和剪贴板：复制前的内容直接向桥接要。
规则由 tests/test_social.py 验收，这里看真界面能不能走通、画面有没有让位。
"""
import asyncio
import json
import tempfile
from unittest.mock import patch

import test_desktop_metro as metro
from test_desktop_dual import call, click
from test_desktop_market import button, open_market, ready, tap
from test_desktop_preview import check_region
from test_desktop_wake import middle
from test_desktop_wardrobe import tap_player

BOX = "#yqk-social"
OPEN = "!q('%s').hidden" % BOX
NOTE = "镜头转回车站的时候我才懂"


async def nudge(page, text, act):
    """等提示条说出这一句，再点上面的按钮。"""
    await page.until("(q('#yqk-toast')?.innerText||'').includes(%s)" % json.dumps(text), 10)
    await click(page, "#yqk-toast [data-act=social-%s]" % act)
    await page.until(OPEN, 6)


async def press(page, op, more=""):
    where = "%s [data-act=social-%s]%s:not(:disabled)" % (BOX, op, more)
    await page.until("!!q(%s)?.offsetWidth" % json.dumps(where), 8)
    await page.js("q(%s).click()" % json.dumps(where))


async def write(page, text, mood):
    await page.until("!!q('.so-mine textarea')", 6)
    await page.js("{const t=q('.so-mine textarea');t.value=%s;t.dispatchEvent(new Event('input',{bubbles:true}));q('.so-mine [data-mood=%s]').click()}" % (json.dumps(text), mood))
    await page.js("q('.so-mine [type=submit]').click()")


async def dress(host, player, viewer):
    """房主换上市场里的小宇航员，客人那边要能取到图。"""
    await open_market(host, "avatars")
    await ready(host, '.mk-tile[data-market-id="yiqikan.astronaut"] img')
    await tap(host, '[data-market-id="yiqikan.astronaut"]')
    await button(host, "install")
    await ready(host, "[data-mk=toggle]")
    await tap_player(player, "#yqk-btn-hall")
    await tap_player(player, "[data-costume]")
    await player.js("q('[data-wear=apply]').click();q('#yqk-btn-hall').click()")
    await viewer.until("room.members.some(m=>!m.me&&/^[0-9a-f]{32}$/.test(m.look?.art||''))", 10)
    await host.js("q('#yqk-market [data-mk=close],#yqk-drawer [data-act=drawer-close]')?.click()")


async def verify(host, player, guest, viewer, origin):
    everyone, watching = (host, player, guest, viewer), (player, viewer)
    await dress(host, player, viewer)
    for n in range(4):
        page, who = ((host, "房主"), (guest, "客人"))[n % 2]
        await page.js("hallCall('add',%s)" % json.dumps(dict(input="%s/clip%d.mkv" % (origin, n), title="%s的片 第%02d话" % (who, n // 2 + 1), play=False)))
        await host.until("room.playlist_total>=%d||room.count>=%d||document.querySelectorAll('#yqk-landing .yqk-row').length>=%d" % (n + 2, n + 2, n + 2), 8)
    before = [await p.js(metro.CURRENT) for p in watching]

    # 放到头：服务器自动开短评，画面上只提一句，点了才摊开
    assert not await player.js(OPEN)
    await call(player, "control.seek", pos=await player.js("last.dur") - 1.5, mode="absolute")
    for page in everyone:
        await page.until("room.afterglow?.phase==='open' && room.afterglow.total===2", 15)
    for page in watching:
        await page.until("!!q('#yqk-ending [data-act=social-glow]')?.offsetWidth", 10)
        await metro.shot(page, "片尾-房间里-" + ("房主" if page is player else "成员"), .5)
        await click(page, "#yqk-ending [data-act=social-glow]")
        await page.until(OPEN, 6)
        await check_region(page, await middle(page, BOX), cut=True)
    await write(player, NOTE, "moved")
    await viewer.until("document.querySelectorAll('.so-down').length===1 && room.afterglow.count===1", 6)
    for page in (guest, viewer):
        assert not await page.js("(document.body.innerText+JSON.stringify(room)).includes(%s)" % json.dumps(NOTE)), "没翻之前别人看不到写了什么"
    await metro.shot(viewer, "短评-一张扣着一张在写")
    await write(viewer, "猫跳上去那下，哈哈哈", "laugh")
    for page in watching:
        await page.until("document.querySelectorAll('.so-shown').length===2", 8)
    assert await player.js("q('.so-board').innerText") == await viewer.js("q('.so-board').innerText"), "两边翻开的一样"
    await metro.shot(player, "短评-翻开", 1.6)
    text = (await viewer.js("hallCall('afterglow',{op:'export'})"))["markdown"]
    assert NOTE in text and "房主" not in text and "客人" not in text, "导出不带昵称"
    for page in watching:
        await press(page, "close")
        await check_region(page, await middle(page, "#video-slot"), cut=False)
    print("通过  放完只提一句，点开才写；没翻之前看不到别人的，交齐两边一起翻，导出没有昵称，收起后画面回来")

    # 接龙：面板里点开，牌桌摆在放映窗，两个人轮着打
    await click(host, "[data-act=social-start]")
    await player.until(OPEN + " && !!q('.so-hand.mine .so-play:enabled')", 10)
    assert await host.js(OPEN) is False
    order = await player.js("[...document.querySelectorAll('.so-play')].map(b=>+b.dataset.id)")
    assert len(order) == 4, order
    await metro.shot(player, "接龙-第一棒")
    await press(player, "pick", '[data-id="%d"]' % order[2])
    for page in everyone:
        await page.until("room.chain?.count===1", 6)
    await nudge(viewer, "轮到你接片了", "chain")
    await viewer.until("!!q('.so-hand.mine .so-play:enabled')", 6)
    await press(viewer, "pick", '[data-id="%d"]' % order[3])
    await player.until("room.chain.count===2 && !!q('.so-hand.mine')", 6)
    await metro.shot(player, "接龙-两人各打一张", 1.2)
    rows = (await player.js("hallCall('playlist',{})"))["items"]
    ids = [int(row["id"]) for row in rows]
    at = ids.index(order[2])
    assert ids[at:at + 2] == [order[2], order[3]] and [i for i in ids if i in order[:2]] == order[:2], "打出去的接在一起，没打的还是原来的先后"
    assert [await p.js(metro.CURRENT) for p in watching] == before, "只排队，不换片"
    tones = [await p.js("[...document.querySelectorAll('.so-film')].slice(1).map(li=>li.style.getPropertyValue('--c'))") for p in watching]
    assert tones[0] == tones[1] and len(set(tones[0][:2])) == 2, ("两边给同一个人的颜色一样", tones)
    assert not await player.js("(q('#yqk-toast')?.innerText||'').includes('轮到你')"), "牌桌开着就不再提"
    await press(player, "finish")
    for page in watching:
        await page.until("room.chain.phase==='finished' && !!q('[data-act=social-save-chain]')", 6)
    text = (await viewer.js("hallCall('chain',{op:'export'})"))["markdown"]
    assert text.count("\n1. ") == 1 and "\n2. " in text and "http" not in text, text
    await metro.shot(viewer, "接龙-接完了")
    for page in watching:
        await press(page, "close")
    print("通过  面板点开、放映窗摆牌桌，两人轮着打，片单只把打出去的排到后面，当前影片没换，导出没有地址")

    # 换上的形象举着手电打光，也坐进今晚专线的车里
    await click(host, "[data-act=spot-open]")
    for page in watching:
        await page.until("!q('#yqk-spot').hidden && room.spotlight.phase==='open'", 8)
    await metro.shot(viewer, "形象-打光", 1.7)
    await player.js("q('#yqk-spot [data-act=spot-cancel]').click()")
    for page in watching:
        await page.until("q('#yqk-spot').hidden && room.spotlight.phase==='idle'", 6)
    await click(host, "[data-act=metro-open]")
    await metro.says(player, text="今晚专线")
    await metro.shot(player, "形象-坐进专线", 1.2)
    await metro.press(player, "start")
    await metro.says(viewer, text="下一站", seconds=15)
    await metro.shot(viewer, "形象-朋友那边看到的", 1.4)
    print("通过  自己换的形象进了打光和专线，朋友那边取到的是同一张图")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-social-", ignore_cleanup_errors=True) as tmp:
        with patch.object(metro, "verify", verify):
            asyncio.run(metro.run(tmp))
