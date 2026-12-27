"""真窗口里的睡前定时：两个客户端同看一部片，只暂停设了定时的那台。

界面走真实按钮和弹层。渐弱的声音、断线重连和切集由 test_sleep_timer.py 验收。
"""
import asyncio
import os
import tempfile
from pathlib import Path

import test_hall_peers as peers
from test_desktop_dual import click

NOTE = "q('.sleep-now')?.innerText.replace(/\\s+/g,' ')||''"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.35)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("sleep-" + name + ".png")))


async def verify(host, player, guest, viewer):
    for p in (player, viewer):
        await p.until("q('#yqk-btn-sleep')?.hidden===false && !q('#yqk-btn-sleep').classList.contains('lit')", 6)
    # 没人动鼠标时播控栏会自己收起。先唤醒，弹层开着就不会再收
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await click(player, "#yqk-btn-sleep")
    await player.until("!!q('.sleep-picks [data-sleep=episode]')", 3)
    assert await player.js("q('.sleep-box').innerText.includes('只暂停我自己，朋友继续看')")
    await shot(player, "pick")
    await click(player, '[data-sleep="1800"]')
    await player.until("/^(30:00|29:5\\d)/.test(%s)" % NOTE, 3)
    await host.until("q('.yqk-sleep-chip:not([hidden])')?.innerText.trim()==='30 分'", 3)
    assert await viewer.js("!q('#yqk-btn-sleep').classList.contains('lit')"), "a timer leaked into the room"
    assert not await player.js("last.paused")
    await shot(player, "countdown")
    await shot(host, "panel")
    first = await player.js("q('.sleep-now strong').textContent")
    await player.until("q('.sleep-now strong').textContent!==%r" % first, 3)
    await click(host, ".yqk-sleep-chip")
    await player.until("!!q('.sleep-picks') && !q('#yqk-btn-sleep').classList.contains('lit')", 4)
    print("通过  放映窗设定时、每秒走字，面板同步显示，在面板取消后放映窗立即更新")

    rev = await player.js("hallRequest('sleep.get',{}).then(s=>s.rev)")
    assert await host.js("hallRequest('sleep.set',{mode:'countdown',seconds:900,rev:%d}).catch(e=>e.message)" % (rev - 1)) == "STALE_TIMER"
    await click(player, "[data-sleep=episode]")
    await player.until("%s.includes('播完本集就停')" % NOTE, 3)
    await click(player, "[data-sleep=cancel]")
    await player.until("!!q('.sleep-picks')", 3)

    await player.js("hallRequest('sleep.set',{mode:'countdown',seconds:6,fade_seconds:4})")
    await player.until("%s.includes('慢慢变轻')" % NOTE, 5)
    await player.until("last.paused && !!q('.sleep-picks')", 8)
    await player.until("room.private", 4)
    start = await viewer.js("last.pos")
    await viewer.until("!last.paused && last.pos>%s" % (start + 1), 5)
    assert not await viewer.js("room.private")
    assert await viewer.js("!room.playback.paused"), "one viewer's bedtime paused the room"
    print("通过  到点只暂停自己并转为自己看，朋友和房间继续播放")
    for p in (host, player, guest, viewer):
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-sleep-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
