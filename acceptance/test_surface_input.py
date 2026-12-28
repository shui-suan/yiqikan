"""Directed Win32 messages to the test video surface only. No system mouse input."""
import asyncio
import ctypes
import tempfile
from ctypes import wintypes as w

from test_desktop import ROOT, click, fit, rig

u = rig.u
u.GetParent.argtypes = [w.HWND]
u.GetParent.restype = w.HWND
u.IsWindowEnabled.argtypes = [w.HWND]


async def check(app):
    await app.start()
    await app.until("document.querySelector('#yqk-seek')?.max > 30")
    await fit(app)
    await app.js("""window.last={}; window.gestures=[]; window.zones=[];
      chrome.webview.addEventListener('message',({data:m})=>{
        if (m.type==='playback.updated') last=m.payload;
        if (m.type==='window.gesture') gestures.push(m.payload);
        if (m.type==='window.pointer' && m.payload.active) zones.push(m.payload);
      });""")
    await app.until("last.pos>0 && last.height>0")
    mpv = app.mpv_window()
    assert mpv and not u.IsWindowEnabled(mpv)
    view = u.GetParent(mpv)
    assert view and rig.pid_of(view) == app.proc.pid

    def exposed(fx):
        # Match the host's real hit test. Posting a move through an unrelated
        # topmost window must not wake the player behind it.
        x, y, width, height = rig.client(view)
        point = w.POINT(x + round(fx * width), y + height // 2)
        return u.GetAncestor(u.WindowFromPoint(point), 2) == app.hwnd

    def send(msg, fx=0.5, delta=0, held=False, modifiers=0, target=view):
        assert rig.pid_of(target) == app.proc.pid
        x, y, width, height = rig.client(target)
        pt = (round(fx * width), height // 2)
        if msg == 0x20a:     # WM_MOUSEWHEEL uses screen coordinates
            pt = x + pt[0], y + pt[1]
        packed = (pt[0] & 65535) | ((pt[1] & 65535) << 16)
        flags = ((delta & 65535) << 16 | modifiers) if delta else int(msg == 0x201 or held)
        if not u.PostMessageW(target, msg, flags, packed):
            raise ctypes.WinError()

    async def buttons(count):
        for _ in range(40):
            found = rig.floats(app.hwnd)
            if len(found) == count:
                return found
            await asyncio.sleep(.05)
        raise AssertionError((count, rig.floats(app.hwnd)))

    async def tap():
        send(0x201)
        await asyncio.sleep(.045)
        send(0x202)

    async def wheel():
        start = await app.js("[last.brightness,last.volume]")
        send(0x20a, .2, 120)
        await app.until("last.brightness===" + str(start[0] + 5), 3)
        send(0x20a, .8, -120)
        await app.until("last.volume===" + str(start[1] - 5), 3)
        assert await app.js("last.brightness===" + str(start[0] + 5))
        assert await app.js("gestures.at(-2).x<0.5 && gestures.at(-1).x>0.5")
        assert await app.js("gestures.slice(-2).every(g=>!g.shift && !g.ctrl)")
        # Use only the key flags carried by each event, never issue system keystrokes.
        send(0x20a, .8, -120, modifiers=4)       # MK_SHIFT maps the right half to brightness too
        await app.until("gestures.at(-1).shift && !gestures.at(-1).ctrl && last.brightness===" + str(start[0]), 3)
        send(0x20a, .8, -120, modifiers=8)       # MK_CONTROL must not change either property
        await app.until("gestures.at(-1).ctrl && !gestures.at(-1).shift", 3)
        await asyncio.sleep(.25)
        assert await app.js("[last.brightness,last.volume]") == [start[0], start[1] - 5]
        print("PASS left brightness, right volume, event-local Shift and Ctrl")

    # Ordinary windows have no fullscreen pointer poller. Send a real WM_MOUSEMOVE
    # to the video surface after the WebView cut-outs have disappeared.
    locks = "document.querySelectorAll('[data-tool=lock][data-float]')"
    no_bars = "!document.querySelector('#yqk-deck').offsetWidth && !document.querySelector('#yqk-header').offsetWidth"
    before_lock = await fit(app)
    await app.until("![...%s].some(el=>el.offsetWidth)" % locks, 5)
    if not exposed(.02):
        # Reposition only our test window, preserving size, focus and z-order.
        if not u.SetWindowPos(app.hwnd, None, 20, 80, 0, 0, 0x15):
            raise ctypes.WinError()
        await asyncio.sleep(.2)
    assert exposed(.02), "test window left edge is covered"
    await app.js("zones.length=0")
    # The ordinary single window keeps its deck visible. Exercise the explicit
    # edge signal, independent of the immersive player's bottom-only policy.
    send(0x200, .02)
    await app.until("zones.some(p=>p.left)", 3)
    await app.until("[...%s].filter(el=>el.offsetWidth).length===2" % locks, 3)
    await buttons(3)
    await click(app, "#yqk-btn-lock-right")
    await app.until(no_bars, 3)
    locked_size = await fit(app)
    await app.until("![...%s].some(el=>el.offsetWidth)" % locks, 5)
    await buttons(0)
    assert rig.region(view) == 0
    # The side panel occupies the right edge of this single window. With the
    # screen locked, even an interior move must bring back just the locks.
    await app.js("zones.length=0")
    interior = next((fx for fx in (.72, .5, .34, .22) if exposed(fx)), None)
    assert interior is not None, "test window interior is covered"
    send(0x200, interior)
    await app.until("zones.some(p=>p.inside && !p.left && !p.right && !p.bottom && !p.top)", 3)
    await app.until("[...%s].filter(el=>el.offsetWidth).length===2" % locks, 3)
    assert await fit(app) == locked_size and await app.js(no_bars)
    assert rig.region(view) == 0        # 锁是贴在画面上的，不再挖洞
    left_lock = (await buttons(2))[0]
    initial = await app.js("[last.brightness,last.volume]")
    send(0x20a, .25, -120, modifiers=4, target=left_lock[0])
    await app.until("gestures.at(-1)?.kind==='wheel' && gestures.at(-1).shift && gestures.at(-1).x<0.5", 3)
    await asyncio.sleep(.25)
    assert await app.js("[last.brightness,last.volume]") == initial
    rig.press_float(left_lock, "left")
    await app.until("!document.querySelector('#yqk-shell').classList.contains('locked')", 3)
    assert await fit(app) == before_lock
    print("PASS normal window: move over mpv restores both lock buttons only, idle fades them")
    await wheel()
    kinds = "gestures.map(g=>g.kind).join()"
    await app.js("gestures.length=0")
    await tap()
    await app.until("last.paused", 3)
    assert await app.js(kinds) == "down,up,tap", await app.js(kinds)
    await tap()
    await app.until("!last.paused", 3)
    # A drag is neither a tap nor a hold, yet the page still hears the release.
    await app.js("gestures.length=0")
    send(0x201, .4)
    for fx in (.45, .5, .6):
        send(0x200, fx, held=True)
        await asyncio.sleep(.03)
    send(0x202, .6)
    await app.until(kinds + "==='down,up'", 3)
    await asyncio.sleep(.5)
    assert await app.js(kinds) == "down,up", await app.js(kinds)
    assert not await app.js("last.paused")
    await app.js("gestures.length=0")
    send(0x201)
    try:
        await app.until("last.rate===2 && !document.querySelector('#yqk-boost').hidden", 3)
    finally:
        send(0x202)
    await app.until("last.rate===1 && document.querySelector('#yqk-boost').hidden", 3)
    assert await app.js(kinds) == "down,hold_start,up,hold_end", await app.js(kinds)
    print("PASS tap, hold, drag and release")
    await tap()
    await tap()
    await app.until("document.querySelector('#yqk-shell').classList.contains('cinema')", 4)
    await asyncio.sleep(.4)
    assert not await app.js("last.paused")
    await wheel()
    await click(app, "#yqk-btn-lock")
    await app.until("document.querySelector('#yqk-shell').classList.contains('locked')")
    before = await app.js("[last.brightness,last.volume,last.rate,last.paused]")
    send(0x20a, .2, 120)
    send(0x20a, .8, 120)
    await tap()
    await asyncio.sleep(.45)
    assert await app.js(no_bars)
    assert before == await app.js("[last.brightness,last.volume,last.rate,last.paused]")
    await click(app, "#yqk-btn-lock")
    await tap()
    await tap()
    await app.until("!document.querySelector('#yqk-shell').classList.contains('cinema')", 4)
    print("PASS double click without pause, fullscreen controls and lock")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-input-", ignore_cleanup_errors=True) as tmp:
        app = rig.App(tmp, name="surface", ui=str(ROOT / "desktop/app"), args=[rig.CHECK_VIDEO], scale=1)
        try:
            await check(app)
        except Exception:
            if app.cdp:
                print(await app.js("({last:window.last,gestures:window.gestures})"))
            raise
        finally:
            if hasattr(app, "hwnd"):
                await app.close()
            elif hasattr(app, "proc") and app.proc.poll() is None:
                app.proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
