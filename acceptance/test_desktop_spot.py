"""两套双窗 + 两份 mpv + 同包独立服。实播检查打光、站台海报和临时选片顺序。

节目只用包内测试片的三个测试副本。要验证三张不同封面时，可用 YQK_SPOT_CLIPS
指定仅放公开样片的验收目录，里面的 0.mkv 到 2.mkv 须有 12 秒以上。
选片操作都发到临时 WebView2，不动系统键鼠和剪贴板。
"""
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_dual import action, call, click, drag
from test_desktop_metro import mouse, press, says, shot

NAMES = ("雾海来信", "灯塔以南", "银河夜车")
OPEN = "[data-act=spot-open]"
CURRENT = "[room.current.id,last.entry]"
VIEW = "!q('#yqk-spot').hidden && q('#yqk-spot').dataset.view==="
ROWS = "films.map(f=>f.id)"


def media(app):
    return Path(app.config).parent / "media"


def fixtures(app):
    # 临时副本只含测试片。允许两边看见这三部的片名，不能因此看到对方的本机画面。
    folder = media(app)
    conf = folder.parent / "app/portable_config/script-opts/yiqikan.conf"
    lines = conf.read_text(encoding="utf8").splitlines()
    conf.write_text("\n".join(s for s in lines if not s.startswith("filename_privacy"))
                    + "\nfilename_privacy=raw\n", encoding="utf8")
    other = os.environ.get("YQK_SPOT_CLIPS")
    for i, name in enumerate(NAMES):
        source = Path(other) / f"{i}.mkv" if other else folder / "SyncCheck.mkv"
        shutil.copyfile(source, folder / (name + ".mkv"))


async def card(page, number):
    where = "q('.sl-read [data-id=\"%d\"]')" % number
    return await page.until(
        f"((r)=>r?.width>30 && [r.x+r.width/2,r.y+r.height/2,r.width,r.height])({where}?.getBoundingClientRect())", 5)


async def pick(page, n):
    x, y, *_ = await card(page, n)
    await mouse(page, "mousePressed", x, y, buttons=1)
    await mouse(page, "mouseReleased", x, y)


async def trace(page, n):
    x, y, w, h = await card(page, n)
    # 从卡片上方起笔，轻画心形，停在卡片外面。拖动不应被当成点选。
    for i in range(45):
        t = i * 2 * math.pi / 44
        dx = math.sin(t) ** 3
        dy = (13 * math.cos(t) - 5 * math.cos(2*t) - 2 * math.cos(3*t) - math.cos(4*t)) / 16
        xx, yy = x + w * (.35 + .27 * dx), y - h * (.23 + .21 * dy)
        await mouse(page, "mouseMoved" if i else "mousePressed", xx, yy, buttons=1)
        await asyncio.sleep(.014)
    await mouse(page, "mouseReleased", xx, yy)
    await mouse(page, "mouseMoved", x, y + h * .61, buttons=0)


async def watch(page):
    # 仅记录本测试的画面回包种类、编号与事件。不给 UI 注入封面或改投票状态。
    await page.js("""window.films=[];window.art={};window.signals=[];
        chrome.webview.addEventListener('message',({data:m})=>{
            if(m.type==='plugin.event'&&m.payload.name==='playlist_updated')films=m.payload.data.items;
            if(m.type==='plugin.event'&&m.payload.name==='spotlight_signal')signals.push(m.payload.data);
            if(m.ok && m.data?.room_item_id && 'image' in m.data){
                const img=m.data.image;
                art[m.data.room_item_id]=img===null?'none':img.startsWith('data:image/jpeg;base64,')?img.length:'bad';
            }
        })""")


async def setup(host, player, guest, viewer):
    for page in (host, player, guest, viewer):
        await watch(page)
    await host.js("hallCall('look',{look:{kind:'cat',hue:28}})")
    await guest.js("hallCall('look',{look:{kind:'mochi',hue:220}})")
    await action(player, "ctrl-toggle")
    for p in (player, viewer):
        await p.until("room.playback?.paused && last.paused", 6)
    paths = [str(media(host) / (name + ".mkv")) for name in NAMES]
    await drag(host, {"items": [], "files": paths}, "room")
    for p in (host, player, guest, viewer):
        await p.until("films.length===4 && room.spotlight?.phase==='idle'", 8)
    assert not await guest.js("!!q('[data-act=spot-open]')?.offsetWidth")
    order = await host.js(ROWS)
    assert order == await guest.js(ROWS)
    assert await host.js("films.slice(1).every(f=>f.mine && f.kind==='file')")
    print("通过  房主暂停后一次拖入三部真实影片，两个客户端四窗收到相同房间片单")
    return order


async def posters(host, player, ids):
    # 房主排线预览只展示本机封面，合上后保持片单原序。
    await click(host, "[data-act=metro-open]")
    await says(player, text="今晚专线")
    await player.until(f"{json.dumps(ids)}.every(id=>art[id]>200)", 8)
    assert await player.js("!q('#yqk-metro').hidden && q('#yqk-spot').hidden")
    await shot(player, "专线-三张本机封面")
    await press(player, "night")
    await shot(player, "专线-夜间真封面")
    await press(player, "close")
    await player.until("q('#yqk-metro').hidden && room.coop.phase==='idle'", 4)
    print("通过  站台卡按需读取本机视频帧，房主预览不发车")


async def scheduled(host, player, viewer, next_id):
    # 正在播放时只预约，不开场遮住影片。片尾才打光，接着顺播的那部仍在第一格。
    await player.until("last.ready && !room.loading && !room.playback.ended", 12)
    if await player.js("room.playback.paused"):
        await call(player, "control.play", scope="room")
    await player.until("!last.paused && last.pos>.4", 6)
    await click(host, OPEN)
    await host.until("!!q('[data-act=spot-open].on')", 4)
    assert await player.js("room.spotlight.phase==='idle' && q('#yqk-spot').hidden")
    await call(player, "control.seek", pos=await player.js("last.dur") - 2.3, mode="absolute")
    for p in (player, viewer):
        await p.until(VIEW + "'open' && room.playback.ended", 10)
        assert await p.js("room.spotlight.ids[0]") == next_id
    await pick(player, 1)
    await pick(viewer, 1)
    for p in (player, viewer):
        await p.until("room.current.id===%d && last.ready && !last.paused && last.pos>.2" % next_id, 16)
    print("通过  播放中只预约，片尾两边同时开灯，首张保留顺播项，全票定案后直接播放")


async def start(host, player, viewer, ids):
    await host.until("!!q('[data-act=spot-open]')?.offsetWidth", 6)
    await click(host, OPEN)
    for p in (player, viewer):
        await p.until(VIEW + "'open' && q('.sl-read').childElementCount===3", 6)
        assert (await p.js("room.spotlight.ids")) == ids
        assert await p.js("q('#yqk-metro').hidden")
    await player.until(f"{json.dumps(ids)}.every(id=>art[id]>200)", 5)
    await viewer.until(f"{json.dumps(ids)}.every(id=>art[id]==='none')", 5)
    assert not await viewer.js("!!q('[data-act=spot-resolve]')")
    for p in (player, viewer):
        await p.js("q('#yqk-toast [data-act=toast-dismiss]')?.click()")
    await asyncio.sleep(.6)


async def verify(host, player, guest, viewer):
    pages = (host, player, guest, viewer)
    order = await setup(*pages)
    ids = order[1:]
    before = [await p.js(CURRENT) for p in (player, viewer)]
    await start(host, player, viewer, ids)
    for p in (player, viewer):
        renderer = await p.js("""(() => {const c = q('.sl-light');
            if (c.getContext('webgl2')) return 'WebGL2';
            if (c.getContext('2d')) return 'Canvas 2D';
        })()""")
        assert renderer
        print("打光渲染方式", renderer)
    print("通过  三张本机封面由 mpv 抽取。另一台即使存在同名视频，也只收到空封面")
    await trace(viewer, 3)
    await player.until("signals.filter(s=>s.op==='stroke').length>1 && signals.some(s=>s.op==='cursor')", 3)
    assert not await player.js("room.spotlight.votes.some(Boolean)")
    await pick(player, 1)
    await pick(viewer, 3)
    await player.until("room.spotlight.votes.join()==='1,0,1'", 3)
    await shot(player, "打光-光绘与本机封面", .6)
    await click(player, "[data-act=spot-resolve]")
    for page in (player, viewer):
        await page.until(VIEW + "'draw'", 4)
    result = await player.js("room.spotlight.result")
    assert result == await viewer.js("room.spotlight.result")
    assert result["weights"] == [1, 0, 1] and result["winner"] in (1, 3) and result["duration_ms"] == 1800
    await shot(player, "打光-按票数抽签", .9)
    for page in (player, viewer):
        await page.until(VIEW + "'win' && !!q('.sl-end.on')", 7)
        assert await page.js("room.spotlight.pending") == ids[result["winner"] - 1]
    assert [await p.js(CURRENT) for p in (player, viewer)] == before
    await click(player, "#yqk-spot [data-act=spot-cancel]")
    for page in pages:
        await page.until("room.spotlight.phase==='idle' && q('#yqk-spot').hidden", 8)
        assert await page.js(ROWS) == order
    print("通过  光绘和光标传到对端，分票抽签两边同一份 1800 ms 结果，撤销不换片、不改队列")

    await posters(host, player, ids)
    await start(host, player, viewer, ids)
    await pick(player, 2)
    await viewer.until("room.spotlight.votes.join()==='0,1,0'", 3)
    # 只有邀请出现，对方亲自点跟过去前不会改他的票。
    other = await viewer.js("room.spotlight.me")
    await player.js("hallCall('spotlight',{op:'pull',round:room.spotlight.round,target:%d})" % other)
    await viewer.until("!!q('[data-act=spot-join]')?.offsetWidth", 3)
    assert not await viewer.js("room.spotlight.picked")
    await shot(viewer, "打光-受邀与无图回退", 1.6)
    await click(viewer, "[data-act=spot-join]")
    await player.until(VIEW + "'win'", 3)
    await shot(player, "打光-合束", .39)
    for page in (player, viewer):
        await page.until(VIEW + "'win' && !!q('.sl-end.on')", 6)
        assert await page.js("room.spotlight.result.duration_ms===0 && room.spotlight.pending===%d" % ids[1])
        assert "所有的光" in await page.js("q('.sl-end').innerText")
    await shot(player, "打光-合束定案", .15)
    await click(player, "[data-act=spot-now]")
    for page in (player, viewer):
        await page.until("room.current.id===%d && last.ready && !last.paused && last.pos>.2" % ids[1], 15)
        assert await page.js(ROWS) == order
    await call(player, "control.seek", pos=await player.js("last.dur") - 1.2, mode="absolute")
    await player.until("room.playback?.ended || room.current.id===%d" % ids[0], 8)
    if await player.js("room.playback.ended"):
        await player.js("hallCall('next',{})")
    for page in pages:
        await page.until("room.current.id===%d" % ids[0], 12)
        assert await page.js(ROWS) == order
    print("通过  拉人要本人接受、全票自动合束，插播片双端实际播放，片尾接回下一部，片单顺序不变")
    await scheduled(host, player, viewer, ids[2])
    for page in pages:
        assert await page.js(ROWS) == order
        assert not await page.js("problems"), await page.js("problems")


async def run(tmp):
    boot = peers.boot

    async def prepare(app):
        fixtures(app)
        player = await boot(app)
        await player.js("localStorage.setItem('yqk.show.sound','off')")
        return player

    async def walk(*pages):
        try:
            await verify(*pages)
        except AssertionError:
            for page in pages:
                print("现场", await page.js("""[room.spotlight?.phase,room.spotlight?.votes,room.current?.id,
                      q('#yqk-spot')?.dataset.view,art,problems,q('#yqk-toast')?.innerText]"""))
            raise

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", walk):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-spot-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
