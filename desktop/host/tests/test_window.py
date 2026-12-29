# -*- coding: utf-8 -*-
"""桌面窗口 + 真 mpv 的自动测试。窗口不抢前台，只拍自己的窗口。

    python tests/test_window.py            全部自动项目
    python tests/test_window.py --dual     只测双窗口（不控制鼠标键盘）
    python tests/test_window.py --transition  只测过渡、并发截图与还原（连续 50 次）
    python tests/test_window.py --placement  只测多显示器布局计算
    python tests/test_window.py --updates    只测更新提醒，可加 --live 实测 GitHub
    python tests/test_window.py --dispatch   只测双窗口消息分发和管道编码
    python tests/test_window.py --layout-data  只测窗口存档保护
    python tests/test_window.py --input    只测真实鼠标键盘和拖文件到画面上（等电脑空闲 20 秒才开始，大约占用 12 秒）
"""
import asyncio
import copy
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rig import (CHECK_VIDEO, HOST, App, host_bin, class_of, click, client, glide, idle_seconds, json, key, mouse, pid_of,  # noqa: E402
                 press, region, release, u, user_resize, w, wheel, windows)

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
passed, failed = 0, []


def check(name, ok, extra=""):
    global passed
    if ok:
        passed += 1
    else:
        failed.append(name)
    print(("  好  " if ok else "  坏  ") + name + ("" if ok else "    " + str(extra)))


async def open_test_video(app):
    # Only a native drop or a picker can grant the page access to a local file.
    from test_folder_drop import drop
    try:
        receipt = await drop(app, CHECK_VIDEO)
    finally:
        await app.js("if (window.originalRequest) demo.client.request = window.originalRequest; true")
    assert receipt.get("added") == 1 and receipt.get("opened"), receipt
    return receipt["opened"]


async def ready(app):
    await app.start()
    await app.until("window.demo && demo.state && demo.state.bridge", 30)
    r = await open_test_video(app)
    assert r["status"] == "loaded", r
    await app.until("demo.play.pos > 0.2 && !demo.play.paused")
    return app


async def settled(app):
    """等网页和画面都不动了，返回 (占位元素应该在的像素位置, mpv 窗口实际位置)。"""
    last = None
    for _ in range(40):
        await asyncio.sleep(0.1)
        s = await app.js("(()=>{const r=document.getElementById('video-slot').getBoundingClientRect(),k=devicePixelRatio;"
                         "return [r.left*k,r.top*k,r.right*k,r.bottom*k].map(Math.round)})()")
        x, y, *_ = client(app.hwnd)
        mx, my, mw, mh = client(app.mpv_window())
        now = (s, [mx - x, my - y, mx - x + mw, my - y + mh])
        if now == last and now[0] == now[1]:
            break
        last = now
    return now


async def fits(app, name):
    s, m = await settled(app)
    check(name + "：画面和网页留的位置对得上", s == m, (s, m))
    shot = app.shot()
    n = shot.colors(s[0] + 4, s[1] + 4, s[2] - s[0] - 8, s[3] - s[1] - 8)
    check(name + "：有画面，不是黑屏", n > 6, n)
    return shot, s


def children(pid):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.Name)\" }"],
                         capture_output=True, text=True, errors="replace").stdout
    table = [line.split(None, 2) for line in out.splitlines() if line.strip()]
    found, more = {}, {str(pid)}
    while more:
        more = {a for a, b, _ in table if b in more and a not in found}
        found.update({a: c for a, b, c in table if a in more})
    return found


def alive(pids):
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout
    running = {line.split('","')[1] for line in out.splitlines() if '","' in line}
    return {p: n for p, n in pids.items() if p in running}


async def layout(tmp):
    print("\n--- 播放、缩放、侧栏、全屏、最小化")
    app = await ready(App(tmp, "a"))
    try:
        shot, s = await fits(app, "刚打开")
        bar = shot.at(s[0] + 4, s[3] + 3)
        check("画面没有盖住下面的控制条", max(bar) < 60, bar)
        before = shot.data.raw
        await asyncio.sleep(0.4)
        check("画面在动", app.shot().data.raw != before)

        await app.js("document.getElementById('pause').click()")
        await app.until("demo.play.paused")
        await asyncio.sleep(1.2)                                            # 桥里的进度最多晚 1 秒
        p1 = await app.js("demo.client.request('hello').then(r=>r.snapshot.playback.pos)")
        await asyncio.sleep(0.6)
        p2 = await app.js("demo.client.request('hello').then(r=>r.snapshot.playback.pos)")
        check("网页上的暂停按钮真的停住了 mpv", p1 == p2, (p1, p2))
        await app.js("document.getElementById('pause').click()")
        await app.until("!demo.play.paused")

        for width, height in ((1500, 900), (760, 520), (1333, 777)):
            u.SetWindowPos(app.hwnd, None, 0, 0, width, height, 0x16)        # 不移动、不改层级、不激活
            await fits(app, "窗口 %d×%d" % (width, height))
        u.SetWindowPos(app.hwnd, None, 0, 0, 300, 200, 0x16)
        r = w.RECT()
        u.GetWindowRect(app.hwnd, ctypes.byref(r))
        check("窗口有最小尺寸", r.right - r.left >= 720 and r.bottom - r.top >= 480, (r.right - r.left, r.bottom - r.top))
        u.SetWindowPos(app.hwnd, None, 0, 0, 1280, 800, 0x16)

        wide = (await settled(app))[1][2]
        await app.js("document.getElementById('side').click()")
        await asyncio.sleep(0.4)
        _, s = await fits(app, "收起侧栏")
        check("收起侧栏后画面变宽", s[2] > wide + 250, (wide, s[2]))
        await app.js("document.getElementById('side').click()")
        await asyncio.sleep(0.4)
        await fits(app, "展开侧栏")

        m = app.mpv_window()
        await app.js("document.getElementById('home').click()")
        await asyncio.sleep(0.4)
        check("首页：画面藏起来了", not u.IsWindowVisible(m))
        await app.js("document.getElementById('home').click()")
        await asyncio.sleep(0.4)
        await fits(app, "从首页回来")

        normal = client(app.hwnd)
        for i in range(3):
            await app.js("demo.client.request('window.fullscreen',{on:true})")
            await asyncio.sleep(0.5)
            full = client(app.hwnd)
            if i == 0:
                await fits(app, "全屏")
                check("全屏铺满整个屏幕", full == (0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)), full)
                await app.js("document.body.classList.add('pointer')")
                await asyncio.sleep(0.4)
                b = await app.js("(()=>{const r=document.getElementById('bar').getBoundingClientRect(),k=devicePixelRatio;"
                                 "return [r.left*k+40,r.bottom*k-5].map(Math.round)})()")
                check("全屏时控制条能盖在画面上", app.shot().at(*b) == (24, 26, 32), app.shot().at(*b))
                await app.js("document.body.classList.remove('pointer')")
            await app.js("demo.client.request('window.fullscreen',{on:false})")
            await asyncio.sleep(0.5)
        check("来回全屏 3 次后窗口大小没变", client(app.hwnd) == normal, (client(app.hwnd), normal))
        await fits(app, "退出全屏")

        u.ShowWindow(app.hwnd, 3)
        await asyncio.sleep(0.5)
        big = client(app.hwnd)
        await fits(app, "最大化")
        await app.js("demo.client.request('window.fullscreen',{on:true})")
        await asyncio.sleep(0.5)
        await app.js("demo.client.request('window.fullscreen',{on:false})")
        await asyncio.sleep(0.5)
        check("最大化 → 全屏 → 回到最大化", u.IsZoomed(app.hwnd) and client(app.hwnd) == big, (client(app.hwnd), big))
        u.ShowWindow(app.hwnd, 4)                                           # 还原，不激活
        await asyncio.sleep(0.4)

        u.ShowWindow(app.hwnd, 7)                                           # 最小化，不激活
        await asyncio.sleep(0.5)
        a = await app.js("demo.client.request('hello').then(r=>r.snapshot.playback.pos)")
        await asyncio.sleep(1.3)                                            # 桥里的进度每秒更新一次
        b = await app.js("demo.client.request('hello').then(r=>r.snapshot.playback.pos)")
        check("最小化后继续播放", b > a, (a, b))
        u.ShowWindow(app.hwnd, 4)
        await asyncio.sleep(0.5)
        await fits(app, "最小化后还原")

        print("\n--- 界面只能做该做的事")
        r = await app.js("demo.client.request('window.run',{cmd:'calc'}).catch(e=>e.code)")
        check("不认识的窗口请求被拒绝", r == "BAD_REQUEST", r)
        r = await app.js("demo.client.request('mpv.command',{args:['quit']}).catch(e=>e.code)")
        check("不能直接给 mpv 发命令", r == "BAD_REQUEST", r)
        await app.js("location.href='https://example.com/'; 0")
        await asyncio.sleep(0.8)
        check("网页跳不到别的网站", (await app.js("location.origin")) == "https://ui.yiqikan.example")
        seen = await app.js("JSON.stringify(demo.events)")
        check("网页收不到令牌和本机路径", "token" not in seen and "packaging" not in seen)

        print("\n--- 播放器崩溃和退出")
        old = pid_of(app.mpv_window())
        off = "demo.events.filter(e=>e[0]==='window.state'&&!e[1].player).length"
        n = await app.js(off)
        subprocess.run(["taskkill", "/F", "/PID", str(old)], capture_output=True)
        await app.until("demo.state.player && demo.state.bridge && %s>%d" % (off, n))
        check("mpv 被杀掉后自己重开", pid_of(app.mpv_window()) != old)
        r = await open_test_video(app)
        check("重开后能继续播放", r["status"] == "loaded", r)
        await asyncio.sleep(0.5)
        await fits(app, "重开后")
        kids = children(app.proc.pid)
    finally:
        await app.close()
    check("正常退出", app.proc.poll() == 0, app.proc.poll())
    await asyncio.sleep(1.5)
    check("关窗口后没有残留进程（共 %d 个）" % len(kids), not alive(kids), alive(kids))


async def crash(tmp):
    app = await ready(App(tmp, "b"))
    kids = children(app.proc.pid)
    app.cdp.close()
    app.cdp = None
    app.proc.kill()
    await asyncio.sleep(1.5)
    check("窗口程序被强行结束时，mpv 等 %d 个进程也一起结束" % len(kids), kids and not alive(kids), alive(kids))


async def transition(tmp):
    print("\n--- 大画面和小窗之间的过渡：截图、整块挖空、等画面画好")
    app = await ready(App(tmp, "t"))
    try:
        await asyncio.sleep(0.5)
        surface = u.GetParent(app.mpv_window())
        snap = "(async(p)=>{const t=performance.now();const s=await demo.client.request('window.snapshot',p);" \
               "return {ms:performance.now()-t,width:s.width,height:s.height,size:s.url.length,jpeg:s.url.startsWith('data:image/jpeg;base64,')}})"
        shots = [await app.js(snap + "({})") for _ in range(3)]
        s0 = shots[-1]
        check("截图是内存里的 JPEG，最宽 960", s0["jpeg"] and s0["width"] == 960 and 400 < s0["height"] < 700, s0)
        check("截图有内容（不是一片黑）", s0["size"] > 20000, s0["size"])
        check("截图够快（页面 80 毫秒没拿到就改用淡入淡出）", min(x["ms"] for x in shots) < 80, [round(x["ms"]) for x in shots])
        small = await app.js(snap + "({max_width:320})")
        check("max_width 生效", small["width"] == 320, small)

        slot = await app.js("(()=>{const r=document.getElementById('video-slot').getBoundingClientRect();"
                            "return {x:r.x,y:r.y,width:r.width,height:r.height,dpr:devicePixelRatio,visible:true}})()")
        corner = dict(slot, x=slot["x"] + slot["width"] - 332, y=slot["y"] + 12, width=320, height=180)
        place = "(async(p)=>{const t=performance.now();await demo.client.request('window.video',p);return performance.now()-t})(%s)"
        await app.js(place % json.dumps(dict(corner, cover=True)))
        check("cover:true 整块挖空，mpv 照常在终点", region(surface) == 1)
        held = await app.js(snap + "({})")
        check("挖空期间截图给的是挖空前的大画面", held["width"] == 960 and held["size"] > 20000, held)
        ms = await app.js(place % json.dumps(dict(corner, cover=False)))
        mx, my, mw, mh = client(app.mpv_window())
        k = slot["dpr"]
        check("cover:false 露出画面，大小是小窗", region(surface) == 0 and abs(mw - round(320 * k)) <= 1, (region(surface), mw, mh))
        check("露出画面的请求在 300 毫秒内返回", ms < 300, ms)
        sh = app.shot()
        ox, oy, *_ = client(app.hwnd)
        sx, sy, sw, shh = client(surface)
        check("小窗里有画面", sh.colors(sx - ox + 2, sy - oy + 2, sw - 4, shh - 4, 4) > 6)
        ms = await app.js(place % json.dumps(dict(slot, cover=False)))
        mx, my, mw, mh = client(app.mpv_window())
        check("换回大画面也等画好才返回", abs(mw - round(slot["width"] * k)) <= 1 and ms < 300, (mw, ms))
        await app.js(place % json.dumps(slot))
        # 进房重排可能先藏再显示，显示请求等 mpv 重绘期间又要截图。不等回执就并发发起，
        # 验证首帧不会错报 NO_VIDEO，同时仍验证无画面时必须给 NO_VIDEO。
        repeat = 50 if "--transition" in sys.argv else 1
        for gap in (False, True):
            for _ in range(repeat):
                hidden = dict(slot, visible=False)
                if gap:
                    hidden["width"] = 0
                await app.js(place % json.dumps(hidden))
                shot = await app.js("""(async (p,gap)=>{
                    const capture = () => %s({max_width:960});
                    const img = gap && capture();  // 零宽时先请求截图，模拟进房时的布局间隙
                    const show = demo.client.request('window.video',{...p, cover:false});
                    const result = await (img || capture());
                    await show;
                    return result;
                })(%s,%s)""" % (snap, json.dumps(slot), json.dumps(gap)))
                assert shot["jpeg"] and shot["width"] == 960 and shot["size"] > 20000, shot
                assert region(surface) == 0
            check(("零宽排版间隙" if gap else "首次露出时") + "并发截图仍能得到本片画面（%d 次）" % repeat, True)
        await app.js("document.getElementById('home').click()")
        await asyncio.sleep(0.3)
        code = await app.js("demo.client.request('window.snapshot',{}).then(()=>'ok',e=>e.code)")
        check("没有画面时截图返回 NO_VIDEO", code == "NO_VIDEO", code)
    finally:
        await app.close()


u.GetDpiForWindow.argtypes = [w.HWND]


def size_of(h):
    r = w.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def near(a, b):
    return all(abs(x - y) <= 1 for x, y in zip(a, b))


async def layout_data(tmp):
    print("\n--- 窗口布局存档：两个窗口模式与不同进程共用数据目录")
    app = App(tmp, "saved")
    path = Path(app.data) / "window.json"
    path.write_text(json.dumps(dict(player_w=1000, player_h=600, panel_h=540, dock="left",
                                    panel_x=144, panel_y=203, custom={"count": 8})), encoding="utf-8-sig")
    await ready(app)
    try:
        k = u.GetDpiForWindow(app.hwnd) / 96

        async def resize(width):
            user_resize(app.hwnd, round(k * width), round(k * 620))
            await asyncio.sleep(.15)

        await resize(1030)
        d = json.loads(path.read_bytes())
        check("单窗拖动不抹除独立面板位置和未知字段",
              d.get("dock") == "left" and d.get("panel_x") == 144 and d.get("custom") == {"count": 8}
              and near((d.get("player_w", 0), d.get("player_h", 0)), (1030, 620)), d)
        d.update(dock="right", panel_h=642)
        path.write_text(json.dumps(d), encoding="utf-8")
        old_temp = path.with_suffix(".json.tmp")
        old_temp.write_bytes(b"other writer")
        await resize(1020)
        d = json.loads(path.read_bytes())
        check("保留另一个实例更改的面板高度和挂载方向",
              d.get("panel_h") == 642 and d.get("dock") == "right", d)
        check("不复用或删除其他写入者的暂存文件",
              old_temp.is_file() and old_temp.read_bytes() == b"other writer")
        bad = b'{"player_w":1040, "custom":"damaged'
        path.write_bytes(bad)
        await resize(1010)
        check("覆盖损坏的布局前保留原始字节",
              [p.read_bytes() for p in path.parent.glob("window.broken-*.json")] == [bad]
              and abs(json.loads(path.read_bytes())["player_w"] - 1010) <= 1)
        for width, data in [(1000, b'{"schema":2,"player_w":975}'), (990, b" " * 65537)]:
            path.write_bytes(data)
            await resize(width)
            check("保留未支持或过大的窗口存档 %s" % len(data), path.read_bytes() == data)
        err = await app.js("demo.client.request('window.layout_reset',{}).then(()=>null,e=>e.code)")
        check("无法保存重置结果时返回明确错误，存档仍完整",
              err == "STORAGE_ERROR" and path.read_bytes() == data, err)
        path.write_text('{"player_w":732,"player_h":514,"panel_h":400,"dock":"left"}', encoding="utf-8")
        await app.js("demo.client.request('window.layout_reset',{})")
        d = json.loads(path.read_bytes())
        check("明确重置覆盖旧尺寸且保留面板侧别",
              (d.get("player_w"), d.get("player_h"), d.get("panel_h"), d.get("dock")) ==
              (1280, 800, 0, "left"), d)
        check("保存失败后没有遗留本进程临时文件", not list(path.parent.glob("window.*.tmp~")))
    finally:
        await app.close()


async def sizes(tmp):
    print("\n--- 窗口大小只听用户的：收放、页面给的高度、记住大小")
    app = await ready(App(tmp, "s"))
    hw = app.hwnd
    k = u.GetDpiForWindow(hw) / 96
    px = lambda a, b: (round(a * k), round(b * k))   # noqa: E731
    saved = os.path.join(app.data, "window.json")

    def layout():
        with open(saved, encoding="utf-8-sig") as f:
            return json.load(f)

    async def req(kind, payload):
        r = await app.js("demo.client.request(%s,%s)" % (json.dumps(kind), json.dumps(payload)))
        await asyncio.sleep(0.3)
        return r
    try:
        user_resize(hw, *px(1100, 700))
        await asyncio.sleep(0.3)
        check("用户拖完边框记下播放器大小", os.path.exists(saved) and near((layout()["player_w"], layout()["player_h"]), (1100, 700)),
              os.path.exists(saved) and layout())
        await req("window.compact", {"on": True, "height": 500})
        check("收起成面板，高度用页面给的默认值", near(size_of(hw), px(360, 500)), size_of(hw))
        st = await req("window.compact", {"on": True, "height": 600})
        check("用户没拖过面板时，页面可以改高度", near(size_of(hw), px(360, 600)) and not st["panel_height_fixed"], (size_of(hw), st))
        x, y, cw, ch = client(hw)
        bottom = u.SendMessageW(hw, 0x84, 0, ((y + ch - 1) << 16) | ((x + cw // 2) & 0xFFFF))
        middle = u.SendMessageW(hw, 0x84, 0, ((y + ch // 2) << 16) | ((x + cw // 2) & 0xFFFF))
        check("无边框面板最下面一条能拖高度，中间不能", bottom == 15 and middle == 1, (bottom, middle))
        user_resize(hw, *px(360, 640))
        await asyncio.sleep(0.3)
        check("用户拖完面板记下高度", abs(layout()["panel_h"] - 640) <= 1, layout())
        st = await req("window.compact", {"on": True, "height": 420})
        check("用户拖过以后，页面改不了面板高度", near(size_of(hw), px(360, 640)) and st["panel_height_fixed"]
              and abs(st["panel_height"] - 640) <= 1, (size_of(hw), st))
        await req("window.compact", {"on": False})
        check("展开回到用户拖的播放器大小", near(size_of(hw), px(1100, 700)), size_of(hw))
        u.SetWindowPos(hw, None, 0, 0, *px(900, 600), 0x16)          # 程序改的（比如贴边被挤小），不是用户拖的
        await req("window.compact", {"on": True})
        check("再收起还是用户的面板高度", near(size_of(hw), px(360, 640)), size_of(hw))
        await req("window.compact", {"on": False})
        check("程序改的大小不会记成下次展开的大小", near(size_of(hw), px(1100, 700)), size_of(hw))
        st = await req("window.state", {})
        check("window.state 说明自己是单窗口（combined）", st.get("role") == "combined", st)
        log = app.log()
        check("日志里每次尺寸变化都写了原因", all(t in log for t in ("window 收起", "window 展开", "window 用户拖动", "layout saved")),
              log[-800:])
        check("日志里写了画面尺寸变化", "video " in log, log[-400:])
    finally:
        await app.close()
    again = App(tmp, "s2")
    shutil.copy(saved, os.path.join(again.data, "window.json"))
    await again.start()
    try:
        await asyncio.sleep(0.5)
        check("重开后用记下的播放器大小", near(size_of(again.hwnd), px(1100, 700)), size_of(again.hwnd))
    finally:
        await again.close()


u.GetWindow.argtypes = [w.HWND, w.UINT]
u.GetWindow.restype = w.HWND
u.IsIconic.argtypes = u.IsWindowVisible.argtypes = [w.HWND]
dwm = ctypes.WinDLL("dwmapi")


def seen_rect(h):
    """窗口看得见的部分（不含四周看不见的拖动边框）。"""
    r = w.RECT()
    if dwm.DwmGetWindowAttribute(w.HWND(h), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        u.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def work_area(h):
    class MI(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]
    u.MonitorFromWindow.restype = w.HANDLE
    u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    mi = MI()
    mi.size = ctypes.sizeof(MI)
    u.GetMonitorInfoW(u.MonitorFromWindow(h, 2), ctypes.byref(mi))
    return mi.work.left, mi.work.top, mi.work.right, mi.work.bottom


async def menus(tmp):
    print("\n--- 右键菜单：输入框里能粘贴，别处不弹浏览器菜单")
    app = App(tmp, "m")
    await app.start()
    try:
        await app.until("window.demo && demo.state && demo.state.bridge", 30)
        web = {int(p) for p, n in children(app.proc.pid).items() if n.lower().startswith("msedgewebview2")}

        def menus_open():
            return [h for h in windows() if pid_of(h) in web and u.IsWindowVisible(h)]

        async def right_click(sel):
            x, y = await app.js("(()=>{const e=document.querySelector(%s);e.focus();const b=e.getBoundingClientRect();"
                                "return [b.left+b.width/2,b.top+b.height/2]})()" % json.dumps(sel))
            n = app.log().count("context menu:")
            for t in ("mousePressed", "mouseReleased"):
                await app.cdp.send("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "right", "clickCount": 1},
                                   session=app.session)
            for _ in range(30):
                await asyncio.sleep(0.1)
                if app.log().count("context menu:") > n:
                    break
            await asyncio.sleep(0.3)
            line = [ln for ln in app.log().splitlines() if "context menu:" in ln][-1:]
            opened = menus_open()
            for h in opened:                                                # Esc 关掉菜单
                u.PostMessageW(h, 0x0100, 0x1B, 0)
                u.PostMessageW(h, 0x0101, 0x1B, 0)
            await asyncio.sleep(0.3)
            return (line[0].split("context menu: ", 1)[1] if line else ""), bool(opened)

        got, opened = await right_click("#say")
        items = got[got.find("[") + 1:-1].split(",")
        check("输入框右键：有剪切、复制、粘贴、全选，弹出了菜单",
              got.startswith("input") and {"cut", "copy", "paste", "selectAll"} <= set(items) and opened, got)
        check("输入框右键：没有后退、刷新、另存为、打印这些浏览器项",
              not {"back", "forward", "reload", "saveAs", "print", "pasteAndMatchStyle"} & set(items), got)
        got, _ = await right_click("#log")
        check("别处右键：没有可用的菜单项（正式版不弹，调试版只留「检查」）", got == "page [inspectElement]", got)
        check("菜单都关掉了", not menus_open())
    finally:
        await app.close()


async def dual(tmp):
    print("\n--- 双窗口：面板窗 + 放映窗（desktop.json 里 windows: dual）")
    app = App(tmp, "d")
    app.settings["windows"] = "dual"
    await app.start()
    sessions = {}
    try:
        for _ in range(100):
            pages = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % app.port, timeout=2))
            pages = [p for p in pages if p["type"] == "page" and "role=" in p["url"]]
            if len(pages) == 2:
                break
            await asyncio.sleep(0.1)
        check("两个页面，地址分别带 role=player 和 role=panel",
              sorted("panel" if "role=panel" in p["url"] else "player" for p in pages) == ["panel", "player"], [p["url"] for p in pages])
        for pg in pages:
            r = await app.cdp.send("Target.attachToTarget", {"targetId": pg["id"], "flatten": True})
            sessions["panel" if "role=panel" in pg["url"] else "player"] = r["sessionId"]

        async def js(role, expr):
            r = await app.cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                                   session=sessions[role], timeout=60)
            if r.get("exceptionDetails"):
                raise AssertionError(json.dumps(r["exceptionDetails"], ensure_ascii=False)[:600])
            return r["result"].get("value")

        async def ask(role, kind, payload=None, wait=0.4):
            v = await js(role, "demo.client.request(%s,%s).then(r=>r,e=>({error:e.code}))" % (json.dumps(kind), json.dumps(payload or {})))
            await asyncio.sleep(wait)
            return v

        async def until(role, expr, timeout=20):
            for _ in range(int(timeout * 10)):
                if await js(role, expr):
                    return True
                await asyncio.sleep(0.1)
            return False

        for role in ("panel", "player"):
            await until(role, "window.demo && demo.state && demo.state.bridge", 30)
        forms = [h for h in windows() if pid_of(h) == app.proc.pid and class_of(h).startswith("WindowsForms")]
        main = next((h for h in forms if u.GetWindow(h, 4) in forms), None)
        panel = u.GetWindow(main, 4) if main else None
        app.hwnd = panel or app.hwnd
        await asyncio.sleep(0.8)
        check("放映窗挂在面板窗名下（任务栏只有面板）", bool(main and panel))
        check("空闲时只显示面板", u.IsWindowVisible(panel) and not u.IsWindowVisible(main))
        k = u.GetDpiForWindow(panel) / 96
        work = work_area(panel)
        expected_height = min(round(680 * k), work[3] - work[1])
        check("双窗默认面板能容纳聊天输入栏", abs(size_of(panel)[1] - expected_height) <= 1, size_of(panel))
        user_resize(panel, round(360 * k), round(420 * k))
        fixed = await ask("panel", "window.state", {}, .1)
        reset = await ask("panel", "window.layout_reset", {}, .2)
        check("恢复默认尺寸即时生效，状态仍来自面板", fixed["panel_height_fixed"] and
              not reset["panel_height_fixed"] and reset["role"] == "panel" and
              abs(size_of(panel)[1] - expected_height) <= 1, (reset["role"], size_of(panel)))
        sp, sv = await ask("panel", "window.state"), await ask("player", "window.state")
        check("window.state 按页面给角色", sp.get("role") == "panel" and sv.get("role") == "player"
              and sp.get("docked") == "right" and sp.get("player_visible") is False, (sp, sv))

        panel_page = copy.copy(app)
        panel_page.session = sessions["panel"]
        r = await open_test_video(panel_page)
        check("面板页能开视频", r.get("status") == "loaded", r)
        both = await until("player", "demo.play.pos > 0.2") and await until("panel", "demo.play.pos > 0.2")
        check("本机桥的推送两边都收到", both)
        await ask("player", "window.compact", {"on": False})
        check("放映窗页发的收放请求不算", not u.IsWindowVisible(main))
        snap = await ask("panel", "window.snapshot", {})
        check("面板页截图返回 NO_VIDEO", snap.get("error") == "NO_VIDEO", snap)

        await ask("panel", "window.compact", {"on": False, "height": 500}, 0.8)
        m, pn = seen_rect(main), seen_rect(panel)
        k = u.GetDpiForWindow(panel) / 96
        check("面板页要展开：放映窗出现在面板左边，贴边、顶对齐、等高",
              u.IsWindowVisible(main) and abs(m[2] - pn[0]) <= 1 and m[1] == pn[1] and abs((m[3] - m[1]) - (pn[3] - pn[1])) <= 1, (m, pn))
        mpv = next((h for h in windows(main) if class_of(h) == "mpv"), None)
        check("放映窗里有画面，面板页的布局没把它藏掉", mpv is not None and client(mpv)[2] > 300, mpv and client(mpv))

        await ask("player", "window.panel_visible", {"on": False}, .2)
        before = seen_rect(main)
        origin = w.RECT()
        u.GetWindowRect(main, ctypes.byref(origin))
        u.SetWindowPos(main, None, origin.left + work[2] - before[2] - 8, origin.top, 0, 0, 0x15)
        await ask("player", "window.panel_visible", {"on": True}, .3)
        m, pn = seen_rect(main), seen_rect(panel)
        check("放映窗移动到工作区尽头再恢复面板，两窗都可访问",
              pn[2] <= work[2]+1 and abs(m[2]-pn[0]) <= 1, (work, m, pn))

        r0 = w.RECT()
        u.GetWindowRect(main, ctypes.byref(r0))
        u.SetWindowPos(main, None, r0.left - 80, r0.top + 40, 0, 0, 0x15)
        await asyncio.sleep(0.3)
        m, pn = seen_rect(main), seen_rect(panel)
        check("拖放映窗，面板跟着走", abs(m[2] - pn[0]) <= 1 and m[1] == pn[1], (m, pn))
        r1 = w.RECT()
        u.GetWindowRect(panel, ctypes.byref(r1))
        u.SetWindowPos(panel, None, r1.left + 50, r1.top - 20, 0, 0, 0x15)       # 程序挪的，比如换屏缩放
        await asyncio.sleep(0.4)
        m, pn = seen_rect(main), seen_rect(panel)
        check("程序挪了面板，自动贴回放映窗", abs(m[2] - pn[0]) <= 1 and m[1] == pn[1], (m, pn))

        def others():
            return [h for h in windows() if pid_of(h) == app.proc.pid and class_of(h).startswith("WindowsForms")
                    and u.IsWindowVisible(h) and h not in (main, panel)]

        def drag_panel(x, y):
            u.SetWindowPos(panel, None, x, y, 0, 0, 0x15)

        u.GetWindowRect(panel, ctypes.byref(r1))
        m0 = seen_rect(main)
        u.SendMessageW(panel, 0x0231, 0, 0)                                        # 和用户按住面板标题拖一样
        drag_panel(r1.left + 6, r1.top)
        await asyncio.sleep(0.2)
        still = (await ask("panel", "window.state", {}, 0.1)).get("docked")
        drag_panel(r1.left + 200, r1.top + 60)
        await asyncio.sleep(0.2)
        apart = (await ask("panel", "window.state", {}, 0.1)).get("docked")
        u.SendMessageW(panel, 0x0232, 0, 0)
        await asyncio.sleep(0.3)
        pn = seen_rect(panel)
        check("拖面板不到 12 像素还挂着，拖开就分离，放映窗不动",
              still == "right" and apart == "none" and seen_rect(main) == m0 and pn[0] == r1.left + 200, (still, apart, m0, seen_rect(main), pn))

        m = seen_rect(main)
        u.SendMessageW(panel, 0x0231, 0, 0)
        drag_panel(m[2] + 12, m[1] + 40)
        await asyncio.sleep(0.3)
        shown = others()
        pr = seen_rect(shown[0]) if shown else None
        check("拖回放映窗右边缘附近，显示落点预览", bool(shown) and pr[0] == m[2] and pr[1] == m[1] and pr[3] == m[3], (pr, m))
        u.SendMessageW(panel, 0x0232, 0, 0)
        await asyncio.sleep(0.4)
        m, pn = seen_rect(main), seen_rect(panel)
        st = await ask("panel", "window.state", {}, 0.1)
        check("松手挂回右边，预览消失", st.get("docked") == "right" and abs(m[2] - pn[0]) <= 1 and m[1] == pn[1] and not others(),
              (st.get("docked"), m, pn))

        st = await ask("panel", "window.panel_dock", {"side": "left"})
        m, pn = seen_rect(main), seen_rect(panel)
        check("window.panel_dock left：面板换到左边", st.get("docked") == "left" and abs(pn[2] - m[0]) <= 1, (st.get("docked"), m, pn))
        await ask("panel", "window.panel_dock", {"side": "right"})

        u.ShowWindow(main, 3)
        await asyncio.sleep(0.8)
        m, pn, wa = seen_rect(main), seen_rect(panel), work_area(main)
        check("最大化放映窗，给面板留出右边",
              abs(m[0] - wa[0]) <= 2 and abs(m[2] - pn[0]) <= 2 and abs(pn[2] - wa[2]) <= 2 and abs((pn[3] - pn[1]) - (wa[3] - wa[1])) <= 2,
              (m, pn, wa))
        u.ShowWindow(main, 4)
        await asyncio.sleep(0.6)

        def appwindow(h):
            return bool(u.GetWindowLongW(h, -20) & 0x40000)

        st = await ask("player", "window.panel_visible", {"on": False}, 0.6)
        sp = await ask("panel", "window.state", {}, 0.1)
        check("放映窗页收起面板：面板藏起来，放映窗自己进任务栏，两个页面都知道",
              st.get("panel_visible") is False and sp.get("panel_visible") is False and not u.IsWindowVisible(panel)
              and u.IsWindowVisible(main) and appwindow(main), (st.get("panel_visible"), sp.get("panel_visible"), appwindow(main)))
        u.ShowWindow(main, 3)
        await asyncio.sleep(0.8)
        m, wa = seen_rect(main), work_area(main)
        check("面板收起时最大化放映窗占满整个屏幕", abs(m[0] - wa[0]) <= 2 and abs(m[2] - wa[2]) <= 2, (m, wa))
        st = await ask("player", "window.panel_visible", {}, 0.8)                   # 不给 on 就是切换
        m, pn, wa = seen_rect(main), seen_rect(panel), work_area(main)
        check("再点一下面板回来，最大化的放映窗给面板让出右边，任务栏按钮还给面板",
              st.get("panel_visible") is True and u.IsWindowVisible(panel) and abs(m[2] - pn[0]) <= 2 and abs(pn[2] - wa[2]) <= 2
              and not appwindow(main), (st.get("panel_visible"), m, pn, wa))
        u.ShowWindow(main, 9)
        await asyncio.sleep(0.6)
        await ask("player", "window.panel_visible", {"on": False}, 0.6)
        await ask("player", "window.minimize", {}, 0.6)
        check("面板收起时最小化：只有放映窗进任务栏，面板不冒出来", u.IsIconic(main) and not u.IsWindowVisible(panel))
        u.ShowWindow(main, 9)
        await asyncio.sleep(0.6)
        u.PostMessageW(main, 0x0112, 0xF060, 0)                                  # 面板收着时点放映窗的 ×
        await asyncio.sleep(0.8)
        sp = await ask("panel", "window.state", {}, 0.1)
        check("面板收起时关放映窗：面板先回来，不会两个窗口都看不见",
              u.IsWindowVisible(panel) and not u.IsWindowVisible(main) and sp.get("panel_visible") is True and app.proc.poll() is None,
              (u.IsWindowVisible(panel), u.IsWindowVisible(main), sp.get("panel_visible")))
        st = await ask("panel", "window.panel_visible", {"on": False}, 0.4)
        check("放映窗没露出来时不能收起面板", st.get("panel_visible") is True and u.IsWindowVisible(panel), st.get("panel_visible"))
        await ask("panel", "window.compact", {"on": False}, 0.8)

        await ask("panel", "window.compact", {"on": True, "height": 500}, 0.6)
        pn = seen_rect(panel)
        check("面板页要收起：放映窗隐藏，面板回到自己的高度", not u.IsWindowVisible(main) and abs((pn[3] - pn[1]) - round(500 * k)) <= 1,
              (u.IsWindowVisible(main), pn))

        u.ShowWindow(panel, 7)                                              # 最小化，不激活
        await asyncio.sleep(0.4)
        await ask("panel", "window.compact", {"on": False}, 0.6)
        check("面板最小化时开播不把窗口抢回来", u.IsIconic(panel) and not u.IsWindowVisible(main))
        u.ShowWindow(panel, 4)
        await asyncio.sleep(0.8)
        check("还原面板后放映窗再露出来", u.IsWindowVisible(main) and not u.IsIconic(panel))
        await ask("player", "window.minimize", {}, 0.6)
        check("放映窗页最小化：两个窗口一起进任务栏", u.IsIconic(panel) and not u.IsWindowVisible(main))
        u.ShowWindow(panel, 4)
        await asyncio.sleep(0.8)
        check("还原后两个窗口都回来", u.IsWindowVisible(main) and u.IsWindowVisible(panel))
        u.PostMessageW(main, 0x0112, 0xF060, 0)  # WM_SYSCOMMAND / SC_CLOSE，放映窗的标题栏关闭按钮
        await asyncio.sleep(0.5)
        check("关放映窗后面板和程序保留", not u.IsWindowVisible(main) and u.IsWindowVisible(panel)
              and app.proc.poll() is None, app.log()[-500:])
        await ask("panel", "window.compact", {"on": False}, 0.6)
        check("关放映窗后仍可再次显示", u.IsWindowVisible(main) and u.IsWindowVisible(panel))
        log = app.log()
        check("日志记了放映窗的显示和隐藏、分离和挂回", all(t in log for t in ("player window shown", "player window hidden",
                                                                          "panel detached", "panel docked: right",
                                                                          "panel window hidden", "panel window shown")), log[-600:])
        await ask("panel", "window.compact", {"on": True}, 0.6)
        # Tight corners used to apply the work-area clamp, then undo it when
        # snapping back to the old panel coordinates.
        start = seen_rect(panel)
        wa = work_area(panel)
        for side in ("right", "left"):
            await ask("panel", "window.panel_dock", {"side": side}, 0.1)
            x = wa[0]+8 if side == "right" else wa[2]-(start[2]-start[0])-8
            drag_panel(x, wa[3]-(start[3]-start[1])-8)
            await ask("panel", "window.compact", {"on": False}, 0.4)
            m, pn = seen_rect(main), seen_rect(panel)
            check("面板靠近对侧下角展开，两个窗口仍可见 " + side,
                  min(m[0], pn[0]) >= wa[0]-1 and min(m[1], pn[1]) >= wa[1]-1
                  and max(m[2], pn[2]) <= wa[2]+1 and max(m[3], pn[3]) <= wa[3]+1
                  and abs(m[2]-pn[0] if side == "right" else m[0]-pn[2]) <= 1,
                  (wa, m, pn))
            await ask("panel", "window.compact", {"on": True, "height": 500}, 0.2)
        await ask("panel", "window.panel_dock", {"side": "right"}, 0.1)
        drag_panel(start[0], start[1])
        u.SendMessageW(panel, 0x0231, 0, 0)
        u.GetWindowRect(panel, ctypes.byref(r1))
        drag_panel(r1.left - 150, r1.top + 30)
        u.SendMessageW(panel, 0x0232, 0, 0)
        await asyncio.sleep(0.4)
        u.GetWindowRect(panel, ctypes.byref(r1))
        panel_at = (r1.left, r1.top)
        with open(os.path.join(app.data, "window.json"), encoding="utf-8-sig") as f:
            saved = json.load(f)
        check("window.json 记了挂哪边和面板位置", saved.get("dock") == "right" and (saved.get("panel_x"), saved.get("panel_y")) == panel_at,
              (saved, panel_at))

        kids = children(app.proc.pid)
        await js("panel", "demo.client.request('window.close')")
        for _ in range(100):
            if app.proc.poll() is not None:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        check("面板页 window.close 退出整个程序，mpv 一起结束", app.proc.poll() is not None and not alive(kids), alive(kids))
    finally:
        await app.close()
    again = App(tmp, "d2")
    again.settings["windows"] = "dual"
    shutil.copy(os.path.join(app.data, "window.json"), os.path.join(again.data, "window.json"))
    await again.start()
    try:
        await asyncio.sleep(1.0)
        forms = [h for h in windows() if pid_of(h) == again.proc.pid and class_of(h).startswith("WindowsForms") and u.IsWindowVisible(h)]
        r2 = w.RECT()
        u.GetWindowRect(forms[0], ctypes.byref(r2)) if forms else None
        check("重开后面板回到上次的位置", len(forms) == 1 and (r2.left, r2.top) == panel_at, (len(forms), (r2.left, r2.top), panel_at))
    finally:
        again.hwnd = forms[0] if forms else again.hwnd
        await again.close()


async def scales(tmp):
    print("\n--- 界面缩放（用浏览器的强制缩放模拟，没有改系统设置）")
    for scale in (1.25, 1.5, 1.75, 2):
        app = await ready(App(tmp, "s%d" % (scale * 100), scale=scale))
        try:
            u.SetWindowPos(app.hwnd, None, 0, 0, int(1100 * scale), int(660 * scale), 0x16)
            check("缩放 %d%% 生效" % (scale * 100), abs(await app.js("devicePixelRatio") - scale) < 0.01)
            await fits(app, "缩放 %d%%" % (scale * 100))
        finally:
            await app.close()


async def real_input(tmp):
    print("\n--- 真实鼠标键盘")
    for _ in range(int(os.environ.get("YQK_WAIT", "300"))):
        if idle_seconds() > 20:
            break
        await asyncio.sleep(1)
    else:
        print("  跳过：电脑一直有人在用")
        return False
    app = await ready(App(tmp, "k"))
    cursor = w.POINT()
    try:
        u.GetCursorPos(ctypes.byref(cursor))
        u.SetWindowPos(app.hwnd, w.HWND(-1), 200, 120, 1200, 760, 0x50)      # 临时放到最上面
        await settled(app)
        x, y, *_ = client(app.hwnd)

        async def at(sel):
            p = await app.js("(()=>{const r=document.querySelector('%s').getBoundingClientRect(),k=devicePixelRatio;"
                             "return [(r.left+r.width/2)*k,(r.top+r.height/2)*k].map(Math.round)})()" % sel)
            return x + p[0], y + p[1]

        async def paused():
            return (await app.js("demo.client.request('hello').then(r=>r.snapshot.playback.paused)"))

        click(*await at("#say"))
        await asyncio.sleep(0.4)
        check("点一下输入框，窗口到了前台", u.GetForegroundWindow() == app.hwnd)
        for vk in (0x41, 0x20, 0x42, 0x20):
            key(vk)
        await asyncio.sleep(0.4)
        v = await app.js("document.getElementById('say').value")
        check("打字进了输入框，空格也在", len(v) >= 2 or (await app.js("document.activeElement.id")) == "say", v)
        check("在输入框里按空格，视频没暂停", not await paused())
        await app.js("document.getElementById('say').value=''")

        key(0x1B)
        click(*await at("#video-slot"))
        await asyncio.sleep(0.5)
        check("点画面后输入框失去焦点", (await app.js("document.activeElement.id")) != "say")
        key(0x20)
        await asyncio.sleep(0.5)
        check("点过画面再按空格：暂停（只算一次）", await paused())
        key(0x20)
        await asyncio.sleep(0.5)
        check("再按一次空格：继续", not await paused())

        click(*await at("#video-slot"), times=2)
        await asyncio.sleep(0.9)
        check("双击画面进全屏", await app.js("demo.state.fullscreen"))
        u.SetCursorPos(900, 600)
        await asyncio.sleep(0.4)
        check("全屏时动鼠标会出控制条", await app.js("document.body.classList.contains('pointer')"))
        key(0x1B)
        await asyncio.sleep(0.8)
        check("按 Esc 退出全屏", not await app.js("demo.state.fullscreen"))
        key(0x46)
        await asyncio.sleep(0.8)
        check("按 F 进全屏", await app.js("demo.state.fullscreen"))
        key(0x46)
        await asyncio.sleep(0.8)
        check("再按 F 退出", not await app.js("demo.state.fullscreen"))

        # 画面上的滚轮和长按由窗口程序认出来报给页面，左右半边由页面区分
        async def spot(fx):
            p = await app.js("(()=>{const r=document.getElementById('video-slot').getBoundingClientRect(),k=devicePixelRatio;"
                             "return [(r.left+r.width*%s)*k,(r.top+r.height/2)*k].map(Math.round)})()" % fx)
            return x + p[0], y + p[1]
        gestures = "demo.events.filter(e=>e[0]==='window.gesture').map(e=>e[1])"
        await app.js("demo.events.length=0")
        wheel(*await spot(0.8), 120)
        await asyncio.sleep(0.3)
        wheel(*await spot(0.2), -120)
        await asyncio.sleep(0.5)
        spun = [g for g in await app.js(gestures) if g["kind"] == "wheel"]
        check("画面右半边向上滚一格，页面收到右侧 +1", any(g["x"] > .5 and g["step"] == 1 for g in spun), spun)
        check("画面左半边向下滚一格，页面收到左侧 −1", any(g["x"] < .5 and g["step"] == -1 for g in spun), spun)
        await app.js("demo.events.length=0")
        press(*await spot(0.5))
        await asyncio.sleep(0.7)
        release()
        await asyncio.sleep(0.6)
        kinds = [g["kind"] for g in await app.js(gestures)]
        check("按住画面报长按、松开报结束，不再算单击", kinds == ["down", "hold_start", "up", "hold_end"], kinds)
        await drag_onto_picture(app, tmp)
        return True
    finally:
        if cursor.x or cursor.y:
            u.SetCursorPos(cursor.x, cursor.y)
        await app.close()


async def drag_onto_picture(app, tmp):
    """从别的窗口拖文件到画面上：窗口程序挖空画面，拖放交给网页，松手或拖出窗口后恢复。"""
    exe = os.path.join(tmp, "dragsource.exe")
    sys.path.insert(0, HOST)
    from build import CSC
    r = subprocess.run([CSC, "/nologo", "/target:winexe", "/out:" + exe, "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                        os.path.join(os.path.dirname(os.path.abspath(__file__)), "dragsource.cs")], capture_output=True)
    if r.returncode:
        check("编译测试用拖放源", False, r.stdout.decode("utf-8", "replace")[-400:])
        return
    media = os.path.join(tmp, "拖进来的.mkv")
    shutil.copyfile(CHECK_VIDEO, media)
    wr = w.RECT()
    u.GetWindowRect(app.hwnd, ctypes.byref(wr))
    src = subprocess.Popen([exe, media, str(wr.right + 60), str(wr.top + 80)])
    try:
        hs = None
        for _ in range(100):
            hs = next((h for h in windows() if pid_of(h) == src.pid and u.IsWindowVisible(h)), None)
            if hs:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        u.GetWindowRect(hs, ctypes.byref(wr))
        source = ((wr.left + wr.right) // 2, (wr.top + wr.bottom) // 2)
        surface = u.GetParent(app.mpv_window())
        sx, sy, sw, sh = client(surface)
        pic = (sx + sw // 2, sy + sh // 2)
        await app.js("demo.events.length=0;window.__d=[];['dragenter','dragleave','drop'].forEach(t=>addEventListener(t,()=>__d.push(t)))")
        drags = "demo.events.filter(e=>e[0]==='window.drag').map(e=>e[1].active)"

        async def drag_in():
            u.SetCursorPos(*source)
            await asyncio.sleep(0.1)
            mouse(2)
            await asyncio.sleep(0.3)
            glide(*source, *pic)
            await asyncio.sleep(0.2)
            glide(*pic, pic[0] + 30, pic[1] + 20, 6)
            await asyncio.sleep(0.3)

        await drag_in()
        check("文件拖到画面上：画面整块挖空，页面收到 window.drag 和网页拖放事件",
              region(surface) == 1 and await app.js(drags) == [True] and "dragenter" in await app.js("__d"),
              (region(surface), await app.js(drags), await app.js("__d")))
        release()
        await asyncio.sleep(1.0)
        check("松手：走网页的 window.drop，画面恢复", region(surface) == 0 and await app.js(drags) == [True, False]
              and "drop" in await app.js("__d"), (region(surface), await app.js(drags), await app.js("__d")))
        await app.until("demo.play.title === '拖进来的.mkv'", 10)
        check("拖进来的文件开始播放", True)

        await app.js("demo.events.length=0;__d.length=0")
        await drag_in()
        glide(pic[0] + 30, pic[1] + 20, *source)
        await asyncio.sleep(0.4)
        check("还按着就拖出窗口：画面马上恢复", region(surface) == 0 and await app.js(drags) == [True, False],
              (region(surface), await app.js(drags)))
        release()
        await asyncio.sleep(0.3)
        src.kill()

        # 像从浏览器里拖视频链接（B 站封面也是这样带着链接）：同样挖空，链接落到网页上
        link = "https://www.bilibili.com/video/BV1xx411c7mD/"
        src = subprocess.Popen([exe, link, str(wr.left), str(wr.top)])
        for _ in range(100):
            hs = next((h for h in windows() if pid_of(h) == src.pid and u.IsWindowVisible(h)), None)
            if hs:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        await app.js("demo.events.length=0;__d.length=0;window.__links=[];"
                     "addEventListener('drop',e=>__links.push(e.dataTransfer.getData('text/uri-list')||e.dataTransfer.getData('text/plain')))")
        await drag_in()
        check("链接拖到画面上：画面同样挖空", region(surface) == 1 and await app.js(drags) == [True], (region(surface), await app.js(drags)))
        release()
        await asyncio.sleep(0.15)
        check("松手后先留一会儿，等网页处理完拖放再恢复画面", region(surface) == 1, region(surface))
        await asyncio.sleep(0.8)
        got = await app.js("__links")
        check("网页收到了链接，画面恢复", link in got and region(surface) == 0 and await app.js(drags) == [True, False],
              (got, region(surface), await app.js(drags)))
    finally:
        release()
        src.kill()


def host_check(tmp, name, main, *args):
    compiler = os.path.join(os.environ["WINDIR"], r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    exe = os.path.join(tmp, name + ".exe")
    refs = ["System.Drawing", "System.Windows.Forms", "System.Net.Http", "System.Web.Extensions"]
    webviews = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
    subprocess.run([compiler, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                    "/main:" + main, "/out:" + exe, *["/r:" + ref + ".dll" for ref in refs],
                    *["/r:" + os.path.join(host_bin(), name) for name in webviews],
                    *sorted(Path(HOST, "src").glob("*.cs")), Path(HOST, "tests", name + ".cs")], check=True)
    subprocess.run([exe, *args], check=True, timeout=32)


def dispatch(tmp):
    host_check(tmp, "dispatch", "DispatchChecks")
    check("放映窗与面板的事件分发、管道帧编码和大小限制", True)
    host_check(tmp, "pointer_zones", "PointerZones")
    check("指针感应带、客户区归一化、DPI 和移出清空", True)


def updates(tmp):
    host_check(tmp, "update_notice", "UpdateChecks", *(["--live"] if "--live" in sys.argv else []))
    check("更新版本排序、草稿、附件和打开发布页的限制", True)


def placement(tmp):
    compiler = os.path.join(os.environ["WINDIR"], r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    exe = os.path.join(tmp, "placement.exe")
    subprocess.run([compiler, "/nologo", "/target:exe", "/r:System.Drawing.dll",
                    "/out:" + exe, os.path.join(HOST, "src", "WindowPlacement.cs"),
                    os.path.join(HOST, "tests", "placement.cs")], check=True)
    subprocess.run([exe], check=True)
    check("多屏位置和 DPI 布局计算", True)


async def main():
    tmp = tempfile.mkdtemp(prefix="yqk-desktop-")
    try:
        if "--input" in sys.argv:
            await real_input(tmp)
        elif "--dual" in sys.argv:
            await dual(tmp)
        elif "--transition" in sys.argv:
            await transition(tmp)
        elif "--updates" in sys.argv:
            updates(tmp)
        elif "--dispatch" in sys.argv:
            dispatch(tmp)
        elif "--placement" in sys.argv:
            placement(tmp)
        elif "--layout-data" in sys.argv:
            await layout_data(tmp)
        else:
            placement(tmp)
            dispatch(tmp)
            updates(tmp)
            await layout(tmp)
            await sizes(tmp)
            await layout_data(tmp)
            await menus(tmp)
            await dual(tmp)
            await transition(tmp)
            await crash(tmp)
            await scales(tmp)
    finally:
        await asyncio.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n通过 %d，没通过 %d %s" % (passed, len(failed), failed or ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
