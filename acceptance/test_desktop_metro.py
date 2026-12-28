"""真窗口里的今晚专线：两个双窗客户端各加几部片，房主排线发车，放完在画面上一起选下一站，一直坐到终点。

片源只有本机起的 127.0.0.1 小服务，不联网，不碰系统鼠标、键盘和剪贴板。
规则和旧版混连由 test_coop_map.py 验收，这里看真界面能不能走通、mpv 有没有让位。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_dual import call, click
from test_desktop_preview import check_region
from test_desktop_wake import middle
from test_room_stall import Stream

SECRET = "BV1qW4y1a7fU"
OPEN = "!q('#yqk-metro').hidden"
SAY = "(q('#yqk-metro h2')?.textContent||'')"
MAP = "#yqk-metro"
CURRENT = "[room.current.id,last.entry]"


SCENE = """JSON.stringify([room.current?.id,room.playback,room.private,room.loading,room.untrusted,room.failed,
    room.coop?.phase,room.coop?.level,room.coop?.votes,room.following,room.waiting,{ready:last.ready,paused:last.paused,pos:last.pos,loading:last.loading,entry:last.entry},
    q('#yqk-metro').hidden,q('#yqk-metro').dataset.view,q('#yqk-toast')?.innerText,problems])"""


async def shot(page, name, wait=.8):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(wait)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / (name + ".png")))


async def press(page, op, where=MAP):
    """按线路图上的一个按钮。"""
    where = "%s [data-act=metro-%s]:not(:disabled)" % (where, op)
    await page.until("!!q('%s')?.offsetWidth" % where, 8)
    await click(page, where)


async def says(*pages, text, seconds=10):
    for page in pages:
        await page.until("%s && %s.includes(%s)" % (OPEN, SAY, json.dumps(text)), seconds)


async def spot(page, n):
    """第 n 个站台在页面上的位置。镜头停稳了再拿。"""
    where, was = "q('.mt-read button:nth-child(%d)')" % n, None
    await page.until("!!%s" % where, 8)
    for _ in range(60):
        now = await page.js("(r=>[Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)])(%s.getBoundingClientRect())" % where)
        if now == was:
            return now
        was = now
        await asyncio.sleep(.08)
    raise AssertionError("镜头一直没停")


async def mouse(page, kind, x, y, **more):
    """只发给这个网页，不动系统鼠标。"""
    await page.cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1, **more}, session=page.session)


def title_of(n):
    """第 n 个站台上写的片名。"""
    return "q('.mt-read button:nth-child(%d)')?.textContent.replace(/，[^，]*$/,'')" % n


async def stand(page, n):
    """点画布上的站台。"""
    x, y = await spot(page, n)
    await mouse(page, "mousePressed", x, y, buttons=1)
    await mouse(page, "mouseReleased", x, y)
    await page.until("room.coop.picked===%d || room.coop.phase==='watching'" % n, 6)


async def done(host):
    """这几部不真的放完，直接替房主说一声看完了。"""
    await host.js("hallCall('coop',{op:'complete',round:room.coop.round})")


async def covered(*pages, cut):
    for page in pages:
        await asyncio.sleep(.25)
        await check_region(page, await middle(page, MAP if cut else "#video-slot"), cut=cut)


async def verify(host, player, guest, viewer, origin):
    everyone, watching = (host, player, guest, viewer), (player, viewer)
    for page in everyone:
        await page.js("""window.signals=[];chrome.webview.addEventListener('message',({data:m})=>{
            if(m.type==='plugin.event'&&m.payload.name==='coop_signal')signals.push(m.payload.data)})""")
    before = [await p.js(CURRENT) for p in watching]
    # 房主和客人轮流各加三部
    for n in range(6):
        page, who = ((host, "房主"), (guest, "客人"))[n % 2]
        await page.js("hallCall('add',%s)" % json.dumps(dict(input="%s/clip%d.mkv" % (origin, n), title="%s的片 第%02d话" % (who, n // 2 + 1), play=False)))
        await host.until("room.count===%d||room.playlist_total===%d||document.querySelectorAll('#yqk-landing .yqk-row').length>=%d" % (n + 2, n + 2, n + 2), 8)
    await host.until("!!q('[data-act=metro-open]')?.offsetWidth", 10)
    assert not await guest.js("!!q('[data-act=metro-open]')"), "还没发车，成员这边没有入口"
    # 在面板里点开，图摆在放映窗里
    await click(host, "[data-act=metro-open]")
    await says(player, text="今晚专线")
    assert await host.js(OPEN) is False and await viewer.js("room.coop.phase") == "idle", "先摆给自己看"
    await press(player, "blind")
    await covered(player, cut=True)
    await shot(player, "专线-房主先排")
    await press(player, "start")
    for page in everyone:
        await page.until("room.coop.phase==='watching' && room.coop.level===1", 8)
    layers = await viewer.js("room.coop.layers.map(l=>[l.kind,l.ids.length])")
    assert layers == [["watch", 1], ["fork", 2], ["rest", 0], ["fork", 2], ["blind", 0], ["fork", 2]], layers
    await player.until("q('#yqk-metro').hidden", 8)
    await covered(player, cut=False)
    assert await viewer.js(OPEN) is False, "片子还在放，成员那边只提醒，不挡画面"
    assert [await p.js(CURRENT) for p in watching] == before and not await player.js("last.paused")
    print("通过  面板点开、放映窗里排线，发车后图自己收起，mpv 先让位再放回来，当前影片没被打断")

    # 放到头，两边画面上都摊开
    await call(player, "control.seek", pos=await player.js("last.dur") - 1.5, mode="absolute")
    await says(player, viewer, text="下一站去哪", seconds=15)
    assert await guest.js("[room.coop.level,room.coop.phase]") == [2, "choosing"], "放完只报一次"
    await covered(player, viewer, cut=True)
    assert not await viewer.js("!!q('#yqk-metro :is([data-act=metro-resolve],[data-act=metro-cancel])')"), "扳道岔和收班只有房主有"
    # 客人画一笔，房主那边看得见
    await spot(viewer, 1)
    w, h = await viewer.js("[q('#yqk-metro').offsetWidth,q('#yqk-metro').offsetHeight]")
    await mouse(viewer, "mousePressed", w * .3, h * .82, buttons=1)
    for i in range(1, 25):
        await mouse(viewer, "mouseMoved", w * (.3 + .012 * i), h * (.82 - .05 * (i % 5) / 4), buttons=1)
        await asyncio.sleep(.02)
    await mouse(viewer, "mouseReleased", w * .6, h * .82)
    for page in watching:
        await page.until("signals.filter(s=>s.op==='stroke').length>1", 4)
    seat = await viewer.js("room.coop.me")
    assert await player.js("signals.every(s=>s.seat===%d && s.color===%d && s.round===room.coop.round)" % (seat, seat - 1))
    assert not await player.js("room.coop.voters.some(v=>v.length)"), "画画不算投票"
    await stand(viewer, 2)
    await player.until("room.coop.voters[1].includes(%d)" % seat, 6)
    await shot(viewer, "专线-成员站上站台")
    await shot(player, "专线-房主看到笔迹和站位")
    await stand(player, 2)
    second = await host.js("room.coop.path.at(-1).selected")
    for page in watching:
        await page.until("room.current.id===%d && last.ready && !last.paused && last.pos>.2 && q('#yqk-metro').hidden" % second, 20)
    await covered(player, viewer, cut=False)
    print("通过  放完两边画面上都摊开线路图，客人的荧光笔传到房主那边，两人站到一起就发车，选中的那部两边同时开场")

    # 不等放完就去中场，写两句
    await click(host, "[data-act=metro-open]")
    await says(player, text="正在放")
    await done(host)
    for page in everyone:
        await page.until("room.coop.phase==='resting' && room.afterglow.phase==='open'", 8)
    await click(guest, "[data-act=metro-open]")
    await says(player, viewer, text="中场小憩")
    for page, text in ((viewer, "路灯那段太会了"), (player, "片尾曲一响我就没忍住")):
        await page.js("{const f=q('.mt-slot form');f.elements.text.value=%s;f.requestSubmit()}" % json.dumps(text))
        if page is viewer:
            await player.until("room.afterglow.count===1", 6)
            assert "路灯" not in await player.js("document.body.innerText"), "交齐之前不露"
    for page in watching:
        await page.until("room.afterglow.phase==='revealed'", 6)
    await shot(player, "专线-中场短评")
    await press(player, "complete")
    await says(player, viewer, text="下一站去哪")
    # 谁也不让：两边演同一次抽签
    await stand(viewer, 1)
    await stand(player, 2)
    await player.until("room.coop.votes.join()==='1,1'", 6)
    await press(player, "resolve")
    await says(player, viewer, text="扳道岔", seconds=4)
    result = await player.js("room.coop.result")
    assert result == await viewer.js("room.coop.result") and result["duration_ms"] == 1800, result
    await shot(viewer, "专线-扳道岔")
    await says(player, viewer, text="发车了", seconds=6)
    await done(host)
    print("通过  中场短评交齐才亮，谁也不让时两边照同一份抽签结果扳道岔")

    # 盲盒：没开之前谁的窗口里都看不到
    await says(player, viewer, text="这站是盲盒")
    await viewer.js("{const f=q('.mt-slot form');f.elements.url.value='https://www.bilibili.com/video/%s/?p=3&spm_id_from=333.1';f.requestSubmit()}" % SECRET)
    await player.until("room.coop.pool===1", 6)
    for page in everyone:
        assert SECRET not in await page.js("document.body.innerText+JSON.stringify(room)"), "没开盒之前，谁的窗口里都不该有这部"
    await press(player, "resolve")
    for page in watching:
        await page.until("room.coop.phase==='watching' && room.coop.level===5", 6)
    await done(host)
    await says(player, viewer, text="下一站去哪", seconds=12)
    await stand(viewer, 1)
    await stand(player, 1)
    await done(host)
    for page in watching:
        await page.until("room.coop.phase==='finished' && q('.mt-ticket').classList.contains('on')", 10)
    await shot(player, "专线-终点票根", 2.6)
    report = (await player.js("hallCall('coop',{op:'report'})"))["markdown"]
    assert "遗憾岔路" in report and all(x not in report for x in ("127.0.0.1", "小橘", "阿蓝")), report
    for page in everyone:
        problems = await page.js("problems")
        assert not problems, problems
    print("通过  盲盒开盒前四个窗口都看不到塞了什么，最后两边都拿到票根，战报里没有名字和地址")


def trust_local(app):
    """只在临时副本里把本机片源记成信任，不弹确认。"""
    conf = Path(app.config).parent / "app/portable_config/script-opts/yiqikan.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    old = conf.read_text(encoding="utf8") if conf.exists() else ""
    conf.write_text("\n".join(x for x in old.splitlines() if not x.startswith("trusted_domains")) + "\ntrusted_domains=127.0.0.1\n", encoding="utf8")


async def run(tmp):
    boot = peers.boot
    stream = Stream(Path(os.environ.get("YQK_CHECK_VIDEO") or peers.SRC / "packaging/deps/SyncCheck.mkv").read_bytes())
    stream.resume.set()
    server = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % server.sockets[0].getsockname()[1]

    async def prepare(app):
        trust_local(app)
        return await boot(app)

    async def walk(*pages):
        try:
            await verify(*pages, origin)
        except AssertionError:
            for page in pages:
                print("现场", await page.js(SCENE))
            raise

    async with server:
        with patch.object(peers, "boot", prepare), patch.object(peers, "verify", walk):
            await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-metro-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
