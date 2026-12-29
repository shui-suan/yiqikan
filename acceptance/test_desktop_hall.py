"""解压 YQK_RELEASES 的双窗口包，在随包测试片上验证放映厅的透明层。

只看测试窗口自己的画面，输入只发给测试网页和测试窗口，不移动真实鼠标。
想自己看一眼合成后的样子，可以把 YQK_SHOTS 设成一个文件夹。
"""
import asyncio
import copy
from ctypes import wintypes
import json
import os
from pathlib import Path
import tempfile
import urllib.request

from test_desktop_dual import check_panel_handle, docked, fit, pages, released, rig
from test_desktop_market import open_market
from test_desktop_room import action
from test_desktop_upgrade import call
from test_desktop_preview import check_region, hover, move, cleared

URL = "https://ui.yiqikan.example/hall.html"
MOVE, RIGHT_DOWN, RIGHT_UP = 0x0200, 0x0204, 0x0205


def tabs(app):
    with urllib.request.urlopen("http://127.0.0.1:%d/json" % app.port, timeout=2) as f:
        return [t for t in json.load(f) if t["url"] == URL]


async def layer(app):
    for _ in range(80):
        found = tabs(app)
        if found:
            break
        await asyncio.sleep(.05)
    else:
        raise AssertionError("透明层没有打开")
    page = copy.copy(app)
    page.session = (await app.cdp.send("Target.attachToTarget", {"targetId": found[0]["id"], "flatten": True}))["sessionId"]
    await page.until("!!document.querySelector('.hall:not(.off)')", 5)
    return page


async def ear(panel, player, hall):
    """侧边拉耳伸出来又缩回去，墙上的洞也要跟着收，不能留一块黑。两层是两张网页，在舞台那张上看。"""
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await player.until("(w=>w>0&&w<26)(q('#yqk-side-ear').getBoundingClientRect().width)", 4)
    spot = await player.js("(()=>{const e=q('#yqk-side-ear').getBoundingClientRect(),s=q('#yqk-stage').getBoundingClientRect();return [e.left-s.left-8,e.top+e.height/2-s.top]})()")
    solid = """(()=>{const c=document.querySelector('.hall-back'),k=c.width/parseFloat(c.style.width);
        return c.getContext('2d').getImageData(Math.round(%f*k),Math.round(%f*k),1,1).data[3]>200})()""" % tuple(spot)
    await hall.until(solid, 4)
    await player.js("q('#yqk-side-ear').focus({focusVisible:true})")
    await player.until("q('#yqk-side-ear').offsetWidth>60", 4)
    await hall.until("!" + solid, 4)
    await player.js("document.activeElement.blur()")
    await player.until("q('#yqk-side-ear').offsetWidth<26", 4)
    await hall.until(solid, 2)
    print("通过  侧边拉耳伸出来再缩回去，幕布跟着补上，不留黑块")

    # 鼠标横跨两个 WebView。面板的收放键在顶栏，不能再跟拉耳挤在一起。
    await docked(panel, player, "right")
    await open_market(panel, "features")
    await check_panel_handle(panel, True)
    await move(player, 100, 120)
    side = "q('#yqk-side-ear')"
    dock = "q('#yqk-dock-ear')"
    x, y = await player.js(f"(r=>[r.right-5,r.top+r.height/2])({side}.getBoundingClientRect())")
    u, v = await panel.js(f"(r=>[r.left+4,r.top+r.height/2])({dock}.getBoundingClientRect())")
    await move(player, x, y)
    await player.until(f"{side}.matches(':hover') && {side}.offsetWidth>60", 3)
    await hall.until("!" + solid, 2)
    await move(player, x + 12, y)
    await move(panel, u, v)
    await player.until(f"!{side}.matches(':hover') && {side}.offsetWidth<26", 3)
    await panel.until(f"{dock}.matches(':hover') && {dock}.offsetWidth===26", 3)
    await hall.until(solid, 2)
    await move(panel, u + 158, v)
    await panel.until(f"!{dock}.matches(':hover') && {dock}.offsetWidth===26", 3)
    assert await hall.js(solid), "从侧边栏移到插件市场后幕布留黑"
    await action(panel, "drawer-close")
    print("通过  鼠标从放映窗跨到插件市场顶栏按钮，再移开，幕布完整且接缝只有一个把手")


async def narrow_wall(panel, player, hall):
    """木牌展开到原生银幕内时，只能有一份按钮，收起后须把视频区域还给 mpv。"""
    k = await player.js("devicePixelRatio")
    rig.user_resize(player.hwnd, round(786*k), round(642*k))
    await player.until("innerWidth <= 800 && q('#yqk-shell').classList.contains('hall-room')", 4)
    await docked(panel, player, "right")
    await steady(player, layer_page=hall)
    await check_panel_handle(panel, True)
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    e = "q('#yqk-side-ear')"
    await player.until(f"!!{e}.offsetWidth", 3)
    x, y = await player.js(f"(r=>[r.right-4,r.top+r.height/2])({e}.getBoundingClientRect())")
    for i in range(3):
        await move(player, x, y)
        await player.until(f"{e}.matches(':hover') && {e}.offsetWidth>80", 3)
        # 旧版在展开途中收到一次布局通知，就会在木牌上再画原生灰色箭头。
        await player.js("q('#yqk-shell').dispatchEvent(new Event('yqk-layout',{bubbles:true}))")
        overlap, px, py = await player.js(f"""(() => {{
            const a={e}.getBoundingClientRect(), b=q('#video-slot').getBoundingClientRect();
            return [b.right-a.left, b.width-8, a.top+a.height/2-b.top];
        }})()""")
        assert overlap > 10, overlap
        point = (round(px*k), round(py*k))
        await check_region(player, point, cut=True)
        await asyncio.sleep(.2)
        assert not rig.floats(player.hwnd), "木牌被重复绘制成原生悬浮按钮"
        assert await player.js(f"!{e}.title && {e}.getAttribute('aria-label')==='收起侧边栏'")
        if i == 0:
            keep(player, "窄幕单拉耳")
        await move(player, 100, 100)
        await player.until(f"{e}.offsetWidth < 26", 3)
        await check_region(player, point, cut=False)
    print("通过  窄幕连续三次拉耳展开无原生重影，移开后原生银幕复原")

    # 固定上下栏后，底栏仍是零高，但顶栏会把舞台向下推。
    # 靠拉耳的锁牌下角曾被盖住，直接在这个位置锁定和解锁。
    await press(player, "w")
    await player.until("q('#yqk-shell').matches('.hall-room.show-locks:not(.cinema)')", 4)
    lock = "q('#yqk-btn-lock-right')"
    x, y, gap = await player.js(f"""(() => {{
        const r={lock}.getBoundingClientRect(), a={e}.getBoundingClientRect();
        return [r.right-1, Math.floor(r.bottom)-1, a.top-r.bottom];
    }})()""")
    assert gap >= 12, gap
    await move(player, x, y)
    for state in ("true", "false"):
        for event in ("mousePressed", "mouseReleased"):
            await player.cdp.send("Input.dispatchMouseEvent", dict(type=event, x=x, y=y, button="left", clickCount=1),
                                  session=player.session)
        await player.until(f"{lock}.getAttribute('aria-pressed')==='{state}' && hostState.panel_visible", 3)
    await player.until(f"!!{e}.offsetWidth", 3)
    print("通过  后排固定栏，锁牌下角可原地上锁解锁，侧栏保持展开")


async def play_with_cat(player, hall):
    """按住 Q 移到座位上：红点逗团子，停在头上变成手，按住左键揉。座位在网页上，用页面事件移动。"""
    await player.js("""window.told=[];window.heads=[];window.line=new BroadcastChannel('yqk.hall');
        line.onmessage=({data:m})=>{if(m.t==='spots')heads=m.list;else if(['lure','rub','act'].includes(m.t))told.push(m)};
        window.dot=(dx,dy,type='pointermove',more={})=>{const s=heads.find(h=>h.name==='团子'),r=q('#yqk-stage').getBoundingClientRect(),u=s.r/16;
            (type==='pointermove'?window:q('#yqk-stage')).dispatchEvent(new PointerEvent(type,{bubbles:true,clientX:r.left+s.x+dx*u,clientY:r.top+s.y+dy*u,pointerId:1,...more}))}""")
    # 位置不变时舞台不重复报，换一次座位让它再报一遍
    await press(player, "h")
    await asyncio.sleep(.7)
    await press(player, "h")
    await player.until("heads.some(h=>h.name==='团子')", 5)
    await asyncio.sleep(3.6)                                # 团子刚才跟着打 call，等它坐下
    # 同一帧按 Q 并移到团子身旁。晚到的宿主初始坐标不能覆盖新落点。
    await player.js("""document.dispatchEvent(new KeyboardEvent('keydown',{key:'q',bubbles:true}));dot(17,0)""")
    await player.until("told.some(m=>m.t==='lure'&&m.on&&!m.over)", 3)
    red = """(()=>{const c=document.querySelector('.hall-air');if(c.hidden)return false;
        const d=c.getContext('2d').getImageData(0,Math.round(c.height*.6),c.width,Math.round(c.height*.4)).data;let n=0;
        for(let i=0;i<d.length;i+=4)if(d[i]>235&&d[i+1]<95&&d[i+2]<95&&d[i+3]>230)n++;return n>6})()"""
    try:
        await hall.until(red, 4)
        await player.until("told.filter(m=>m.t==='lure').at(-1)?.on === true", 2)
    except AssertionError:
        print("红点时序", await player.js("told.slice(-6)"))
        raise
    for i in range(5 if os.environ.get("YQK_SHOTS") else 0):       # 扑的那一下很快，多拍几张
        await asyncio.sleep(.13)
        keep(player, "逗猫%d" % (i + 1))
    await player.js("dot(0,-9)")
    await player.until("told.filter(m=>m.t==='lure').at(-1).over==='团子'", 3)
    await hall.until("!" + red, 3)
    await asyncio.sleep(.5)
    keep(player, "变成手")
    await player.js("dot(0,-4,'pointerdown',{button:0,buttons:1})")
    await player.until("told.some(m=>m.t==='act'&&m.a==='pat'&&m.to==='团子') && q('#yqk-shell').classList.contains('hall-rub')", 3)
    for dx in (8, -8, 8, -6):
        await player.js("dot(%d,-4)" % dx)
        await asyncio.sleep(.12)
    assert await player.js("told.some(m=>m.t==='rub'&&m.x!=null)")
    keep(player, "揉头")
    await player.js("window.dispatchEvent(new PointerEvent('pointerup',{button:0,pointerId:1}))")
    await player.until("!q('#yqk-shell').classList.contains('hall-rub')", 3)
    await press(player, "q", "keyup")
    await player.until("told.at(-1).t==='lure' && !told.at(-1).on || !q('#yqk-shell').classList.contains('hall-pen')", 3)
    await player.js("line.close()")
    print("通过  按着 Q 移到座位上，红点逗团子，停在头上变成手，按住左键揉，松开全收")


async def press(player, key, kind="keydown"):
    await player.js("document.dispatchEvent(new KeyboardEvent(%s,{key:%s,bubbles:true}))" % (json.dumps(kind), json.dumps(key)))


def picture(player):
    """承载画面的控件，和它在窗口客户区里的位置。"""
    view, r, at = rig.u.GetParent(player.mpv_window()), wintypes.RECT(), wintypes.POINT(0, 0)
    rig.u.GetWindowRect(wintypes.HWND(view), rig.ctypes.byref(r))
    rig.u.ClientToScreen(wintypes.HWND(player.hwnd), rig.ctypes.byref(at))
    return view, (r.left - at.x, r.top - at.y, r.right - r.left, r.bottom - r.top)


def point(view, message, x, y, keys=0):
    rig.u.PostMessageW(wintypes.HWND(view), message, keys, (int(y) << 16) | int(x))


async def steady(player, was=None, layer_page=None):
    """等画面离开原来的样子 was，再等它停稳。"""
    before = None
    for _ in range(60):
        now = picture(player)[1]
        if now == before and now != was:
            # 换座位的过渡画在透明层。网页先缩小，原生画面可能几帧后才抵达。
            moving = layer_page and await layer_page.js("!!document.querySelector('.hall-fly')")
            if not moving:
                await fit(player)
                if picture(player)[1] == now:
                    return now
        before = now
        await asyncio.sleep(.12)
    raise AssertionError("画面没有换到新位置 %s" % (before,))


def keep(player, name):
    if os.environ.get("YQK_SHOTS"):
        Path(os.environ["YQK_SHOTS"]).mkdir(parents=True, exist_ok=True)
        player.shot().save(str(Path(os.environ["YQK_SHOTS"]) / (name + ".png")))


async def check_floor(player, hall, original):
    """底部的播放牌、时间和真实预览都必须穿透独立的透明舞台。"""
    _, point = await hover(player, .72)
    assert picture(player)[1] == original, "预览改变了银幕尺寸"
    locations = await player.js("""['#yqk-btn-toggle','#yqk-btn-fs','#yqk-seek','.yqk-seek-tip img'].map(s => {
        const r=q(s).getBoundingClientRect();
        if (!r.width || !r.height) throw Error(s);
        return [r.left+r.width*.5, r.top+r.height*.5];
    })""")
    # 不能只看元素可见性。蒙在它上方的三层画布也要同时透明。
    await hall.until("""(() => {
        const pts = %s;
        return [...document.querySelectorAll('.hall-back,.hall-row,.hall-air')].every(c => {
            const b = c.getBoundingClientRect();
            if (!b.width || !b.height) return true;
            return pts.every(([x,y]) => x < b.left || x >= b.right || y < b.top || y >= b.bottom ||
                c.getContext('2d').getImageData((x-b.left)*c.width/b.width,(y-b.top)*c.height/b.height,1,1).data[3] === 0);
        });
    })()""" % json.dumps(locations), 3)
    keep(player, "地面胶片")
    await move(player, 100, 110)
    await cleared(player, point)
    await player.until("q('#yqk-shell').matches('.cinema.idle')", 5)
    assert picture(player)[1] == original, "收起灯带改变了银幕尺寸"
    print("通过  真实预览、两侧播控与地面灯带穿透舞台，收起时银幕保持不动")


async def exercise(panel):
    player = await pages(panel)
    await player.until("last.ready && !last.paused && last.pos > 0", 9)
    full = await steady(player)
    # The real compositor deliberately sleeps when every Hall.InSight sample
    # is covered. Only raise this temporary player and never give it focus.
    x, y, width, height = rig.client(player.hwnd)
    if not any(rig.u.GetAncestor(rig.u.WindowFromPoint(wintypes.POINT(
            x + width * i // 12, y + height * j // 8)), 2) == player.hwnd
            for i in range(1, 12, 2) for j in range(1, 8, 2)):
        assert rig.pid_of(player.hwnd) == player.proc.pid
        assert rig.u.SetWindowPos(player.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x13)  # no activate, move or resize
        print("测试放映窗被完全遮挡，临时置顶以唤醒放映厅")
    assert not tabs(player), "自己看时不该打开透明层"
    size = await player.js("[innerWidth * devicePixelRatio, innerHeight * devicePixelRatio]")

    await press(player, "h")
    hall = await layer(player)
    await hall.until("!document.hidden", 4)
    small = await steady(player, full, hall)
    await asyncio.sleep(.6)
    assert small[2] < full[2] and small[3] < full[3] - 60, (full, small)
    shape = (await call(player, "window.state"))["aspect"]
    assert shape > .2 and abs(small[2] / small[3] - shape) < .02, ("银幕和影片形状不一样", small, shape)
    assert await hall.js("[innerWidth * devicePixelRatio, innerHeight * devicePixelRatio]") == size, "两张网页的坐标对不上"
    x, y, w, h = small
    under = y + h + 6
    # 原生画面和透明网页分别提交图层。等两次连续合成都有影片和座位，
    # 不把几何稳定当成 PrintWindow 已经拿到了两层内容。
    consecutive = 0
    for attempt in range(30):
        shot = player.shot()
        film = shot.colors(x + 20, y + 20, w - 40, h - 40)
        seat = shot.colors(x + w // 3, under, w // 3, int(size[1]) - under - 4, 3)
        consecutive = consecutive + 1 if film > 12 and seat > 40 else 0
        if consecutive == 2:
            break
        await asyncio.sleep(.1)
    else:
        raise AssertionError(("银幕与观众席未同时稳定显示", film, seat, small, size))
    print("通过  连续两帧同时显示影片和观众席，采样次数", attempt + 1)
    keep(player, "坐后排")
    await check_floor(player, hall, small)
    print("通过  按 H 坐进放映厅，银幕、座位和小人合在同一扇窗口里")

    for _ in range(20):                                     # 页面自己正在取色时，宿主不接第二次
        light = await call(player, "window.light")
        if light:
            break
        await asyncio.sleep(.1)
    light = light["rgb"]
    assert len(light) == 180 and max(light) - min(light) > 60 and all(0 <= v <= 255 for v in light), light[:12]
    print("通过  银幕的颜色取自正在播放的画面")

    await press(player, "1")
    await hall.until("!document.querySelector('.hall-air').hidden", 3)
    view, _ = picture(player)
    middle = w // 2, h // 2
    point(view, RIGHT_DOWN, *middle, keys=2)
    await hall.until("!!document.querySelector('.hall-wheel.in')", 3)
    for i in range(1, 10):
        point(view, MOVE, middle[0] + 10 * i, middle[1], keys=2)
        await asyncio.sleep(.02)
    await hall.until("document.querySelector('.hall-wheel b').textContent === '打 call'", 3)
    await asyncio.sleep(.1)
    keep(player, "轮盘")
    point(view, RIGHT_UP, middle[0] + 90, middle[1])
    await hall.until("!document.querySelector('.hall-wheel.in') && document.querySelector('.hall-wheel').dataset.pick === '2'", 3)
    print("通过  数字键和画面上的右键轮盘都能做动作")

    await press(player, "q")
    await asyncio.sleep(.1)
    for i in range(24):
        point(view, MOVE, w * (.25 + i * .02), h * (.3 + .1 * (i % 5) / 5))
        await asyncio.sleep(.015)
    # 团子可能还在打 call，不能把画布上任意一粒彩屑当成激光。查最后一个落点的笔尖。
    tip = """(() => {
        const c = document.querySelector('.hall-air');
        if (c.hidden) return false;
        const r = c.getBoundingClientRect(), px = (%d / devicePixelRatio - r.left) * c.width / r.width,
          py = (%d / devicePixelRatio - r.top) * c.height / r.height,
          pixels = c.getContext('2d').getImageData(Math.round(px)-3, Math.round(py)-3, 7, 7).data;
        for (let i = 0; i < pixels.length; i += 4)
          if (pixels[i] > 200 && pixels[i+1] > 200 && pixels[i+2] > 200 && pixels[i+3] > 180) return true;
        return false;
    })()""" % (x + int(w * .71), y + int(h * .36))
    await hall.until(tip, 3)
    keep(player, "激光")
    await asyncio.sleep(1.35)
    assert await hall.js(tip), "按着 Q 没动，笔尖消失了"
    await press(player, "q", "keyup")
    await hall.until("!" + tip, 4)
    print("通过  按住 Q 出激光，松开就灭")
    await ear(panel, player, hall)
    await play_with_cat(player, hall)

    await press(player, "h")
    assert await steady(player, small, hall) == full, "贴近看时画面没有铺满"
    await player.js("document.getElementById('yqk-btn-hall').click()")
    await player.until("!!document.querySelector('[data-hall-view=off]')", 3)
    await player.js("document.querySelector('[data-hall-view=off]').click()")
    await hall.until("document.hidden", 4)
    # 后面的窄幕几何检查只测拉耳，关掉同样会占据右侧画面的座位选择器。
    await player.js("q('#yqk-tools [data-action=close]')?.click()")
    await player.until("q('#yqk-tools').hidden", 3)
    assert await steady(player) == full
    await press(player, "h")
    await hall.until("!document.hidden && !!document.querySelector('.hall:not(.off)')", 4)
    assert await steady(player, full, hall) == small, "再次打开时银幕的位置变了"
    rig.u.ShowWindow(wintypes.HWND(player.hwnd), 7)          # 最小化，不去激活别的窗口
    await hall.until("document.hidden", 4)
    rig.u.ShowWindow(wintypes.HWND(player.hwnd), 4)
    await hall.until("!document.hidden", 4)
    await narrow_wall(panel, player, hall)
    assert "hall:" not in player.log(), "透明层报过错"
    print("通过  换座位、关掉、再打开，最小化时透明层跟着休息")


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
    with tempfile.TemporaryDirectory(prefix="yqk-hall-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[0]))
