"""真窗口里的片尾：停在最后一幕、数四秒接着放、留在这部、重播、播完收起，和声音设备列表。

单个双窗客户端，全程本机，不联网，不碰系统鼠标、键盘和声音设备：只看列表，不切。
倒计时由播放端数，这里看两个窗口照着做得对不对，画面有没有给小卡让位。
"""
import asyncio
import json
from pathlib import Path
import shutil
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, drag, released
from test_desktop_local import menu, press
from test_desktop_metro import shot
from test_desktop_preview import check_region
from test_desktop_wake import middle

OPEN = "!q('#yqk-ending').hidden"
CARD = "[q('#yqk-ending small').textContent,q('#yqk-ending strong').textContent,[...document.querySelectorAll('#yqk-ending .en-ops button')].map(b=>b.textContent)]"
FOLDED = "!!q('[data-act=go-player]')?.offsetWidth"


async def prefer(*pages, end):
    """播完怎么办。两个窗口都换过来，播放端也收到。"""
    for page in pages:
        await page.js("localStorage.setItem('yqk.end',%s);dispatchEvent(new StorageEvent('storage',{key:'yqk.end'}))" % json.dumps(end))
    await asyncio.sleep(.4)


async def finish(player, pipe):
    await pipe.set("time-pos", await pipe.get("duration") - 1.2)
    await pipe.set("pause", False)
    await player.until("last.ended", 10)


async def again(player):
    await player.js("document.activeElement?.blur()")             # 焦点停在哪个按钮上，空格就归那个按钮
    await press(player, "Space", " ")
    await player.until("!last.ended && !last.paused && last.pos<4", 6)
    await player.until("q('#yqk-ending').hidden", 4)


async def follow(panel, player, pipe):
    await prefer(panel, player, end="next")
    first = await player.js("last.entry")
    await finish(player, pipe)
    await player.until("last.ending_next && " + OPEN, 4)
    small, strong, ops = await player.js(CARD)
    assert small.endswith("秒后接着看") and "第二部" in strong and ops == ["立即播放", "留在这部"], (small, strong, ops)
    assert await panel.js("q('#yqk-ending').hidden"), "画面在放映窗，面板不重复摆"
    await check_region(player, await middle(player, "#yqk-ending"), cut=True)
    await check_region(player, await player.js("[60,200]"), cut=False)
    await shot(player, "片尾-四秒后接着放", .5)
    await click(player, "#yqk-ending [data-act=ending-keep]")
    await player.until("!last.ending_next && last.ended", 4)
    await asyncio.sleep(4.6)
    assert await player.js("last.entry") == first and await player.js("last.ended"), "留下来就不再换"
    assert await player.js("q('#yqk-btn-toggle').title") == "重播（空格）"
    assert not await player.js("q('.yqk-shell').classList.contains('idle')"), "停在片尾时播控一直露着"
    await shot(player, "片尾-留在这部", .2)
    await again(player)
    await finish(player, pipe)
    await player.until("last.entry!==%d && last.ready && !last.ended && last.pos>.2" % first, 12)
    await player.until("q('#yqk-ending').hidden", 4)
    print("通过  真播放器数四秒：留在这部停住不换，空格从头放，再到片尾不管它就接着放下一部")


async def last_one(player, pipe):
    await finish(player, pipe)
    await player.until(OPEN, 4)
    small, strong, ops = await player.js(CARD)
    assert "第二部" in strong and ops == ["重播", "选新片"], (small, strong, ops)
    await shot(player, "片尾-最后一部", .5)
    await click(player, "#yqk-ending [data-act=ending-close]")
    await player.until("q('#yqk-ending').hidden", 3)
    await check_region(player, await middle(player, "#video-slot"), cut=False)
    await again(player)
    print("通过  没有下一部时只给重播和选新片，关掉就安静停在最后一幕")


async def fold(panel, player, pipe):
    await prefer(panel, player, end="compact")
    await finish(player, pipe)
    await player.until(OPEN + " && q('#yqk-ending').classList.contains('counting')", 3)
    assert "秒后收起" in (await player.js(CARD))[0]
    await shot(player, "片尾-要收起来了", .4)
    await click(player, "#yqk-ending [data-act=ending-keep]")
    await asyncio.sleep(3.6)
    assert not await panel.js(FOLDED), "留在这部：两个窗口都不收"
    await again(player)
    await finish(player, pipe)
    await panel.until(FOLDED, 8)
    print("通过  播完收起先数三秒，留在这部两个窗口都不收，不管它才收起放映窗")


async def outs(player):
    await menu(player, "audio")
    await player.until("!!q('[data-tune=outs]') && !q('[data-tune=outs] small')", 6)
    names = await player.js("[...document.querySelectorAll('[data-tune=out]')].map(b=>b.textContent)")
    assert "跟随系统" in names, names
    await shot(player, "声音从哪儿出来", .4)
    await press(player, "Escape", "Escape")
    print("通过  声音菜单列出播放器能用的设备，第一项是跟随系统")


async def run(tmp):
    panel, _ = released(tmp)
    folders = [Path(tmp) / n for n in ("甲", "乙")]
    clips = [f / n for f, n in zip(folders, ("第一部 星海.mkv", "第二部 归途.mkv"))]
    for folder, clip in zip(folders, clips):
        folder.mkdir()
        shutil.copyfile(Path(panel.config).parent / "media/SyncCheck.mkv", clip)
    panel.args = [str(clips[0])]
    try:
        player = await peers.boot(panel)
        await player.until("last.ready && last.dur>40 && last.pos>.3", 20)
        await drag(panel, {"items": [], "files": [str(clips[1])]}, "queue")
        await panel.until("personal.length===2", 8)
        pipe = peers.player_pipe(player)
        await pipe.connect(timeout=3)
        try:
            await outs(player)
            await follow(panel, player, pipe)
            await last_one(player, pipe)
            await fold(panel, player, pipe)
            for page in (panel, player):
                assert await page.js("problems") == []
        except BaseException:
            for name, page in (("面板", panel), ("放映窗", player)):
                print("现场 ", name, await page.js("[last.local_title,last.entry,last.pos,last.dur,last.ended,last.paused,last.ending_next,localStorage.getItem('yqk.end'),q('#yqk-ending').innerText]"))
            raise
        finally:
            pipe.close()
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-ending-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
