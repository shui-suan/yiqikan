"""真窗口看直播：两个客户端、四个页面、两份 mpv 和同包的房间服，片源是本机滚动 HLS。

不连第三方网站，不读日用配置。协议和断流恢复由 test_room_live.py 验收，这里只看界面。
"""
import asyncio
import json
import os
import tempfile
from argparse import Namespace
from pathlib import Path

import test_hall_peers as peers
from test_desktop_dual import action
from test_room_live import RollingStream, generate

LOOK = """(()=>{const s=q('#yqk-shell'),show=e=>!!q(e)&&q(e).checkVisibility({visibilityProperty:true});
  return {live:s.classList.contains('is-live'),state:q('#yqk-deck').dataset.live||'',text:q('#yqk-live').textContent,
    hall:s.classList.contains('hall-room'),vod:['#yqk-btn-back10','#yqk-btn-fwd10','#yqk-btn-rate','.yqk-stamp','#yqk-seek'].some(show),
    busy:q('#yqk-btn-live').disabled,box:['x','y','width','height'].map(k=>Math.round(q('#video-slot').getBoundingClientRect()[k]))}})()"""


async def key(page, name):
    await page.js("""document.body.dispatchEvent(new KeyboardEvent('keydown',{key:%s,code:%s,bubbles:true,cancelable:true}))"""
                  % (json.dumps(name), json.dumps(name)))


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.4)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("live-" + name + ".png")))


async def verify(host, player, guest, viewer):
    both, every = (player, viewer), (host, player, guest, viewer)
    # The guest can decode the first frame before the hall's first layout.
    # Compare two seated views, never the undecorated startup viewport.
    for p in both:
        await p.until("last.ready && q('#yqk-shell').classList.contains('hall-room') && "
                      "!!q('#video-slot').style.margin && q('#video-slot').offsetWidth > 0", 5)
    before = [await p.js(LOOK) for p in both]
    assert all(v["hall"] and not v["live"] and v["vod"] for v in before), before
    first = await player.js("room.current.id")
    with tempfile.TemporaryDirectory(prefix="yqk-live-") as tmp:
        root = Path(tmp)
        await asyncio.to_thread(generate, root, 2)
        stream = RollingStream(root, Namespace(window=3, segment_seconds=2, media_delay_ms=0, lost_segment=False))
        server = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
        async with server:
            url = "http://127.0.0.1:%d/live.m3u8" % server.sockets[0].getsockname()[1]
            await host.js("""void hallRequest('open',{input:%s,add_to_queue:false,trust_once:true,trust_host:'127.0.0.1'}).catch(()=>{})"""
                          % json.dumps(url))
            await player.until("last.live===true && last.ready && last.dur===null", 15)
            assert not await viewer.js("last.live")
            await action(host, "drawer-share-current")
            await action(host, "share-now")
            # 朋友这边按平时的规矩，先确认陌生域名
            await guest.until("room.untrusted && !!q('[data-act=room-trust]')?.offsetWidth", 10)
            assert not await viewer.js("last.live")
            await action(guest, "room-trust")
            for p in both:
                try:
                    await p.until("last.live===true && last.ready && room.playback?.live===true && !room.private", 15)
                except AssertionError:
                    print("现场", [await x.js("({live:last.live,ready:last.ready,paused:last.paused,loading:last.loading,entry:last.entry,pb:room.playback,private:room.private,waiting:room.waiting,failed:room.failed,untrusted:!!room.untrusted,current:room.current?.uri})") for x in both])
                    raise
            # 房间换片后先停着等人，和点播一样由大家按播放
            if await player.js("room.playback.paused"):
                await action(player, "ctrl-toggle")
            for p in both:
                await p.until("last.live && last.ready && !last.paused", 15)
                await p.until("q('#yqk-deck').dataset.live==='on'", 5)
            now = [await p.js(LOOK) for p in both]
            assert all(v["live"] and v["text"] == "直播" and v["hall"] and not v["vod"] and not v["busy"] for v in now), now
            assert [v["box"] for v in now] == [v["box"] for v in before], ("live layout", before, now)
            for p in (host, guest):
                assert await p.js("!!q('.yqk-mini-bar [data-act=ctrl-live]') && !q('.yqk-mini-bar [data-act=ctrl-back10]')"), "panel"
            await shot(player, "hall")
            await shot(host, "panel")
            print("通过  两边都认出直播，播控换成标记和回到最新，画面位置不变")

            await key(viewer, "ArrowRight")
            await viewer.until("q('#yqk-meter')?.textContent.includes('直播不能快进快退')", 2)
            for p in both:
                await p.js("""window.looks=[];new MutationObserver(()=>{const on=q('#yqk-shell').classList.contains('is-live');
                    if(looks.at(-1)!==on)looks.push(on)}).observe(q('#yqk-shell'),{attributeFilter:['class'],subtree:true})""")
            old = [await p.js("last.entry") for p in both]
            await key(viewer, "End")
            await viewer.until("q('#yqk-deck').dataset.live==='linking'", 2)
            await viewer.until("last.entry!==%d && last.live && last.ready && q('#yqk-deck').dataset.live==='on'" % old[1], 12)
            assert await player.js("last.entry") == old[0], "one viewer's reconnect moved the host"
            assert await viewer.js("!looks.includes(false)"), "film controls flashed while reconnecting"
            print("通过  按 End 只重连自己，重连途中不闪回点播样子")

            await action(player, "ctrl-toggle")
            for p in both:
                await p.until("last.paused && q('#yqk-deck').dataset.live==='paused'", 6)
                await p.until("q('#yqk-btn-live').disabled", 3)
            await asyncio.sleep(3.2)
            old = [await p.js("last.entry") for p in both]
            await action(player, "ctrl-toggle")
            for p, entry in zip(both, old):
                await p.until("last.entry!==%d && last.live && last.ready && !last.paused" % entry, 14)
                await p.until("q('#yqk-deck').dataset.live==='on' && !q('#yqk-btn-live').disabled", 4)
            assert all([await p.js("!looks.includes(false)") for p in both])
            print("通过  房间暂停时按钮收起来，继续播放后两边自动接上最新画面")

            count = await player.js("hallEvents.length")
            await viewer.js("gesture('pat',{to:room.members.find(m=>!m.me).name})")
            await player.until("hallEvents.length>%d && hallEvents.at(-1).a==='pat'" % count, 5)
            await guest.js("hallCall('chat',{text:'看到了吗'})")
            await host.until("q('#yqk-messages')?.textContent.includes('看到了吗')", 5)
            print("通过  看直播时摸头和聊天照常")

            await host.js("hallCall('select',{id:%s})" % json.dumps(first))
            for p in both:
                await p.until("last.live===false && last.dur>10 && last.ready", 12)
            after = [await p.js(LOOK) for p in both]
            assert not any(v["live"] for v in after) and all(v["vod"] for v in after), after
            assert [v["box"] for v in after] == [v["box"] for v in before], ("replay layout", before, after)
            print("通过  换回影片，时间、进度条和快进快退马上回来")
    for p in every:
        problems = await p.js("problems")
        assert not problems, problems


async def run(tmp):
    original = peers.verify
    try:
        peers.verify = verify
        await peers.run(tmp)
    finally:
        peers.verify = original


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-live-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
