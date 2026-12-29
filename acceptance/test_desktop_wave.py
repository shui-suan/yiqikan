"""普通窗、全屏共享激光笔 / 现场配音 / 缓冲等待。两个独立桌面包、两个 mpv、同包独立服。

同 test_desktop_together.py 的隔离运行环境。YQK_SHOTS 可选留图，
YQK_WAVE_CLIP 可换用两份相同的本地测试影片（无声、时长不少于 30 秒）。
仅向临时 WebView 投递键鼠事件，不移动桌面鼠标，不使用剪贴板。
"""
import asyncio
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from time import monotonic
from unittest.mock import patch

import test_hall_peers as peers
import test_room_stall as stall
from test_desktop_dual import action, rig
from test_desktop_hall import MOVE, keep, layer, picture, point, press, steady
from test_desktop_metro import trust_local
from test_desktop_url import wake_controls

LASER = "document.querySelector('canvas.yqk-laser')"
DUB = "document.querySelector('#yqk-dub [data-dub-line]')"
WAIT = "room.auto_wait?.waiting?.includes('阿蓝')"


async def mpv(page, key):
    pipe = peers.player_pipe(page)
    try:
        await pipe.connect(timeout=3)
        assert await pipe.get("pid") == rig.pid_of(page.mpv_window())
        return await pipe.get(key)
    finally:
        pipe.close()


async def ordinary(page):
    await page.until("q('#yqk-shell').classList.contains('hall-room')", 5)
    overlay = await layer(page)
    await page.js("q('#yqk-btn-hall').click()")
    await page.until("!!q('[data-hall-view=off]')", 3)
    await page.js("q('[data-hall-view=off]').click()")
    await page.js("q('#yqk-tools [data-action=close]')?.click()")
    await page.until("q('#yqk-tools').hidden && !q('#yqk-shell').classList.contains('hall-room')", 5)
    await steady(page)
    return overlay


async def bounds(page):
    # 直接问真实 mpv；不拿界面刚算好的投影作期望值。
    d = await mpv(page, "osd-dimensions")
    x, y, w, h = picture(page)[1]
    assert abs(w - d["w"]) <= 2 and abs(h - d["h"]) <= 2, (w, h, d)
    return [x + d["ml"], y + d["mt"], w - d["ml"] - d["mr"], h - d["mt"] - d["mb"]]


async def draw(source, target, layer1, layer2):
    initial = [picture(p)[1] for p in (source, target)]
    a, b = await bounds(source), await bounds(target)
    print("实测窗口和有效画面", initial, a, b)
    assert abs(initial[0][2]/initial[0][3] - initial[1][2]/initial[1][3]) > .1
    await press(source, "q")
    try:
        await source.until("q('#yqk-shell').classList.contains('laser-pen')", 3)
        # 真实鼠标可能在任意位置，排除宿主进跟踪模式时回报的首个快照；
        # 此后只向测试视频原生窗口投递 WM_MOUSEMOVE，不挪动系统指针。
        await asyncio.sleep(.16)
        view, (x, y, w, h) = picture(source)
        if a[1] > y + 6 or a[0] > x + 6:
            point(view, MOVE, 3, 3)
            await asyncio.sleep(.15)
            await target.js("wave.laser=[]")
            point(view, MOVE, 3, 3)
            await asyncio.sleep(.15)
            assert not await target.js("wave.laser.some(m=>m.op==='move')")
        else:
            await target.js("wave.laser=[]")
        # 一笔圈出测试片里的灯塔，轨迹在真实视频坐标系内。
        for i in range(49):
            t = i * math.pi / 22 - .4
            point(view, MOVE, a[0] - x + a[2] * (.394 + .098 * math.cos(t)),
                  a[1] - y + a[3] * (.291 + .118 * math.sin(t)))
            await asyncio.sleep(.014)
        await target.until("wave.laser.filter(m=>m.op==='move').length>=4", 2)
        data = await target.js("wave.laser.filter(m=>m.op==='move').flatMap(m=>m.pts)")
        assert len(data) >= 8
        for u, v in data:
            assert abs(((u-.394)/.098)**2 + ((v-.291)/.118)**2 - 1) < .13, (u, v)
        for plane in (layer1, layer2):
            await plane.until(f"{LASER}?.dataset.pens==='1' && !{LASER}.hidden", 1)
        # 另一端画布的四个实际像素点均应在对应的椭圆上。
        await layer2.until("""(([x,y,w,h])=>{
          const c=document.querySelector('canvas.yqk-laser'), ctx=c.getContext('2d'), r=c.getBoundingClientRect();
          const lit=(u,v)=>{
            const px=((x+u*w)/devicePixelRatio-r.x)*c.width/r.width;
            const py=((y+v*h)/devicePixelRatio-r.y)*c.height/r.height;
            return ctx.getImageData(px-12,py-12,25,25).data.some((v,i)=>i%%4===3&&v>5);
          };
          return lit(.394,.173)&&lit(.394,.409)&&lit(.296,.291)&&lit(.492,.291);
        })(%s)""" % json.dumps(b), 1)
        keep(target, "激光-全屏收到")
        keep(source, "激光-普通窗画圈")
        assert [picture(p)[1] for p in (source, target)] == initial
        print("PASS 不同比例普通窗→全屏，黑边无笔迹，服务端点数", len(data), "对端四个方向像素齐全，原生画面未移动")
    finally:
        await press(source, "q", "keyup")
    await target.until("wave.laser.at(-1)?.op==='end'", 2)
    for plane in (layer1, layer2):
        await plane.until(f"{LASER}.hidden", 2)
    await source.until("!q('#yqk-shell').classList.contains('laser-pen')", 2)
    print("PASS 松开 Q 双端清空笔迹并归还交互")

    # 全屏端反向画一笔，按住不动时旧线淡出，笔尖留在最后的落点。
    await press(target, "q")
    try:
        await target.until("q('#yqk-shell').classList.contains('laser-pen')", 2)
        view, (x, y, _, _) = picture(target)
        await asyncio.sleep(.12)
        for i in range(10):
            point(view, MOVE, b[0]-x + b[2]*(.3+.05*i), b[1]-y + b[3]*.55)
            await asyncio.sleep(.025)
        await layer1.until(f"!{LASER}.hidden", 1)
        test = """(([x,y,w,h])=>{
          const c=document.querySelector('canvas.yqk-laser'), ctx=c.getContext('2d'), r=c.getBoundingClientRect();
          return [.45,.75].map(u=>{
            const px=((x+u*w)/devicePixelRatio-r.x)*c.width/r.width;
            const py=((y+.55*h)/devicePixelRatio-r.y)*c.height/r.height;
            return ctx.getImageData(px-5,py-5,11,11).data.some((v,i)=>i%%4===3&&v>5);
          }).join();
        })(%s)""" % json.dumps(a)
        await layer1.until(test + "==='true,true'", 1)
        await layer1.until(test + "==='false,true'", 3)
    finally:
        await press(target, "q", "keyup")
    await layer1.until(f"{LASER}.hidden", 2)
    print("PASS 全屏端反向绘制，旧线淡出且笔尖保留，松手即灭")


async def dub(host, player, guest, viewer, layer1, layer2):
    async def line(text):
        await host.js("{q('#yqk-chat-input').value=%s;q('#yqk-chat-form').requestSubmit()}"
                      % json.dumps("/dub " + text))

    await wake_controls(viewer)
    start = monotonic()
    await line("船长快看，灯塔替我们把太阳点亮了！")
    for page in (layer1, layer2):
        await page.until(f"{DUB}?.offsetWidth && {DUB}.textContent.includes('灯塔替我们')", 2)
    await asyncio.sleep(.35)
    await wake_controls(viewer)
    await asyncio.sleep(.25)
    positions = [await layer2.js(f"{DUB}.getBoundingClientRect().bottom"),
                 await viewer.js("q('#yqk-deck').getBoundingClientRect().top")]
    assert positions[0] <= positions[1] + 1, positions
    keep(viewer, "配音-播控避让")
    keep(player, "配音-普通窗")
    await layer2.until(f"!{DUB}?.offsetWidth", 5)
    elapsed = monotonic() - start
    assert 2.5 <= elapsed < 5, elapsed
    await action(guest, "dub-toggle")
    await asyncio.sleep(.5)
    await line("今天的船票去哪里领？")
    await viewer.until("wave.dub.length===2", 3)
    await layer1.until(f"{DUB}?.offsetWidth && {DUB}.textContent.includes('船票')", 2)
    await asyncio.sleep(.3)
    assert not await layer2.js(f"!!{DUB}?.offsetWidth")
    await action(guest, "dub-toggle")
    print(f"PASS /dub 约 {elapsed:.2f}s 自退，底边/播控顶 {positions}，客人本地关闭时仍有投递但不显示")



async def stalled(host, player, viewer, clip, manual):
    stream = stall.Stream(clip)
    async with await asyncio.start_server(stream.serve, "127.0.0.1", 0) as server:
        url = "http://127.0.0.1:%d/%s.mkv" % (server.sockets[0].getsockname()[1], "manual" if manual else "auto")
        try:
            previous = await host.js("room.current.id")
            await host.js("hallCall('add',%s)" % json.dumps(dict(input=url, title="海上放映会", play=True)))
            for page in (player, viewer):
                await page.until("room.current?.id!==%s && !room.loading && last.ready && Math.abs(last.dur-40)<1"
                                 % json.dumps(previous), 10)
            await player.js("hallRequest('control.play',{scope:'room'})")
            await asyncio.wait_for(stream.blocked.wait(), 10)
            await viewer.until("last.pos>.5 && last.buffering", 12)
            start = monotonic()
            assert await mpv(viewer, "paused-for-cache")
            assert not await mpv(player, "paused-for-cache")
            await asyncio.sleep(.65)
            assert await host.js("!room.playback.paused"), "短暂抖动不应立即暂停"
            for page in (player, viewer):
                await page.until(WAIT + " && room.playback.paused && last.paused", 8)
                await page.until("!!q('#yqk-autowait')?.offsetWidth", 2)
            wait = monotonic() - start
            assert await mpv(player, "pause") and not stream.resume.is_set()
            await asyncio.sleep(.35)
            if manual:
                await action(player, "autowait-resume")
                await host.until("!room.playback.paused && !room.auto_wait.waiting.length", 3)
                assert not stream.resume.is_set(), "手动接管不需要等慢端解冻"
                await asyncio.sleep(.65)
            else:
                keep(player, "等缓冲-房主")
                keep(viewer, "等缓冲-成员")
            stream.resume.set()
            for page in (player, viewer):
                await page.until("""!room.auto_wait.waiting.length && !room.playback.paused && !last.paused
                    && !last.buffering && !q('#yqk-autowait')?.offsetWidth""", 8)
            before = await peers.positions(player, viewer)
            await asyncio.sleep(1.8)
            after = await peers.positions(player, viewer)
            assert min(y-x for x, y in zip(before, after)) > .5, (before, after)
            assert abs(after[1] - after[0]) < .4, after
            print("PASS 真实客端停流 %.2fs 触发，%s，双 mpv 续播位置" % (wait, "房主接管" if manual else "解冻自动复播"), after)
        finally:
            stream.resume.set()


async def verify(tmp, host, player, guest, viewer):
    for page in (player, viewer):
        await page.js("""window.wave={laser:[],dub:[]};
            chrome.webview.addEventListener('message',({data:m})=>{
              if(m.type==='plugin.event' && ['room.dub','room.laser'].includes(m.payload.name))
                wave[m.payload.name.slice(5)].push(m.payload.data);
            })""")
        await page.until("room.laser && room.dub && room.auto_wait?.enabled===false", 3)
    overlay1, overlay2 = await asyncio.gather(ordinary(player), ordinary(viewer))
    k = await player.js("devicePixelRatio")
    rig.user_resize(player.hwnd, round(690*k), round(720*k))
    await action(viewer, "ctrl-fullscreen")
    await viewer.until("hostState.fullscreen", 4)
    # 避免全屏完全遮住另一个绘图窗口，宿主会为了省电暂停其透明层。
    assert rig.pid_of(player.hwnd) == player.proc.pid
    assert rig.u.SetWindowPos(player.hwnd, wintypes.HWND(-1), 1, 1, 0, 0, 0x11)
    await asyncio.gather(steady(player), steady(viewer))
    await asyncio.sleep(.8)
    assert rig.u.SetWindowPos(player.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x13)
    await draw(player, viewer, overlay1, overlay2)
    await dub(host, player, guest, viewer, overlay1, overlay2)
    assert rig.u.SetWindowPos(player.hwnd, wintypes.HWND(-2), 0, 0, 0, 0, 0x13)
    await action(viewer, "ctrl-fullscreen")
    await viewer.until("hostState.fullscreen===false", 4)
    assert not await guest.js("!!q('[data-act=autowait-toggle]')?.offsetWidth")
    await action(host, "autowait-toggle")
    await viewer.until("room.auto_wait?.enabled", 4)
    with patch.object(stall, "MPV", str(Path(host.config).parent / "app/mpv.exe")):
        clip = await asyncio.to_thread(stall.make_clip, Path(tmp))
    for manual in (False, True):
        await stalled(host, player, viewer, clip, manual)
    await action(host, "autowait-toggle")
    await viewer.until("!room.auto_wait?.enabled", 4)
    for page in (host, player, guest, viewer):
        assert await page.js("problems.length===0")
    print("PASS 房主可开关、成员只读、四窗无脚本异常")


async def run(tmp):
    boot = peers.boot
    clients = []

    async def prepare(app):
        trust_local(app)
        folder = Path(app.config).parent
        if os.environ.get("YQK_WAVE_CLIP"):
            fixture = folder / "media/暮色灯塔.mkv"
            assert fixture.resolve().is_relative_to(Path(tmp).resolve()) and not fixture.exists()
            shutil.copyfile(os.environ["YQK_WAVE_CLIP"], fixture)
            if not clients:
                app.args = [str(fixture)]
        with (folder / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
            f.write("\nnetwork-timeout=30\nuser-agent=%s\n" % ("guest" if clients else "host"))
        clients.append(app)
        return await boot(app)

    async def exercise(*pages):
        try:
            await verify(tmp, *pages)
        except (AssertionError, TimeoutError):
            for p in pages:
                print("现场", await p.js("""[room.auto_wait,room.playback?.paused,room.members?.map(m=>m.activity),
                    !!room.laser,!!room.dub,last.video_rect,last.ready,last.pos,last.dur,last.paused,last.buffering,
                    !!hostState.fullscreen,window.wave?.laser?.length,window.wave?.dub?.length,problems.length]"""))
            raise

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", exercise):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-wave-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
