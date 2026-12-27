"""联机实测：两个本机客户端、四个 WebView2、两份 mpv 和同包的独立房间服。

从双窗网页桥接 API 发送，断言对端网页实际收到的事件。使用临时解压的
客户端自带测试片，不读取日用配置、媒体和剪贴板，不依赖具体的动画实现。
"""
import asyncio
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import tempfile

from queue_adapter import SRC  # select this checkout's IPC client
from test_desktop_dual import action, click, connection, pages, released, rig
from yqk.mpvipc import MpvIpc


async def boot(app):
    rig.HOST = app.host_dir
    app.settings["windows"] = "dual"
    folder = Path(app.config).parent
    data = Path(app.data)
    data.mkdir(exist_ok=True)
    (data / "window.json").write_text('{"check_updates":false}', encoding="utf8")
    with (folder / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
        f.write("\nao=null\n")
    await app.start()
    player = await pages(app)
    for page in (app, player):
        await page.js("""window.hallEvents=[];window.problems=[];window.seq=200000;
            window.addEventListener('error',e=>problems.push(e.message));
            window.addEventListener('unhandledrejection',e=>problems.push(String(e.reason)));
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='plugin.event'&&m.payload.name==='room.act')hallEvents.push(m.payload.data);
            });
            window.hallRequest=(type,payload)=>new Promise((resolve,reject)=>{
                const id=++window.seq, w=chrome.webview;
                let timer;
                function done({data:m}){
                   if(m.id!==id)return;
                   w.removeEventListener('message',done);clearTimeout(timer);
                   if(m.ok)resolve(m.data);
                   else reject(new Error(m.error.code));
                }
                w.addEventListener('message',done);
                timer=setTimeout(()=>reject(new Error(type+" timeout")),4500);
                w.postMessage({id,type,payload});
            });
            window.hallCall=(key,args)=>hallRequest('plugin.call',{plugin_id:'sync',action:'room.'+key,
                    args:{room_session:room.room_session,...args}});
            window.gesture=(a,extra)=>hallCall("act",{a,...extra});""")
    return player


async def join(host, player, guest, viewer, settings):
    await player.until("last.ready&&last.dur>10", 15)
    if not await player.js("last.paused"):
        await action(player, "ctrl-toggle")
    await player.until("last.paused", 5)
    await action(host, "drawer-create")
    await click(host, "#yqk-drawer [name=network][value=server] + span")
    await host.js("""{const f=q('#yqk-form-create');
        for(const [key,value] of Object.entries(%s))f.elements[key].value=value;
        q('#yqk-create-room').value='观影小屋';q('#yqk-create-nick').value='小橘';
        f.requestSubmit()}""" % json.dumps(settings))
    await host.until("!!q('#yqk-drawer .yqk-invite-box span')", 15)
    invite = await host.js("q('#yqk-drawer .yqk-invite-box span').textContent")
    await action(host, "drawer-close")
    await action(guest, "drawer-join")
    await guest.js("""{q('#yqk-join-nick').value='阿蓝';q('#yqk-join-invite').value=%s;
        q('#yqk-form-join').requestSubmit()}""" % json.dumps(invite))
    for p in (host, player, guest, viewer):
        await p.until("room.hall && room.connected && room.members.length===2", 12)
    print("PASS server, two independent users, four real WebView2 pages")
    await action(host, "drawer-share-current")
    await action(host, "share-now")
    await guest.until("room.waiting && !!q('#yqk-stage-banner.waiting [data-act=room-back]')?.offsetWidth", 8)
    # First selection: wait for the matching room clock, not just the playlist.
    await player.until("room.current && !room.private && !room.loading && last.ready && room.playback?.rev>0", 8)
    if await player.js("room.playback.paused"):
        await action(player, "ctrl-toggle")
    await player.until("!last.paused && last.pos>.5", 6)
    await action(guest, "room-back")
    await viewer.until("last.ready && !last.paused && last.dur>10 && last.pos>0", 10)
    await player.until("!last.paused && last.pos>1.2", 6)
    print("PASS waiting guest joins same film")


def player_pipe(page):
    """Only this temporary host's mpv. Never query the user's other players."""
    prefix = "yiqikan-desktop-%d-" % page.proc.pid
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.FindFirstFileW.restype = wintypes.HANDLE
    file = wintypes.WIN32_FIND_DATAW()
    search = k.FindFirstFileW(rf"\\.\pipe\{prefix}*", ctypes.byref(file))
    if search == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    k.FindClose(wintypes.HANDLE(search))
    assert file.cFileName.startswith(prefix)
    return MpvIpc(rf"\\.\pipe\{file.cFileName}")


async def positions(*clients):
    # Playback events from independent UI clocks can be almost a second
    # apart even on the same frame. Sample the two players concurrently.
    pipes = [player_pipe(client) for client in clients]
    try:
        await asyncio.gather(*(p.connect(timeout=3) for p in pipes))
        pids = await asyncio.gather(*(p.get("pid") for p in pipes))
        assert pids == [rig.pid_of(page.mpv_window()) for page in clients]
        return await asyncio.gather(*(p.get("time-pos") for p in pipes))
    finally:
        for p in pipes:
            p.close()


async def verify(host, player, guest, viewer):
    all_pages = (host, player, guest, viewer)
    await host.js("hallCall('look',{look:{kind:'cat',hue:28}})")
    await guest.js("hallCall('look',{look:{kind:'mochi',hue:356}})")
    for page in all_pages:
        await page.until("room.members.every(m=>m.look?.kind===(m.name==='小橘'?'cat':'mochi'))", 6)
    start = max(await positions(player, viewer))
    # Five consecutive passes trigger the popcorn shower. Both surfaces
    # can initiate a pass, but each must receive exactly one reflection.
    passes = ((player, "阿蓝"), (guest, "小橘"), (host, "阿蓝"),
              (viewer, "小橘"), (player, "阿蓝"))
    for i, (page, name) in enumerate(passes):
        if not i:
            assert (await page.js("gesture('popcorn',{to:%s})" % json.dumps(name)))["sent"]
        elif page in (guest, host):
            button = "q('#yqk-hall-quick [data-hall-act=popcorn]')"
            await page.until(f"{button}?.classList.contains('returning') && {button}.offsetWidth>0", 4)
            assert await page.js(button + ".getAttribute('aria-label')") == "回传给" + name
            await page.js(button + ".click()")
        else:
            await page.js("""document.body.dispatchEvent(new KeyboardEvent("keydown",
                {key:"5",code:"Digit5",bubbles:true,cancelable:true}))""")
        for p in all_pages:
            await p.until(f"hallEvents.length==={i + 1}", 4)
        await asyncio.sleep(1.26)
    for page in all_pages:
        assert await page.js("hallEvents.every(m=>m.room_session===room.room_session)")
        assert await page.js("hallEvents.map(m=>m.relay||1).join(',')==='1,2,3,4,5'")
        assert await page.js("hallEvents.map(m=>m.to).join(',')==='阿蓝,小橘,阿蓝,小橘,阿蓝'")
    print("PASS both-way targeted throws and x5 relay, one event per window")
    res = await player.js("gesture('point',{on:true,pts:[[.31,.2],[.6,.46]],room_item_id:room.current.id})")
    assert res["sent"], res
    await viewer.until("hallEvents.at(-1).pts?.[1]?.[0]===.6")
    await player.js("gesture('point',{on:false})")
    await viewer.until("hallEvents.at(-1).on===false")
    # 逗朋友：对方两扇窗口都收到，放映窗转给舞台，自己这边不再演一遍
    for p in (player, viewer):
        await p.js("""window.teased=[];window.teaseLine=new BroadcastChannel('yqk.hall');
            teaseLine.onmessage=({data})=>{if(data.t==='tease')teased.push([data.from,data.to])}""")
    assert (await player.js("gesture('tease',{to:'阿蓝'})"))["sent"]
    for p in all_pages:
        await p.until("hallEvents.at(-1).a==='tease' && hallEvents.at(-1).to==='阿蓝'", 4)
    await viewer.until("teased.join('|')==='小橘,阿蓝'", 4)
    assert await player.js("teased.length") == 0
    print("PASS teasing a friend reaches the other stage once and never echoes")
    pos = await positions(player, viewer)
    elapsed = min(pos) - start
    gap = abs(pos[0] - pos[1])
    assert elapsed > 5 and gap < .25, (start, pos, gap)
    print(f"PASS live pointer after {elapsed:.2f}s of continuous playback, {gap * 1000:.0f} ms apart", pos)
    await viewer.js("hallCall('private',{})")
    await viewer.until("room.private")
    before = await viewer.js("hallEvents.length")
    assert not (await viewer.js("gesture('point',{on:true,pts:[[.2,.6]]})"))["sent"]
    assert (await player.js("gesture('point',{on:true,pts:[[.4,.2]]})"))["sent"]
    await player.js("gesture('laugh')")
    await viewer.until("hallEvents.at(-1).a==='laugh'")
    assert await viewer.js("hallEvents.length") == before + 1
    print("PASS no pointer leaks in personal playback")

    # The guest may be paused on the last video frame before mpv emits its
    # own EOF. Observe both real stage messages, then replay from the start.
    for p in (player, viewer):
        await p.js("""window.tickets=[];
            window.watchScreen=new BroadcastChannel("yqk.hall");
            watchScreen.onmessage=({data})=>{if(data.t==="ticket")tickets.push(data)}""")
    await viewer.js("hallCall('back',{})")
    await viewer.until("!room.private && !room.waiting && !room.loading && last.ready", 6)
    await player.js("hallRequest('control.seek',{pos:last.dur-2.5,scope:'room'})")
    for page in (player, viewer):
        await page.until("room.playback?.ended === true && room.playback.paused", 10)
        await page.until("tickets.at(-1)?.counts?.some(([n,tag])=>tag==='最高接力' && n==='×5')", 7)
        assert await page.js("tickets.filter(t=>t.title).length") == 1
    # C turns the stub into a picture. The overlay draws it, the player page
    # copies it. The real clipboard stays untouched.
    for page in (player, viewer):
        assert await page.js("isSecureContext && ClipboardItem.supports('image/png')")
        await page.js("""window.copied=[];
            navigator.clipboard.write=async items=>{copied.push(await createImageBitmap(await items[0].getType('image/png')))};
            document.dispatchEvent(new KeyboardEvent('keydown',{key:'c',bubbles:true}))""")
        await page.until("copied.length===1", 4)
        width, height = await page.js("[copied[0].width,copied[0].height]")
        assert width >= 400 and height >= 300, (width, height)
    print("PASS C copies the end ticket as a picture drawn by the overlay")
    await player.js("hallRequest('control.play',{scope:'room'})")
    for page in (player, viewer):
        await page.until("!room.playback?.ended && !last.paused && last.pos<5 && tickets.at(-1)?.title===''", 6)
        await page.js("watchScreen.close()")
    print("PASS both end tickets include x5 once and disappear together on replay")
    for p in all_pages:
        errors = await p.js("problems")
        assert not errors, errors
    print("PASS no script errors")


async def run(tmp):
    old_host = rig.HOST
    host, guest = released(tmp)
    try:
        player = await boot(host)
        viewer = await boot(guest)
        async with connection("server", tmp) as settings:
            await join(host, player, guest, viewer, settings)
            await verify(host, player, guest, viewer)
    finally:
        rig.HOST = old_host
        for page in (guest, host):
            if getattr(page, "hwnd", None):
                await page.close()
            elif getattr(page, "proc", None) and page.proc.poll() is None:
                page.proc.terminate()
                page.proc.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-hall-peers-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
