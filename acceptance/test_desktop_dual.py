"""正式双窗页面。解压到临时目录，通过测试页面事件投放，无需桌面键鼠。"""
import asyncio
import copy
import ctypes
from ctypes import wintypes
import json
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from test_desktop_browse import drag
from test_desktop_room import action, click, connection, fit, released, rig


async def call(panel, command, **args):
    expr = """([type,payload])=>new Promise((resolve,reject)=>{
        const id='upgrade-'+Math.random(), handler=({data:r})=>{
            if(r.id!==id) return;
            chrome.webview.removeEventListener('message',handler);
            clearTimeout(timeout);
            if(r.ok===false || r.error) reject(new Error(type+':'+(r.error?.code||'failed')));
            else resolve(r.data);
        };
        const timeout=setTimeout(()=>reject(new Error(type+' timed out')),9000);
        chrome.webview.addEventListener('message',handler);
        chrome.webview.postMessage({id,type,payload});
    })"""
    return await panel.js("(" + expr + ")(" + json.dumps([command, args]) + ")")


async def waiting_clock(guest):
    # room_updated is edge-triggered. The last pushed position can remain at
    # zero indefinitely while everyone is watching normally. Verify the event
    # AND read the guest's current server-backed clock through the real bridge.
    await guest.until("room.waiting && room.playback && !room.playback.paused", 8)
    selection = await guest.js("[room.room_session, room.current.id]")
    while True:
        plugins = (await call(guest, "plugin.list"))["plugins"]
        state = next(p["ui"] for p in plugins if p["plugin_id"] == "sync")
        assert [state["room_session"], state["current"]["id"]] == selection
        assert state["waiting"] and not state["playback"]["paused"]
        if state["playback"]["pos"] > .3:
            print("waiting guest clock", state["playback"]["pos"], "last event", await guest.js("room.playback.pos"))
            return
        await asyncio.sleep(.1)


def seen_rect(hwnd):
    # Compare visible edges, excluding invisible resize borders.
    rect = wintypes.RECT()
    assert ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)) == 0
    return rect.left, rect.top, rect.right, rect.bottom


def is_cover(hwnd):
    # Drawer.Cover() also creates an owned form, but destroys it after the slide.
    return bool(rig.u.GetWindowLongW(wintypes.HWND(hwnd), -20) & 0x200000)  # WS_EX_NOREDIRECTIONBITMAP


async def pages(app):
    for _ in range(70):
        with urllib.request.urlopen("http://127.0.0.1:%d/json" % app.port, timeout=2) as f:
            tabs = {parse_qs(urlsplit(t["url"]).query).get("role", [""])[0]: t
                    for t in json.load(f) if t["type"] == "page"
                    and t["url"].startswith("https://ui.yiqikan.example/")}
        if "panel" in tabs and "player" in tabs:
            break
        await asyncio.sleep(.1)
    else:
        raise AssertionError("放映页和面板页未同时启动")
    forms = [h for h in rig.windows() if rig.pid_of(h) == app.proc.pid
             and rig.class_of(h).startswith("WindowsForms")]
    player = copy.copy(app)
    player.hwnd = next(h for h in forms if rig.u.GetWindow(h, 4) in forms and not is_cover(h))
    app.hwnd = rig.u.GetWindow(player.hwnd, 4)
    for page, role in ((app, "panel"), (player, "player")):
        session = await app.cdp.send("Target.attachToTarget", {"targetId": tabs[role]["id"], "flatten": True})
        page.session = session["sessionId"]
        await page.until("!!document.querySelector('.yqk-shell.role-%s')" % role, 15)
        await page.js("""window.q=s=>document.querySelector(s);window.last={};window.room={};window.personal=[];
            window.hostState={};
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='window.state')hostState=m.payload;
                if(m.type==='playback.updated')last=m.payload;
                if(m.type==='queue.updated')personal=m.payload.items;
                if(m.type==='plugin.event' && m.payload.name==='room_updated')room=m.payload.data;
            })""")
    return player


async def check_panel_handle(panel, expanded):
    """双开时面板按钮在标题栏，收起后移回接缝。两处都须可见、可点。"""
    await panel.until("""(() => {
        const e=q('#yqk-dock-ear'), b=e.getBoundingClientRect(), head=q('#yqk-header').getBoundingClientRect();
        const hit=(x,y)=>document.elementFromPoint(x,y)?.closest('button');
        if (e.getAttribute('aria-expanded') !== '%s' || hit(b.x+b.width/2,b.y+b.height/2) !== e) return false;
        if (e.getAttribute('aria-expanded') === 'false')
            return b.width===16 && b.height===64 && (b.left===0 || b.right===innerWidth);
        const x=e.dataset.side==='left'? 6: innerWidth-6;
        return b.width>=24 && b.height>=24 && b.top>=head.top && b.bottom<=head.bottom &&
            hit(x,innerHeight/2)!==e && getComputedStyle(e).color !== 'rgba(0, 0, 0, 0)';
    })()""" % str(expanded).lower(), 4)


async def tucked(player):
    """放映窗滑回面板后面约 0.2 秒，之后必须真正隐藏，不能只是隐身。"""
    for _ in range(50):
        if not rig.u.IsWindowVisible(player.hwnd):
            return
        await asyncio.sleep(.05)
    raise AssertionError("放映窗没有收起")


async def docked(panel, player, side):
    for _ in range(65):
        p, v = seen_rect(panel.hwnd), seen_rect(player.hwnd)
        gap = p[0]-v[2] if side == "right" else v[0]-p[2]
        if (rig.u.IsWindowVisible(player.hwnd) and abs(gap) <= 1 and abs(p[1]-v[1]) <= 1
                and abs(p[3]-v[3]) <= 1):
            return
        await asyncio.sleep(.1)
    raise AssertionError((side, p, v))


def covers(player):
    """过渡用的替身窗口。它是唯一不带底图的窗体。"""
    pid = rig.pid_of(player.hwnd)
    return [h for h in rig.windows() if rig.pid_of(h) == pid and rig.class_of(h).startswith("WindowsForms")
            and is_cover(h)]


def slide_state(player):
    """过渡中的样子：(真窗口隐身了没有, 替身窗口有几个)。"""
    value = ctypes.c_int()
    assert ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(player.hwnd), 14, ctypes.byref(value), 4) == 0            # DWMWA_CLOAKED
    return bool(value.value), len(covers(player))


async def still(player):
    """等过渡放完：真窗口不再隐身，替身已经收走。"""
    for _ in range(50):
        if slide_state(player) == (False, 0):
            return
        await asyncio.sleep(.02)
    raise AssertionError(("过渡没有收尾", slide_state(player)))


async def slide(panel, player):
    """展开、收起有过渡，影片照常播放；中途反悔或连点都要停在最后一次的结果上。"""
    toggle = "q('#yqk-dock-ear').click()"
    await still(player)
    size = seen_rect(player.hwnd)
    animated = wintypes.BOOL()
    rig.u.SystemParametersInfoW(0x1042, 0, ctypes.byref(animated), 0)
    pos = await panel.js("last.pos")
    for clicks, wait in ((2, 9), (6, 5)):               # 收到一半又展开；连点六下
        moving = set()
        for i in range(clicks):
            await panel.js(toggle)
            for _ in range(wait):
                moving.add(slide_state(player))
                await asyncio.sleep(.01)
        assert not animated.value or (True, 1) in moving, moving
        await docked(panel, player, "right")
        await player.until("hostState.player_visible", 3)
        await still(player)
        assert seen_rect(player.hwnd) == size
    await panel.js(toggle)
    await tucked(player)
    await still(player)
    await panel.js(toggle)
    await docked(panel, player, "right")
    await still(player)
    assert seen_rect(player.hwnd) == size
    await panel.until("!last.paused && last.pos>%.3f" % (pos + .8), 3)
    print("通过  放映窗滑出、滑回时影片照常播放，中途反悔和连点后位置大小不变，没有残留窗口")


async def same_place(panel, player):
    """展开时面板给放映窗让位，收起后回到原处；展开后用户自己挪过，就留在新地方。"""
    toggle = "q('#yqk-dock-ear').click()"
    place = lambda page, x, y: rig.u.SetWindowPos(wintypes.HWND(page.hwnd), None, x, y, 0, 0, 0x15)
    first, animated = seen_rect(panel.hwnd), wintypes.BOOL()
    rig.u.SystemParametersInfoW(0x1042, 0, ctypes.byref(animated), 0)

    async def flip(shown):
        """切换一次，返回过渡中替身的尺寸和面板走过的横坐标。"""
        await panel.js(toggle)
        sizes, path = set(), []
        for _ in range(25):
            if slide_state(player)[0]:
                for h in covers(player):
                    r = wintypes.RECT()
                    if rig.u.IsWindowVisible(wintypes.HWND(h)) and rig.u.GetWindowRect(wintypes.HWND(h), ctypes.byref(r)):
                        sizes.add((r.right - r.left, r.bottom - r.top))
            path.append(seen_rect(panel.hwnd)[0])
            await asyncio.sleep(.01)
        await (docked(panel, player, "right") if shown else tucked(player))
        await still(player)
        return sizes, path

    await flip(False)
    place(panel, 120, 400)
    home = seen_rect(panel.hwnd)
    for _ in range(2):                                  # 来回两次也不会越挪越远
        sizes, path = await flip(True)
        v, away = seen_rect(player.hwnd), seen_rect(panel.hwnd)
        if animated.value:
            assert (v[2] - v[0], v[3] - v[1]) in sizes and len(sizes) <= 2, ("替身没有盖住放映窗", sizes, v)
            assert len(set(path)) > 4, ("面板是跳过去的", path)
        assert away[0] > home[0]
        sizes, path = await flip(False)
        assert seen_rect(panel.hwnd) == home, (home, seen_rect(panel.hwnd))
        assert not animated.value or len(set(path)) > 4, ("面板是跳回去的", path)
    await flip(True)
    r = wintypes.RECT()
    rig.u.GetWindowRect(wintypes.HWND(player.hwnd), ctypes.byref(r))
    place(player, r.left + 40, r.top - 60)              # 贴在一起时，拖放映窗就是挪整组
    await docked(panel, player, "right")
    moved = seen_rect(panel.hwnd)
    await flip(False)
    assert seen_rect(panel.hwnd)[:2] == moved[:2] != home[:2], (moved, seen_rect(panel.hwnd), home)
    place(panel, *first[:2])
    await flip(True)
    print("通过  展开时面板平滑让位，收起后回到原处；用户自己挪过就留在新位置")


async def explode(panel, player):
    """向测试窗口发送中键消息，检查持续播放、全屏返回和跨窗切换。"""
    view, place = rig.u.GetParent(player.mpv_window()), await fit(player)
    assert view and rig.pid_of(view) == panel.proc.pid

    async def middle():
        for msg, flag in ((0x207, 0x10), (0x208, 0)):       # WM_MBUTTONDOWN / UP
            assert rig.u.PostMessageW(wintypes.HWND(view), msg, flag, 500 | (260 << 16))
        await player.until("!!q('.yqk-boom.ready')", 5)

    pos = await player.js("last.pos")
    await middle()
    assert await player.js("q('.boom-card.here').dataset.screen==='player' && document.querySelectorAll('.boom-tile').length>7")
    region = wintypes.RECT()
    assert rig.u.GetWindowRgnBox(wintypes.HWND(view), ctypes.byref(region)) == 1        # 视频窗口整块让开，露出散件
    assert await player.js("q('#yqk-shell').inert")
    await player.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    await player.until("!q('.yqk-boom') && !q('#yqk-shell').inert", 3)
    assert await fit(player) == place
    await panel.until("!last.paused && last.pos>%.3f" % (pos + .8), 3)
    async def key(name):
        await player.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:%s,bubbles:true,cancelable:true}))"
                        % json.dumps(name))

    await key("F11")
    await player.until("hostState.fullscreen", 3)
    await middle()
    await key("Escape")
    await player.until("!q('.yqk-boom') && !q('#yqk-shell').inert", 3)
    assert await player.js("hostState.fullscreen"), "Esc 收起拆解卡片时不应同时退出全屏"
    await key("Escape")
    await player.until("hostState.fullscreen===false", 3)
    await docked(panel, player, "right")
    assert await fit(player) == place
    print("通过  全屏拆解时第一次 Esc 收起卡片，第二次退出全屏并保持原位置")
    await toggle_panel(panel, player, False)
    await middle()
    await player.js("q('.boom-card[data-screen=settings]').click()")
    await panel.until("hostState.panel_visible && !!q('#yqk-drawer [data-act=pref-dock]')?.offsetWidth", 4)
    await player.until("!q('.yqk-boom')", 3)
    await docked(panel, player, "right")
    assert await fit(player) == place and not await player.js("q('#yqk-drawer').offsetWidth")
    await action(panel, "drawer-close")
    await panel.js("q('#yqk-dock-ear').click()")
    await tucked(player)
    await panel.js("q('.panel-grip').dispatchEvent(new MouseEvent('auxclick',{button:1,bubbles:true,cancelable:true,clientX:90,clientY:200}))")
    await panel.until("!!q('.yqk-boom.ready')", 5)
    await panel.js("q('.boom-card[data-screen=player]').click()")
    await docked(panel, player, "right")
    await panel.until("!q('.yqk-boom')", 3)
    await still(player)
    assert await fit(player) == place
    print("通过  中键拆开时影片照常播放，拼回后画面不变；两扇窗口可以互相切到对方的界面")


WAKE = "chrome.webview.dispatchEvent(new MessageEvent('message',{data:{event:true,type:'window.pointer',payload:{active:true}}}))"


async def chrome(panel, player):
    """上下栏不动鼠标就收起，画面不缩放；锁和拉耳是贴在画面上的平滑按钮；功能页开在面板里。"""
    view, place = rig.u.GetParent(player.mpv_window()), await fit(player)
    shell = "q('#yqk-shell').classList.contains('%s')"

    async def floats(count):
        for _ in range(60):
            found = rig.floats(player.hwnd)
            if len(found) == count:
                return found
            await asyncio.sleep(.05)
        raise AssertionError(("悬浮按钮数量不对", count, rig.floats(player.hwnd)))

    async def bars(shown):
        for _ in range(80):
            if (rig.region(view) != 0) == shown:
                return
            await asyncio.sleep(.05)
        raise AssertionError(("上下栏没有" + ("露出" if shown else "收起"), rig.region(view)))

    async def level(ear):
        """接缝只有放映窗侧的拉耳，面板不跟着放映窗换成影院排版。"""
        await check_panel_handle(panel, True)
        _, top, _, height = rig.client(player.hwnd)
        assert abs(top + height / 2 - (ear[2] + ear[4] / 2)) <= 1, ("放映窗拉耳没有居中", top, height, ear)
        assert await panel.js("""(() => {
          const head = q('#yqk-header').getBoundingClientRect(), main = q('#yqk-main').getBoundingClientRect();
          return !q('#yqk-shell').classList.contains('cinema') && head.bottom <= main.top + 1;
        })()"""), "面板的顶栏盖住了内容"

    client = rig.client(player.hwnd)
    assert place[1] == 0 and place[3] == client[3], ("画面没有铺满放映窗", place, client)
    await player.js(WAKE)
    await bars(True)
    left, lock, ear = await floats(3)
    assert lock[2] + lock[4] <= ear[2] + 20 and left[2] == lock[2], ("锁和拉耳挤在一起了", left, lock, ear)
    assert abs(ear[1] + ear[3] - client[0] - client[2]) <= 1, ("拉耳没有贴边", ear, client)
    await level(ear)
    await player.until(shell % "idle", 6)
    await bars(False)
    await floats(0)
    assert await fit(player) == place
    await player.js(WAKE)
    await bars(True)
    rig.press_float((await floats(3))[1])
    await player.until(shell % "locked", 3)
    await bars(False)
    rig.press_float((await floats(2))[0], "left")
    await player.until("!" + shell % "locked", 3)
    await bars(True)
    rig.press_float((await floats(3))[2])
    await player.until("hostState.panel_visible===false", 4)
    for _ in range(50):
        if not rig.u.IsWindowVisible(panel.hwnd):
            break
        await asyncio.sleep(.02)
    await player.js(WAKE)
    rig.press_float((await floats(3))[2])
    await player.until("hostState.panel_visible===true", 4)
    await docked(panel, player, "right")
    await player.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    await asyncio.sleep(.2)
    assert await player.js("hostState.wide") and await fit(player) == place, "Esc 不该改掉自动收起"
    print("通过  上下栏不动鼠标就收起，画面大小不变；画面上的锁和拉耳直接可点，互不重叠")

    await click(player, "#yqk-btn-wide")
    await player.until("hostState.wide===false && !" + shell % "cinema", 3)
    fixed = await fit(player)
    assert fixed[1] > 0 and fixed[3] < place[3], fixed
    layout = json.loads((Path(player.data) / "window.json").read_text("utf-8"))
    assert layout["bars"] == "fixed"
    await level((await floats(3))[2])
    await click(player, "#yqk-btn-wide")
    await player.until("hostState.wide===true && " + shell % "cinema", 3)
    assert await fit(player) == place
    print("通过  可以固定上下栏，选择记在本机，改回自动收起后画面回到原样")

    await click(player, "#yqk-deck [data-act=drawer-open]")
    await panel.until("!!q('#yqk-drawer [data-act=pick-file-play]')?.offsetWidth", 4)
    assert await player.js("!q('#yqk-side').offsetWidth && q('#yqk-drawer').hidden")
    await check_panel_handle(panel, True)
    await panel.until("""(() => {       // 功能页占满面板
      const form = q('#yqk-drawer').getBoundingClientRect();
      return Math.round(form.left) === 0 && Math.round(form.width) === innerWidth;
    })()""", 2)
    await action(panel, "drawer-close")
    print("通过  放映窗里打开功能页时直接开在旁边的面板，不再重复一份")


async def toggle_panel(panel, player, visible):
    """从放映页操作真实按钮，同时核对两个页面和系统窗口。"""
    selector = "#yqk-side-ear[data-act=toggle-fold][data-float]"
    assert await player.js("!q('#yqk-header [data-act=toggle-fold]') && !q('#yqk-header [data-act=drawer-plugins]')")
    await click(player, selector)
    for page in (player, panel):
        await page.until("hostState.player_visible && hostState.panel_visible===%s" % json.dumps(visible), 5)
    assert rig.u.IsWindowVisible(player.hwnd)
    for _ in range(50):                 # 侧栏滑进、滑出约 0.2 秒
        if bool(rig.u.IsWindowVisible(panel.hwnd)) == visible:
            break
        await asyncio.sleep(.02)
    assert bool(rig.u.IsWindowVisible(panel.hwnd)) == visible
    await player.until("q('%s')?.getAttribute('aria-expanded')==='%s'" % (selector, json.dumps(visible)), 4)
    assert await player.js("!!q('%s')?.offsetWidth && !q('#yqk-side').offsetWidth" % selector)


async def empty_player(panel, player):
    await panel.until("!!q('#yqk-dock-ear')?.offsetWidth && !!q('.panel-pick')?.offsetWidth", 8)
    # WM_CLOSE first announces the hidden state and then tells the page to
    # reset its layout. Wait for both before testing the next click.
    await panel.js("""window.playerClosed=false;chrome.webview.addEventListener('message',({data:m})=>{
        if(m.type==='window.player_closed') playerClosed=true;
    })""")
    for native_close in (False, True, False):
        await click(panel, "#yqk-dock-ear")
        await docked(panel, player, "right")
        await check_panel_handle(panel, True)
        await player.until("!!q('#video-slot .is-idle [data-act=pick-file-play]')?.offsetWidth", 5)
        assert await player.js("!last.dur && !q('#yqk-deck').offsetWidth")
        if native_close:
            rig.u.PostMessageW(player.hwnd, 0x0010, 0, 0)
            await panel.until("playerClosed", 5)
        else:
            await click(panel, "#yqk-dock-ear")
        await panel.until("q('#yqk-dock-ear').getAttribute('aria-expanded')==='false'", 5)
        await tucked(player)
        await check_panel_handle(panel, False)
        assert rig.u.IsWindowVisible(panel.hwnd)
    print("通过  空闲时可反复用侧边箭头展开、收起，关闭空放映窗后仍可重开")


async def trash_drop(panel, current):
    removed = await panel.js("""(()=>{
        const row=Array.from(document.querySelectorAll('#yqk-landing [data-drag-scope=personal]'))
            .find(el=>el.offsetWidth && (el.dataset.rowId===last.item_id)===%s);
        const dt=new DataTransfer();
        row.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt}));
        const bin=q('#yqk-landing .yqk-trash-btn[data-scope=personal]'),r=bin.getBoundingClientRect();
        const init={bubbles:true,cancelable:true,dataTransfer:dt,clientX:r.left+r.width/2,clientY:r.top+r.height/2};
        const hit=document.elementFromPoint(init.clientX,init.clientY);
        hit.dispatchEvent(new DragEvent('dragover',init));
        if(!bin.classList.contains('is-over'))throw Error('未高亮垃圾桶');
        hit.dispatchEvent(new DragEvent('drop',init));
        return row.dataset.rowId;
    })()""" % json.dumps(current))
    present = """Array.from(document.querySelectorAll('#yqk-landing [data-drag-scope=personal]'))
        .some(el=>el.dataset.rowId===%s)""" % json.dumps(removed)
    await panel.until("!!q('[data-act=undo-trash]')?.offsetWidth && !" + present, 4)
    return removed, present


async def drag_to_player(panel, player, clip):
    """Replay the actual dragstart payload in the other WebView, without controlling the mouse."""
    other = clip.with_name("second.mkv")
    shutil.copyfile(clip, other)
    await drag(panel, {"items": [], "files": [str(other)]}, "queue")
    await panel.until("""Array.from(document.querySelectorAll('#yqk-landing [data-drag-scope=personal]'))
        .some(el=>el.offsetWidth && el.dataset.rowId!==last.item_id)""", 5)
    original = await panel.js("last.item_id")
    other_id, present = await trash_drop(panel, False)
    assert other.is_file() and await panel.js("!last.paused") and await panel.js("last.item_id") == original
    await action(panel, "undo-trash")
    await panel.until(present, 4)
    print("通过  非当前条目拖到垃圾桶不打断播放，原文件保留，可撤销")
    removed, present = await trash_drop(panel, True)
    assert removed == original and clip.is_file()
    stopped = "last.paused && !last.entry && !last.item_id && !last.ready && !last.dur && !last.loading"
    for page in (panel, player):
        await page.until(stopped, 5)
    await action(panel, "undo-trash")
    await panel.until(present, 4)
    for page in (panel, player):
        assert await page.js(stopped)
    print("通过  个人当前条目移入回收站后两页停播，不跳下一部，撤销只恢复记录")
    payload = await panel.js("""(()=>{
        const row=Array.from(document.querySelectorAll('#yqk-landing [data-drag-scope=personal]'))
            .find(el=>el.dataset.rowId===%s);
        const dt=new DataTransfer();
        row.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt}));
        const data=dt.getData('application/x-yiqikan-item');
        row.dispatchEvent(new DragEvent('dragend',{bubbles:true,dataTransfer:dt}));
        return data;
    })()""" % json.dumps(other_id))
    item = json.loads(payload)
    assert set(item) == {"id", "scope"} and item["scope"] == "queue"
    await panel.until("personal.some(it=>it.id===%s && it.played===false)" % json.dumps(item["id"]), 4)
    await player.js("""(()=>{
        const slot=q('#video-slot'),r=slot.getBoundingClientRect();
        const dt=new DataTransfer();
        dt.setData('application/x-yiqikan-item',%s);
        const init={bubbles:true,cancelable:true,dataTransfer:dt,clientX:r.left+r.width*.75,clientY:r.top+r.height*.4};
        for(const type of ['dragover','drop'])slot.dispatchEvent(new DragEvent(type,init));
    })()""" % json.dumps(payload))
    for page in (panel, player):
        await page.until("last.ready && last.item_id===%s && !last.paused" % json.dumps(item["id"]), 7)
        await page.until("personal.some(it=>it.id===last.item_id && it.played===true)", 4)
    print("通过  个人片单入队未播放，真正开播后放映窗和面板都收到已播放标记")
    print("通过  跨页回放片单拖动载荷，落在视频右半区也能开播，两页切换到同一条目")
    return other


async def local_subtitle(host, player, guest, viewer):
    before = await fit(player)
    initial = await player.js("last.pos")
    sub = Path(host.config).parent / "绝不能共享的字幕.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:29,000\nSubtitle for host only\n", encoding="utf-8-sig")
    for app in [host, player, guest, viewer]:
        # Only a local reply to the owner's track chooser may show the basename.
        # A path, room event or any occurrence on the other client still fails.
        await app.js("""window.leaked=false;chrome.webview.addEventListener('message',({data:m})=>{
          const safe = %s && m.id && !m.type && Array.isArray(m.data?.tracks)
            ? (k,v)=>k==='local_title' && v==='绝不能共享的字幕.srt' ? null : v
            : undefined;
          if(JSON.stringify(m,safe).includes('绝不能共享的字幕')) leaked=true;
        })""" % json.dumps(app is player))
    await drag(host, {"items": [], "files": [str(sub)]}, "room")
    await host.until("document.body.innerText.includes('已加载本地字幕')", 5)
    await click(player, "#yqk-btn-sub")
    await click(player, "#yqk-tools [data-action=subtitles]")
    await player.until("q('#subtitle-list [data-track]')?.getAttribute('aria-pressed')==='true'")
    assert await player.js("q('#subtitle-list [data-track]').textContent.includes('绝不能共享的字幕.srt')")
    await click(player, '#subtitle-list [data-shift="0.1"]')
    await player.until("q('#subtitle-list')?.dataset.delay==='0.1'")
    await click(player, "#subtitle-list [data-action=subtitle-toggle]")
    await player.until("q('#subtitle-list [data-action=subtitle-toggle]')?.textContent==='已隐藏'")
    await click(player, "#subtitle-list [data-action=subtitle-toggle]")
    await player.until("q('#subtitle-list [data-action=subtitle-toggle]')?.textContent==='已显示'")
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.3)
        player.shot().save(Path(os.environ["YQK_SHOTS"]) / "sub-controls.png")
    await click(player, "#yqk-tools [data-action=close]")
    await click(viewer, "#yqk-btn-sub")
    await click(viewer, "#yqk-tools [data-action=subtitles]")
    await viewer.until("!!q('#subtitle-list [data-action=subtitle-open]')")
    assert not await viewer.js("!!q('#subtitle-list [data-track]')")
    await click(viewer, "#yqk-tools [data-action=close]")
    for page in [host, player, guest, viewer]:
        assert await page.js("!leaked && room.connected && !room.private && !last.paused")
    # A quick toggle can complete between two playback.updated snapshots.
    await player.until("last.ready && !last.paused && last.pos>%.3f" % initial, 2)
    assert await fit(player) == before
    print("通过  拖入房间落点的字幕仅本机加载，调节延迟及显隐不改变同看或画面尺寸")


async def chat(host, guest):
    async def post(message):
        await host.js("""{q('#yqk-chat-input').value=%s;q('#yqk-chat-form').requestSubmit()}""" %
                      json.dumps(message))
        await host.until("q('#yqk-chat-input').value===''", 3)
        await guest.until("q('#yqk-messages .yqk-msg:last-child .yqk-msg-text')?.textContent===%s" %
                          json.dumps(message), 4)

    for number in range(10):
        await post("聊天回归 %d · 中文和表情 🙂" % number)
    await guest.js("""{
        const box=q('#yqk-messages');box.scrollTop=0;
        window.firstChat=q('#yqk-messages .yqk-msg-text');
        getSelection().selectAllChildren(firstChat);
    }""")
    await post("我看到了 <b>这行字</b>")
    await guest.until("!!q('[data-act=chat-latest]')?.offsetWidth", 4)
    assert await guest.js(r"""firstChat.isConnected && getSelection().toString()===firstChat.textContent &&
        !q('#yqk-messages b') && q('#yqk-messages').scrollTop===0 &&
        /^\d\d:\d\d$/.test(q('#yqk-messages .yqk-msg-sender span').textContent)""")
    await action(guest, "chat-latest")
    assert await guest.js("""!q('[data-act=chat-latest]').offsetWidth &&
        q('#yqk-chat-input').value==='草稿保留'""")
    print("通过  真实聊天追加、时间、转义、选择文字、回到最新和保留输入草稿")


async def together(host, player, guest, settings):
    rig.HOST = guest.host_dir
    guest.settings["windows"] = "dual"
    guest.args = []
    await guest.start()
    try:
        viewer = await pages(guest)
        await action(player, "ctrl-toggle")
        await host.until("last.paused")
        await action(host, "drawer-create")
        await click(host, "#yqk-drawer [name=network][value=server] + span")
        await host.js("""{const f=q('#yqk-form-create');
            for(const [key,value] of Object.entries(%s))f.elements[key].value=value;
            q('#yqk-create-room').value='独立窗口测试';q('#yqk-create-nick').value='甲';
            f.requestSubmit()}""" % json.dumps(settings))
        await host.until("!!q('#yqk-drawer .yqk-invite-box span')", 15)
        invite = await host.js("q('#yqk-drawer .yqk-invite-box span').textContent")
        await action(host, "drawer-close")
        await action(guest, "drawer-join")
        await guest.js("""{q('#yqk-join-nick').value='乙';q('#yqk-join-invite').value=%s;
            q('#yqk-form-join').requestSubmit()}""" % json.dumps(invite))
        for app in (host, player, guest, viewer):
            await app.until("room.connected && room.members.length===2", 12)
        await guest.js("q('#yqk-chat-input').value='草稿保留'")
        await chat(host, guest)
        await action(host, "drawer-share-current")
        await action(host, "share-now")
        await guest.until("room.waiting && !!q('#yqk-stage-banner.waiting [data-act=room-back]')?.offsetWidth", 8)
        # This is the first selection in a new room. The playlist arrives
        # before its clock, and the previous local video is still ready.
        # A toggle carrying revision zero is correctly rejected by the server.
        await player.until("room.current && !room.private && !room.loading && last.ready && room.playback?.rev>0", 8)
        if await player.js("room.playback.paused"):
            await action(player, "ctrl-toggle")
        await asyncio.wait_for(waiting_clock(guest), timeout=8)
        await player.until("!last.paused && last.pos>0.5")
        assert not rig.u.IsWindowVisible(viewer.hwnd)
        assert await guest.js("!last.dur && q('#yqk-chat-input').value==='草稿保留'")
        await action(guest, "room-back")
        await viewer.until("last.ready && !last.paused && last.dur>20 && last.pos>0", 10)
        await docked(guest, viewer, "right")
        await fit(viewer)
        assert await guest.js("q('#yqk-chat-input').value==='草稿保留'")
        print("通过  两套双窗客户端同房，朋友开片时只显示面板，主动加入才展开，聊天草稿保留")
        await local_subtitle(host, player, guest, viewer)
        await toggle_panel(guest, viewer, False)
        await toggle_panel(guest, viewer, True)
        await docked(guest, viewer, "right")
        assert await guest.js("room.connected && !room.private && !last.paused && q('#yqk-chat-input').value==='草稿保留'")
        await toggle_panel(guest, viewer, False)
        pos = await player.js("last.pos")
        rig.u.PostMessageW(viewer.hwnd, 0x0010, 0, 0)
        await guest.until("room.private && last.paused && !!q('#yqk-landing [data-act=go-player]')?.offsetWidth", 5)
        await player.until("!last.paused && !room.playback.paused && last.pos>%.3f" % (pos + .6), 5)
        await tucked(viewer)
        assert rig.u.IsWindowVisible(guest.hwnd)
        await guest.until("hostState.panel_visible && !hostState.player_visible", 5)
        assert await guest.js("room.connected && q('#yqk-chat-input').value==='草稿保留'")
        print("通过  收放侧栏不脱离同看，侧栏隐藏时关闭放映窗会找回面板和聊天草稿")
        await action(guest, "open-player-win")
        await docked(guest, viewer, "right")
        await viewer.until("!!q('#yqk-seek-public')?.offsetWidth && !!q('#yqk-deck-right [data-act=room-back]')?.offsetWidth", 5)
        dual = await fit(viewer)
        assert await viewer.js("""(()=>{
            const rect=s=>q(s).getBoundingClientRect();
            const pub=rect('#yqk-seek-public'), me=rect('#yqk-seek');
            const back=rect('#yqk-deck-right [data-act=room-back]');
            const deck=rect('#yqk-deck'), hall=q('#yqk-shell').classList.contains('hall-room');
            const slot=rect('#video-slot');
            const placed=hall ? (deck.height===0 && me.bottom===rect('#yqk-stage').bottom &&
                pub.top>=slot.bottom && (back.top>=slot.bottom || back.bottom<=rect('#yqk-header').bottom))
                : deck.top<=back.top;
            return placed && back.left>=0 && back.right<=innerWidth && back.bottom<=pub.top &&
                pub.bottom<=me.top && me.bottom<=deck.bottom && !q('#yqk-stage-banner').offsetHeight;
        })()""")
        await click(viewer, "#yqk-deck-right [data-act=room-back]")
        await viewer.until("!room.private && !last.paused && last.ready", 8)
        await viewer.until("!q('#yqk-seek-public').offsetWidth", 5)
        assert await fit(viewer) == dual
        print("通过  点击自己的成员行展开，双轨与回房按钮互不遮挡，回到单轨时 mpv 尺寸不变")
        print("通过  关闭放映窗仅暂停自己，面板、房间及草稿保留，朋友继续播放，可重新加入同看")
        await action(guest, "go-home")
        await guest.until("!!q('#yqk-landing [data-act=go-player]')?.offsetWidth", 4)
        await action(player, "ctrl-toggle")
        for page in (player, viewer):
            await page.until("last.paused && room.playback.paused && Math.abs(last.pos-room.playback.pos)<0.31", 8)
        assert abs(await viewer.js("last.pos") - await player.js("last.pos")) < .31
        await tucked(viewer)
        print("通过  收起后仍同步朋友的暂停，两边误差小于 0.31 秒，放映窗保持隐藏")
        await action(player, "ctrl-toggle")
        await viewer.until("last.ready && !last.paused", 5)
        await click(host, "#yqk-landing .chosen [data-act=rm-room-item]")
        stopped = "room.connected && !room.current && !last.entry && !last.dur && !last.ready && last.paused"
        for page in (player, viewer, host, guest):
            await page.until(stopped, 7)
        await host.until("!!q('[data-act=undo-trash]')?.offsetWidth", 4)
        await action(host, "undo-trash")
        for page in (host, guest):
            await page.until("!!q('#yqk-landing [data-drag-scope=room]')", 5)
            assert await page.js(stopped)
        assert await guest.js("q('#yqk-chat-input').value==='草稿保留'")
        print("通过  移除房间当前影片两端同时停播，聊天和房间保留，撤销后不自动开播")
        await action(guest, "drawer-leave")
        await action(guest, "confirm-leave")
        await host.until("room.members.length===1", 8)
        await guest.until("!room.connected && !room.connecting", 6)
        print("通过  在收起放映窗后直接退房，房主继续留在房间")
    finally:
        await guest.close()


async def check(panel, guest, tmp):
    rig.HOST = panel.host_dir
    panel.settings["windows"] = "dual"
    await panel.start()
    try:
        player = await pages(panel)
        assert rig.u.IsWindowVisible(panel.hwnd) and not rig.u.IsWindowVisible(player.hwnd)
        await empty_player(panel, player)
        clip = Path(panel.config).parent / "media/SyncCheck.mkv"
        await drag(panel, {"items": [], "files": [str(clip)]}, "play")
        for page in (panel, player):
            await page.until("last.ready && last.pos>0 && !last.paused", 10)
        await docked(panel, player, "right")
        before = await fit(player)
        assert not await panel.js("q('#video-slot').offsetWidth")
        print("通过  空闲只显示面板，面板投放开播后放映窗贴在左边，画面与占位一致", before)
        await toggle_panel(panel, player, False)
        pos = await player.js("last.pos")
        await player.until("!last.paused && last.pos>%.3f" % (pos+.6), 5)
        assert await fit(player) == before
        await toggle_panel(panel, player, True)
        await docked(panel, player, "right")
        assert await fit(player) == before
        print("通过  放映窗侧边按钮可独立收放侧栏，播放继续，普通窗口画面尺寸不变")
        await action(panel, "go-home")
        await panel.until("!!q('#yqk-landing [data-act=go-player]')?.offsetWidth", 4)
        await player.until("hostState.player_visible===false", 4)
        await player.js("""window.repaints=0;window.watcher=new MutationObserver(()=>repaints++);
            watcher.observe(q('#yqk-deck-title'), {childList:true,subtree:true,characterData:true})""")
        pos = await panel.js("last.pos")
        await panel.until("!last.paused && last.pos>%.3f" % (pos+1.6), 5)
        await player.until("last.pos>%.3f" % (pos+1.6), 5)
        assert await player.js("watcher.disconnect(); repaints===0"), "收起后仍在改写不可见的放映窗"
        assert not rig.u.IsWindowVisible(player.hwnd)
        await action(panel, "go-player")
        await docked(panel, player, "right")
        await player.until("hostState.player_visible && Number(q('#yqk-seek').value)===Math.floor(last.pos)", 4)
        assert await fit(player) == before
        print("通过  收起放映窗后继续播放，重新显示时画面位置不变")
        await chrome(panel, player)
        await slide(panel, player)
        await same_place(panel, player)
        await explode(panel, player)
        await action(player, "ctrl-toggle")
        await panel.until("last.paused")
        for side in ("none", "left", "right"):
            await action(panel, "drawer-settings")
            assert await panel.js("q('#yqk-dock-ear').hidden === (q('#yqk-shell').dataset.docked === 'none')")
            await click(panel, "[data-act=pref-dock][data-value=%s]" % side)
            await panel.until("q('#yqk-shell').dataset.docked==='%s'" % side, 4)
            await action(panel, "drawer-close")
            if side != "none":
                await docked(panel, player, side)
                edge = "right" if side == "left" else "left"
                assert await panel.js("!q('#yqk-dock-ear').hidden && q('#yqk-dock-ear').dataset.side==='%s'" % edge)
                await check_panel_handle(panel, True)
            else:
                assert await panel.js("q('#yqk-dock-ear').hidden")
            await toggle_panel(panel, player, False)
            await toggle_panel(panel, player, True)
            if side != "none":
                await docked(panel, player, side)
            assert await player.js("hostState.docked==='%s'" % side)
            assert await fit(player) == before
            assert await player.js("last.paused")
        assert await panel.js("q('#yqk-mini-toggle svg').getBoundingClientRect().width > 0")
        await action(panel, "ctrl-toggle")
        await player.until("!last.paused")
        print("通过  通过设置分离和左右挂载，共享暂停状态，来回切换未改变画面尺寸")
        current = await drag_to_player(panel, player, clip)
        # Local media is matched by name on each machine. Neither client
        # transfers the file itself when sharing the currently playing item.
        shutil.copyfile(current, Path(guest.config).parent / "media" / current.name)
        async with connection("server", tmp) as settings:
            await together(panel, player, guest, settings)
    finally:
        await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-dual-ui-", ignore_cleanup_errors=True) as tmp:
        guest, panel = released(tmp)
        asyncio.run(check(panel, guest, tmp))
