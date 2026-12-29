"""真窗口里的字幕让位：播控和顶栏出来时，上下两条字幕都整条露着，收起后一格不差回到原位。

单个双窗客户端，全程本机，不联网，不碰系统鼠标：鼠标事件只发给测试网页。
两条字幕各用一种显眼的颜色，直接数窗口里看得见的像素，不靠播放器自己报的位置。
"""
import asyncio
from itertools import product
import os
from pathlib import Path
import shutil
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, released
from test_desktop_local import SAID, give, press
from test_desktop_market import open_market
from test_desktop_metro import shot
from test_desktop_tools import value

LOW, HIGH = (250, 160, 110), (110, 190, 150)             # 下面那条浅橙，上面那条灰绿。样片只有纯色和彩虹渐变，不会混
SHELL = "q('#yqk-shell')"
LARGE = "yiqikan.large-text"


def rows(picture, color):
    """这种颜色出现在哪几行，一共多少个像素。"""
    raw, line = picture.data.raw, picture.w * 4
    dots = [bytes(c + d for c, d in zip(reversed(color), off)) for off in product((-1, 0, 1), repeat=3)]      # 画出来会差 1
    found = [(y, n) for y in range(picture.h) if (n := sum(map(raw[y * line:(y + 1) * line].count, dots)))]
    return (found[0][0], found[-1][0], sum(n for _, n in found)) if found else (0, 0, 0)


async def point(player, x, y):
    for k in range(3):
        await player.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x + k, "y": y}, session=player.session)
        await asyncio.sleep(.03)


async def bars(player, on):
    """鼠标靠近下沿叫出播控，或者回到画面中间等它自己收。"""
    width, height = await player.js("[innerWidth,innerHeight]")
    await point(player, width * .55, height - 30 if on else height * .5)
    await player.until(SHELL + (".matches(':not(.idle,.tucking)') && q('#yqk-deck').offsetHeight>40" if on else ".matches('.idle')"), 8)
    await asyncio.sleep(.6)


async def bars_in_hall(player):
    width, height = await player.js("[innerWidth,innerHeight]")
    await point(player, width * .5, height - 20)
    await player.until(SHELL + ".matches(':not(.idle,.tucking)') && q('.yqk-play-group').offsetHeight>20", 6)
    await asyncio.sleep(.6)


async def look(player, name):
    for _ in range(3):                                   # 提示条会盖住上面那条字幕，先关掉
        await player.js("q('#yqk-toast [data-act=toast-dismiss]')?.click()")
        await asyncio.sleep(.15)
    picture = player.shot()
    if os.environ.get("YQK_SHOTS"):
        await shot(player, "让位-" + name, 0)
    k = await player.js("devicePixelRatio")
    edge = await player.js("[q('#yqk-header').getBoundingClientRect().bottom,q('#yqk-deck').getBoundingClientRect().top]")
    return rows(picture, LOW), rows(picture, HIGH), [round(v * k) for v in edge]


def clear(seen, before, what):
    (top, bottom, count), (above, below, more), (head, deck) = seen
    assert count > before[0][2] * .97 and more > before[1][2] * .97, (what, "有一截看不见", seen, before)
    assert bottom < deck and above >= head, (what, "还压在栏上", seen)
    assert top < before[0][0] and above > before[1][0], (what, "没有往里让", seen, before)


async def both(player, name):
    await bars(player, False)
    before = await look(player, name + "-收起")
    assert before[0][2] > 300 and before[1][2] > 300, ("两条字幕都要在画面上", before)
    await bars(player, True)
    clear(await look(player, name + "-播控"), before, name)
    await bars(player, False)
    after = await look(player, name + "-又收起")
    assert after[:2] == before[:2], (name, "没回到原位", after, before)
    return before


async def verify(panel, player, pipe, folder):
    lines = {"上面": ("%02x%02x%02x" % HIGH, "ひとこと"), "下面": ("%02x%02x%02x" % LOW, "第一行在这里\n第二行也要露着")}
    for name, (color, text) in lines.items():
        file = folder / (name + ".srt")
        file.write_text('1\n00:00:00,000 --> 00:01:00,000\n<font color="#%s">%s</font>\n' % (color, text), encoding="utf-8")
        await give(player, file, "#video-slot")
        await player.until("/已加载本地字幕/.test(%s)" % SAID, 8)
        await asyncio.sleep(.5)
    ids = [t["id"] for t in await pipe.get("track-list") if t["type"] == "sub"]
    await pipe.set("sid", ids[-1])
    await pipe.set("secondary-sid", ids[-2])
    await pipe.set("secondary-sub-ass-override", "yes")          # 留着颜色，才认得出是哪条
    await value(pipe, "secondary-sid", ids[-2])
    await both(player, "平时")
    assert [await pipe.get(p) for p in ("sub-pos", "secondary-sub-pos")] == [100, 0]
    print("通过  播控和顶栏出来，上下两条字幕都整条露着，收起后一格不差回到原位")

    await player.js("q('#yqk-btn-pip').click()")                 # 小窗的播控只有下面一排，也一样让
    await player.until(SHELL + ".matches('.mini')", 6)
    await bars(player, False)
    before = await look(player, "小窗-收起")
    await bars(player, True)
    seen = await look(player, "小窗-播控")
    assert seen[0][1] < seen[2][1] and seen[0][2] > before[0][2] * .97, ("小窗", seen, before)
    await player.js("q('#yqk-btn-pip').click()")
    await player.until("!" + SHELL + ".matches('.mini')", 6)
    print("通过  小窗里也让开")

    await press(player, "KeyH", "h")                             # 放映厅的按钮在银幕外面，只有顶栏压着银幕上沿
    await player.until(SHELL + ".matches('.hall-room')", 6)
    await bars(player, False)
    before = await look(player, "放映厅-收起")
    await bars_in_hall(player)
    seen = await look(player, "放映厅-播控")
    assert await pipe.get("sub-pos") == 100 and seen[0][:2] == before[0][:2], ("下面那条动了", seen, before)
    assert seen[1][0] >= seen[2][0] and seen[1][2] > before[1][2] * .9 > 50, ("上面那条", seen, before)
    await press(player, "KeyH", "h")
    await player.until("!" + SHELL + ".matches('.hall-room')", 6)
    print("通过  放映厅里下面那条不动，上面那条让开顶栏")

    await pipe.set("secondary-sid", "no")                        # 字幕预设只管单独一条普通字幕
    await open_market(panel)
    card = '[data-market-id="%s"]' % LARGE
    await panel.until("!!q('%s .mk-pick')?.offsetWidth" % card, 12)
    await bars(player, True)
    covered = await pipe.get("sub-pos")
    assert covered < 95, covered
    await click(panel, card + " .mk-pick")
    await click(panel, ".mk-offer [data-mk=quick]") if await panel.js("!!q('.mk-offer [data-mk=quick]')") else None
    await panel.until("q('%s').dataset.state==='on'" % card, 10)
    await value(pipe, "sub-font-size", 54, 6)
    assert abs(await pipe.get("sub-pos") - covered) < .2, "播控还在，换样式时也继续让着"
    await bars(player, False)
    assert await pipe.get("sub-pos") == 94, "收起后停在预设要的位置"
    await bars(player, True)
    await click(panel, "[data-plain=subtitle] .mk-pick")
    await panel.until("q('[data-plain=subtitle]').dataset.state==='on'", 8)
    await bars(player, False)
    assert [await pipe.get(p) for p in ("sub-pos", "sub-font-size")] == [100, 38], "停用预设后全部还原"
    print("通过  播控开着时换字幕样式、停用，两边都不留下错位")


async def run(tmp):
    panel, _ = released(tmp)
    folder = Path(tmp) / "片"
    folder.mkdir()
    shutil.copyfile(Path(panel.config).parent / "media/SyncCheck.mkv", folder / "样片.mkv")
    panel.args = [str(folder / "样片.mkv")]
    try:
        player = await peers.boot(panel)
        await player.until("last.ready && last.dur>40 && last.pos>.3", 20)
        pipe = peers.player_pipe(player)
        await pipe.connect(timeout=3)
        try:
            await verify(panel, player, pipe, folder)
            for page in (panel, player):
                assert await page.js("problems") == []
        except BaseException:
            print("现场", await player.js("[last.pos,last.paused,%s.className,%s]" % (SHELL, SAID)), await pipe.get("sub-pos"), await pipe.get("secondary-sub-pos"))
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-subroom-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
