"""联机实测：两个本机客户端、四个 WebView2、两份 mpv 和同包的独立房间服。

从双窗网页桥接 API 发送，断言对端网页实际收到的事件。使用临时解压的
客户端自带测试片，不读取日用配置、媒体和剪贴板，不依赖具体的动画实现。
"""
import asyncio
import json
from pathlib import Path
import tempfile

from test_desktop_dual import action, click, connection, pages, released, rig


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
                if(m.type==='playback.updated'&&!m.payload.paused)window.clock=m.payload.pos-Date.now()/1000;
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
    await player.until("room.current && !room.private && last.ready", 8)
    if await player.js("room.playback.paused"):
        await action(player, "ctrl-toggle")
    await player.until("!last.paused && last.pos>.5", 6)
    await action(guest, "room-back")
    await viewer.until("last.ready && !last.paused && last.dur>10 && last.pos>0", 10)
    await player.until("!last.paused && last.pos>1.2", 6)
    print("PASS waiting guest joins same film")


async def verify(host, player, guest, viewer):
    all_pages = (host, player, guest, viewer)
    await host.js("hallCall('look',{look:{kind:'cat',hue:28}})")
    await guest.js("hallCall('look',{look:{kind:'mochi',hue:356}})")
    for page in all_pages:
        await page.until("room.members.every(m=>m.look?.kind===(m.name==='小橘'?'cat':'mochi'))", 6)
    start = await player.js("last.pos")
    # Five consecutive passes trigger the popcorn shower. Both surfaces
    # can initiate a pass, but each must receive exactly one reflection.
    passes = ((player, "阿蓝"), (guest, "小橘"), (host, "阿蓝"),
              (viewer, "小橘"), (player, "阿蓝"))
    for i, (page, name) in enumerate(passes):
        response = await page.js("gesture('popcorn',{to:%s})" % json.dumps(name))
        assert response["sent"]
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
    pos = [await p.js("last.pos") for p in (player, viewer)]
    elapsed = min(pos) - start
    # 进度一秒只报一次，两边报的时刻会错开，按收到的时刻折算才是真实差距。
    gap = abs(await player.js("clock") - await viewer.js("clock"))
    assert elapsed > 5 and gap < .25, (start, pos, gap)
    print(f"PASS live pointer after {elapsed:.2f}s of continuous playback, {gap * 1000:.0f} ms apart")
    await viewer.js("hallCall('private',{})")
    await viewer.until("room.private")
    before = await viewer.js("hallEvents.length")
    assert not (await viewer.js("gesture('point',{on:true,pts:[[.2,.6]]})"))["sent"]
    assert (await player.js("gesture('point',{on:true,pts:[[.4,.2]]})"))["sent"]
    await player.js("gesture('laugh')")
    await viewer.until("hallEvents.at(-1).a==='laugh'")
    assert await viewer.js("hallEvents.length") == before + 1
    for p in all_pages:
        errors = await p.js("problems")
        assert not errors, errors
    print("PASS no pointer leaks in personal playback and no script errors")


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
