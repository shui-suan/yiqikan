"""真窗口里的片源校准：两个客户端同看一部片，一方的版本差几秒，打板后对上，另一方什么都不变。

默认两边都放自带测试片，自己快进 5 秒当作片源差。加 --dialog 走完整的一遍：朋友没有这部片，
从文件窗口选一个多 5 秒片头的版本，打板后两边的画面逐像素一致。文件窗口会显示出来，
只向测试进程发窗口消息，不动鼠标和键盘。各种错误和越界由 test_source_offset.py、test_substitute.py 验收。
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

import test_hall_peers as peers
from test_desktop_dual import action, click, rig
from test_desktop_marks import open_tool, press

TAB = "#yqk-tools [data-action=align]"
CHIP = "q('[data-tool=align]')"             # 放映厅里同看时，小标跟着同步状态在顶栏
SLATE = "q('[data-align=slate]')?.getAttribute('aria-disabled')"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.5)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("align-" + name + ".png")))


async def gap(pipes):
    """朋友的画面比房主多走了几秒，直接问两边的 mpv。"""
    mine, theirs = await asyncio.gather(*(p.get("time-pos") for p in pipes))
    return theirs - mine


async def substitute(host, player, guest, viewer):
    from test_source_alignment import make_versions
    room, private = make_versions(Path(host.config).parent)
    await player.js("hallRequest('open',{input:%s})" % json.dumps(str(room)))
    await player.until("last.ready && last.dur>35 && last.dur<37", 12)
    await action(host, "drawer-share-current")
    await action(host, "share-now")
    pick = "q('#yqk-stage-banner [data-act=room-substitute]')"
    await guest.until("!!%s?.offsetWidth && !!room.missing" % pick, 12)
    await shot(guest, "missing")

    async def waiting():
        assert await guest.js(pick + ".disabled"), "the pick button stays live while the dialog is open"
        await guest.js(pick + ".click()")

    await click(guest, "[data-act=room-substitute]")
    await rig.file_dialog(guest, None, waiting)
    await guest.until(pick + "?.disabled===false", 5)
    assert not await guest.js("/没能|还不能|换了影片/.test(document.body.innerText)"), "cancelling needs no message"
    await click(guest, "[data-act=room-substitute]")
    await rig.file_dialog(guest, private)
    await viewer.until("room.substitute && !room.missing && !room.loading && last.ready && last.dur>40", 15)
    await viewer.until(CHIP + "?.textContent==='替代片源'", 5)
    seen = await player.js("JSON.stringify([room,last])")
    assert "PrivateEdition" not in seen and "source_offset\":5" not in seen, seen
    print("通过  缺片时从文件窗口选了自己的版本，取消不出声，朋友那边看不到文件名")
    return room.parent


async def slate(player, viewer, pipes, folder):
    await player.js("hallRequest('control.pause',{scope:'room'})")
    await viewer.until("last.paused && room.playback.paused", 6)
    await open_tool(viewer, "#yqk-btn-sub")
    await viewer.until("q('%s')?.hidden===false" % TAB, 4)
    await click(viewer, TAB)
    assert await viewer.js(SLATE) == "true", "nothing to slate while following"
    await asyncio.sleep(.8)
    assert abs(await gap(pipes)) < .25                      # 同看时差几十毫秒不会去追
    before = await pipes[0].get("time-pos")
    for kind in ("keydown", "keyup"):                       # Shift 加方向键是自己快进 5 秒
        await viewer.js("document.body.dispatchEvent(new KeyboardEvent('%s',{key:'ArrowRight',shiftKey:true,"
                        "bubbles:true,cancelable:true}))" % kind)
    await viewer.until("room.private && %s==='false'" % SLATE, 5)
    assert await viewer.js("Array.from(document.querySelectorAll('.align-slate li'),x=>x.dataset.done).join()") == "true,true"
    await viewer.js("hallRequest('control.seek',{pos:%s,mode:'absolute',scope:'personal'})" % (before + 5))   # 对准同一帧
    await viewer.until("last.paused && !last.buffering && Math.abs(last.pos-%s)<.06" % (before + 5), 5)
    await asyncio.sleep(.5)
    await shot(viewer, "ready")
    await click(viewer, "[data-align=slate]")
    await viewer.until("!room.private && Math.abs(room.source_offset-5)<.25 && !!%s?.offsetWidth" % CHIP, 6)
    assert await viewer.js(CHIP + ".textContent==='片源 +'+room.source_offset.toFixed(1)+' 秒' && q('#yqk-tools').offsetWidth>0")
    await shot(viewer, "slated")
    await asyncio.sleep(.6)
    assert abs(await gap(pipes) - 5) < .06
    assert abs(await pipes[0].get("time-pos") - before) < .001 and await player.js("last.paused && room.source_offset===0")
    if folder:
        frames = folder / "房主.png", folder / "朋友.png"
        for pipe, file in zip(pipes, frames):
            await pipe.command("screenshot-to-file", str(file), "video")
        assert frames[0].read_bytes() == frames[1].read_bytes(), "the two pictures differ"
        print("通过  打板后两边画面逐像素一致")
    print("通过  同看时按钮不亮，自己拖开才亮，打板后自动回到同看并留下小标，房主的画面和进度都没动")


async def adjust(player, viewer, pipes):
    await player.js("hallRequest('control.play',{scope:'room'})")
    await asyncio.gather(*(p.until("!last.paused", 6) for p in (player, viewer)))
    clock = asyncio.get_running_loop().time
    since, start = clock(), await pipes[0].get("time-pos")
    await asyncio.sleep(2)
    assert abs(await gap(pipes) - 5) < .25
    was = await viewer.js("room.source_offset")
    await viewer.js("{const b=q('[data-align=\"0.1\"]');b.click();b.click();b.click()}")
    await viewer.until("Math.abs(room.source_offset-%s)<.002" % (was + .3), 6)
    await asyncio.sleep(1)
    assert abs(await gap(pipes) - was - .3) < .25
    await shot(viewer, "offset")
    await click(viewer, '[data-align="0"]')
    await viewer.until("room.source_offset===0 && !room.private", 6)
    await asyncio.sleep(1)
    assert abs(await gap(pipes)) < .25
    drift = await pipes[0].get("time-pos") - start - (clock() - since)
    assert abs(drift) < .3, ("the host's picture jumped", drift)
    print("通过  播放中一直差 5 秒，连点三下 +0.1 只多 0.3 秒，归零后重新对上，房主一直在平稳播放")


async def verify(host, player, guest, viewer):
    pipes = peers.player_pipe(player), peers.player_pipe(viewer)
    try:
        await asyncio.gather(*(p.connect(timeout=3) for p in pipes))
        folder = await substitute(host, player, guest, viewer) if "--dialog" in sys.argv else None
        await slate(player, viewer, pipes, folder)
        await adjust(player, viewer, pipes)
    finally:
        for pipe in pipes:
            pipe.close()
    await press(viewer, "Escape")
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-align-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
