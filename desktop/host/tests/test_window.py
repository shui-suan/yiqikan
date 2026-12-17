# -*- coding: utf-8 -*-
"""桌面窗口 + 真 mpv 的自动测试。窗口不抢前台，只拍自己的窗口。

    python tests/test_window.py            全部自动项目
    python tests/test_window.py --input    只测真实鼠标键盘（等电脑空闲 20 秒才开始，大约占用 8 秒）
"""
import asyncio
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rig import CHECK_VIDEO, App, click, client, idle_seconds, json, key, pid_of, press, release, u, w, wheel, windows  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
passed, failed = 0, []


def check(name, ok, extra=""):
    global passed
    if ok:
        passed += 1
    else:
        failed.append(name)
    print(("  好  " if ok else "  坏  ") + name + ("" if ok else "    " + str(extra)))


async def ready(app):
    await app.start()
    await app.until("window.demo && demo.state && demo.state.bridge", 30)
    r = await app.js("demo.client.request('open',{input:%s})" % json.dumps(CHECK_VIDEO))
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
        await asyncio.sleep(0.8)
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
        r = await app.js("demo.client.request('open',{input:%s})" % json.dumps(CHECK_VIDEO))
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
        check("按住画面报长按、松开报结束，不再算单击", kinds == ["hold_start", "hold_end"], kinds)
        return True
    finally:
        if cursor.x or cursor.y:
            u.SetCursorPos(cursor.x, cursor.y)
        await app.close()


async def main():
    tmp = tempfile.mkdtemp(prefix="yqk-desktop-")
    try:
        if "--input" in sys.argv:
            await real_input(tmp)
        else:
            await layout(tmp)
            await crash(tmp)
            await scales(tmp)
    finally:
        await asyncio.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n通过 %d，没通过 %d %s" % (passed, len(failed), failed or ""))
    sys.exit(1 if failed else 0)


asyncio.run(main())
