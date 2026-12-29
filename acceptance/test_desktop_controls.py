"""Test a local mpv + WebView2 process, without sending system-wide mouse or key events."""
import asyncio
import ctypes
from ctypes import wintypes
import os
import subprocess
import tempfile
from pathlib import Path

from test_desktop import ROOT, click, fit, rig


async def check(app):
    await app.start()
    await app.until("document.querySelector('#yqk-seek')?.max > 30")
    await app.js("""window.last={};window.errors=[];window.qualities=null;
        chrome.webview.addEventListener('message',({data:m})=>{
          if(m.type==='playback.updated')last=m.payload;
          if(m.error) errors.push(m.error.code);
          if(m.data?.tracks)qualities=m.data;
        });
        window.find=s=>document.querySelector(s);
        window.range=(sel,v)=>{const i=find(sel);i.value=v;i.dispatchEvent(new Event('input',{bubbles:true}));}
        """)
    await app.until("last.pos>0 && last.height>0")
    initial = await fit(app)
    assert await app.js("!find('#yqk-header [data-act=drawer-open]') && !!find('#yqk-deck [data-act=drawer-open]')")

    async def tool(name):
        await click(app, "#yqk-btn-" + name)

    async def shot(name):
        if os.getenv("YQK_TEST_SHOTS"):
            await asyncio.sleep(.25)
            app.shot().save(str(Path(os.environ["YQK_TEST_SHOTS"]) / (name + ".png")))

    await tool("toggle")
    await app.until("last.paused")
    await tool("rate")
    assert await app.js("last.rate===1")
    await shot("rate")
    await click(app, '[data-rate="1.5"]')
    await app.until("last.rate===1.5")
    await tool("rate")
    await click(app, '[data-rate="1"]')
    await app.until("last.rate===1")
    await tool("volume")
    await app.js("range('#adjust-volume',40)")
    await app.until("last.volume===40")
    await click(app, "[data-action=reset]")
    await app.until("last.muted")
    await app.js("find('#yqk-btn-volume').dispatchEvent(new WheelEvent('wheel',{deltaY:-100,bubbles:true}))")
    await app.until("last.volume===45 && !last.muted")
    await tool("brightness")
    await app.js("range('#adjust-brightness',20)")
    await app.until("last.brightness===20")
    await app.js("find('#yqk-btn-brightness').dispatchEvent(new WheelEvent('wheel',{deltaY:100,bubbles:true}))")
    await app.until("last.brightness===15")
    await click(app, "[data-action=reset]")
    await app.until("last.brightness===0")
    await tool("brightness")
    print("PASS open placement, rate menu, volume and brightness, wheel, mute and reset")
    # The key sheet sits in the middle of mpv's own window. Compare pixels near
    # its edges with the card colour: a missing cut-out would show the film.
    # Sample inside the client area, a tall sheet has a scrollbar at its edge.
    press = "document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'?',bubbles:true,cancelable:true}))"
    await app.js(press)
    await app.until("!!find('#yqk-tools.is-keys .key-group')?.offsetWidth", 3)
    await asyncio.sleep(.5)
    card = await app.js("""(()=>{const e=find('#yqk-tools'),r=e.getBoundingClientRect(),v=find('#video-slot').getBoundingClientRect(),k=devicePixelRatio;
        const c=document.createElement('canvas').getContext('2d');c.fillStyle=getComputedStyle(find('#yqk-tools')).backgroundColor;c.fillRect(0,0,1,1);
        return {ink:[...c.getImageData(0,0,1,1).data].slice(0,3),over:r.left>v.left&&r.right<v.right&&r.top>v.top,
          at:[[r.left+6,r.top+r.height/2],[r.left+e.clientLeft+e.clientWidth-5,r.top+r.height/2],[r.left+r.width/2,r.top+6]].map(p=>p.map(n=>Math.round(n*k)))}})()""")
    frame = app.shot()
    seen = [frame.at(*point) for point in card["at"]]
    assert card["over"] and all(max(abs(a - b) for a, b in zip(rgb, card["ink"])) <= 3 for rgb in seen), (card, seen)
    await shot("keys")
    await app.js(press)
    await app.until("find('#yqk-tools').hidden")
    print("PASS key sheet cut out of the native picture, one key opens and closes it")
    await tool("quality")
    await app.until("qualities!==null")
    tracks = await app.js("qualities.tracks")
    assert len(tracks) == 2, tracks
    assert set().union(*tracks) <= {"id", "height", "width", "selected", "fps", "bitrate", "codec"}
    other = next(t for t in tracks if not t["selected"])
    print("Detected video tracks", tracks)
    await shot("quality")
    await click(app, "#quality-rows [aria-pressed=false]")
    await app.until("last.vid===%d && last.height===%d" % (other["id"], other["height"]), 5)
    assert await app.js("last.paused && !errors.length")
    print("PASS selected real video track without unpausing")
    await tool("sub")
    if not await app.js("!!find('#adjust-opacity')"):
        await click(app, "[data-action=plugin]")
    await app.until("!!find('#adjust-opacity')")
    await app.js("range('#adjust-opacity',60);range('#adjust-size',36)")
    await shot("danmaku")
    await click(app, "[data-action=apply]")
    await app.until("find('#yqk-tools').hidden")
    await tool("sub")
    assert await app.js("find('#adjust-opacity').value==='60' && find('#adjust-size').value==='36'")
    await click(app, "[data-action=plugin]")
    await app.until("!find('#adjust-opacity')")
    await click(app, "[data-action=plugin]")
    await app.until("find('#adjust-opacity')?.value==='60'")
    await tool("sub")
    print("PASS danmaku settings restored after disable/enable")
    await app.until("find('#yqk-toast').hidden", 6)
    ear = "#yqk-side-ear[data-act=toggle-fold][data-float]"
    for name in ["wide", "fs", "pip"]:
        await tool(name)
        await app.until("find('#yqk-shell').classList.contains('cinema')")
        if name == "pip":
            await app.until("innerWidth<500")
            for _ in range(20):             # 页面可能比窗口先知道自己变小了
                if rig.u.GetWindowLongW(app.hwnd, -20) & 8:
                    break
                await asyncio.sleep(.05)
            assert rig.u.GetWindowLongW(app.hwnd, -20) & 8  # WS_EX_TOPMOST
        if name == "wide":
            await click(app, ear)
            await app.until("find('#yqk-side').clientWidth>0")
        else:
            # Fullscreen and PiP leave both edges available for the lock controls.
            assert await app.js("!!find('%s') && !find('%s').offsetWidth" % (ear, ear)), name
            assert await app.js("!find('#yqk-header [data-act=toggle-fold]') && !find('#yqk-side').offsetWidth")
        await shot(name)
        before = await fit(app)
        # The workstation can be in use. Move only our test window out of the way
        # for the idle interval, then feed it a pointer event through the host API.
        bounds = wintypes.RECT()
        assert rig.u.GetWindowRect(app.hwnd, ctypes.byref(bounds))
        assert rig.u.SetWindowPos(app.hwnd, None, -24000, -24000, 0, 0, 0x15)
        await app.until("!find('#yqk-header').offsetHeight && !find('#yqk-deck').offsetHeight && !find('#yqk-side').offsetWidth", 8)
        assert before == await fit(app)
        assert rig.u.SetWindowPos(app.hwnd, None, bounds.left, bounds.top, 0, 0, 0x15)
        await app.js("chrome.webview.dispatchEvent(new MessageEvent('message',{data:{event:true,type:'window.pointer',payload:{active:true}}}))")
        await app.until("!!find('#yqk-deck').offsetHeight", 3)
        assert bool(await app.js("find('%s').offsetWidth" % ear)) == (name == "wide")
        await tool(name)
        await app.until("!find('#yqk-shell').classList.contains('cinema')")
        await app.until("!!find('%s').offsetWidth" % ear)
        assert await fit(app) == initial
        assert not rig.u.GetWindowLongW(app.hwnd, -20) & 8
        assert await app.js("last.paused && !errors.length")
        print("PASS hide, wake, restore size and position:", name, before)


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-controls-", ignore_cleanup_errors=True) as tmp:
        extra = Path(tmp) / "second.mkv"
        subprocess.run([rig.MPV, "--no-config", "--load-scripts=no", "--no-audio", "--frames=300",
                        "--ovc=libx264", "--ovcopts=preset=ultrafast", "--of=matroska", "--o=" + str(extra),
                        "av://lavfi:testsrc=size=320x180:rate=5:duration=60"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        app = rig.App(tmp, name="controls", ui=str(ROOT / "desktop/app"), args=[rig.CHECK_VIDEO], scale=1)
        with (Path(app.dir) / "portable_config/mpv.conf").open("a", encoding="utf8") as f:
            f.write("external-file=" + extra.as_posix() + "\n")
        try:
            await check(app)
        except Exception:
            if app.cdp:
                print(await app.js("({last:window.last,errors:window.errors,ui:document.body.innerText.slice(-380)})"))
            raise
        finally:
            if hasattr(app, "hwnd"):
                await app.close()
            elif hasattr(app, "proc") and app.proc.poll() is None:
                app.proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
