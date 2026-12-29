"""双端中场休息、宾果与单窗跨集实测。只在隔离目录下使用测试片。"""
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import test_desktop_moments as moments
import test_hall_peers as peers
from test_desktop_cinema import movie
from test_desktop_dual import WAKE, call, click, released, rig
from test_desktop_hall import keep
from test_desktop_marks import open_tool
from test_desktop_tools import near, press, value


async def snap(page, name):
    await asyncio.sleep(.38)
    keep(page, name)


async def check_chapter_frame(page):
    # HWND clipping and WebView2 painting are independent. Check actual ink inside
    # the text runs, not the corners, the underlying video, or the DOM alone.
    boxes = await page.until("""(() => {
      const t=q('#yqk-tools'), m=q('#yqk-meter');
      if (!t.offsetWidth || !m.offsetWidth || m.textContent!=='已记住，只在本机提示' ||
          [t,m].some(el=>Number(getComputedStyle(el).opacity)<.99)) return false;
      return [t.querySelector('.series-setting strong'), t.querySelector('[data-series=now]'),
              t.querySelector('.series-setting b'), m].map(el=>{
        const range=document.createRange();
        range.selectNodeContents(el);
        const r=range.getBoundingClientRect();
        return [r.left,r.top,r.width,r.height].map(n=>Math.round(n*devicePixelRatio));
      });
    })()""", 2)
    stable = 0
    for _ in range(20):
        shot = page.shot()
        raw = shot.data.raw
        counts = []
        for x, y, w, h in boxes:
            assert 0 <= x < x+w <= shot.w and 0 <= y < y+h <= shot.h, boxes
            colors = {raw[i:i+3] for row in range(y, y+h)
                      for i in range((row*shot.w+x)*4, (row*shot.w+x+w)*4, 4)}
            spread = max(max(c)-min(c) for c in zip(*colors))
            counts.append((len(colors), spread))
        stable = stable + 1 if all(n >= 8 and delta >= 60 for n, delta in counts) else 0
        if stable == 2:
            if os.environ.get("YQK_SHOTS"):
                folder = Path(os.environ["YQK_SHOTS"])
                folder.mkdir(parents=True, exist_ok=True)
                shot.save(folder / "片头-01-章节设置.png")
            print("通过  连续两帧章节标题、按钮、时间与提示均有文字像素", boxes, counts)
            return
        await asyncio.sleep(.05)
    raise AssertionError(("章节弹窗或提示未稳定绘制", boxes, counts))


async def together(host, player, guest, viewer):
    panels = (host, guest)
    for p in (*panels, player, viewer):
        await p.until("room.party && !room.intermission && !room.bingo", 6)
        await p.js("""window.bells=[];chrome.webview.addEventListener('message',({data:m})=>{
          if(m.type==='plugin.event'&&m.payload.name==='room.bell')bells.push(m.payload.data.id)
        })""")
    await click(host, "[data-rest-place=panel] [data-rest=open]")
    await click(host, "[data-rest=water]")
    await host.js("q('#yqk-toast [data-act]')?.click()")
    await snap(host, "中场-01-选择时长")
    await click(host, '[data-rest=start][data-minutes="2"]')
    for p in (player, viewer):
        await p.until("last.paused && room.playback.paused && room.intermission?.kind==='water' && "
                      "q('#yqk-intermission')?.offsetWidth && !!q('#yqk-intermission time')", 6)
        assert await p.js("getComputedStyle(q('#yqk-intermission')).transform==='none'")
    await guest.until("q('.br-line time')?.innerText.startsWith('01:')", 4)
    assert not await guest.js("!!q('[data-rest=back]')")
    await snap(guest, "中场-02-朋友倒计时")
    await snap(viewer, "中场-03-朋友放映厅")
    await snap(player, "中场-04-发起人")
    await click(host, "[data-rest=back]")
    for p in (*panels, player, viewer):
        await p.until("!room.intermission && bells.length===1 && room.playback.paused", 4)
    await snap(player, "中场-05-摇铃后继续")
    await click(player, "#yqk-intermission [data-act=room-go-on]")
    for p in (player, viewer):
        await p.until("!last.paused && q('#yqk-intermission').hidden", 5)
    print("通过  两个 mpv 共同暂停、倒计时、本人返回后每页单次铃声信令、手动恢复")
    await click(host, "[data-act=drawer-bingo]")
    await click(host, "[data-bg=shuffle]")
    await snap(host, "宾果-01-准备")
    await click(host, "[data-bg=start]")
    await guest.until("!!room.bingo", 5)
    await click(guest, "[data-act=drawer-bingo]")
    await guest.until("!!q('.bg-grid.live')?.offsetWidth", 5)
    for p, indices in [(guest, [4, 7]), (host, [0, 1, 2])]:
        for i in indices:
            sel = f'[data-bg-cell="{i}"]'
            await click(p, sel)
            await p.until(f"q('{sel}')?.getAttribute('aria-pressed')==='true'", 4)
    await host.until("!!q('.bg-win')?.offsetWidth", 4)
    await guest.until("!!q('.bg-peer.winner')?.offsetWidth", 4)
    await snap(host, "宾果-02-三连")
    await snap(guest, "宾果-03-朋友进度")
    for p in (*panels, player, viewer):
        assert await p.js("room.bingo.players.some(m=>m.mask===7 && m.lines===1) && "
                          "room.bingo.players.some(m=>m.mask===144 && m.lines===0) && bells.length===1")
        assert not await p.js("problems"), await p.js("problems")
    print("通过  双人宾果，四页实时盖章和横向三连，互不覆盖")


async def episodes(page, pipe):
    await call(page, "control.seek", pos=8, mode="absolute")
    await page.until("Math.abs(last.pos-8)<.15", 6)
    await page.js(WAKE)
    await open_tool(page, "#yqk-btn-marks")
    if not await page.js("!!q('.series-setting')"):
        await click(page, ".book-tabs [data-action=chapters]")
    await click(page, "[data-series=now]")
    await page.until("q('.series-setting b')?.textContent==='00:08'", 4)
    await check_chapter_frame(page)
    await press(page, "Escape", "Escape")
    await page.js("document.activeElement?.blur()")
    await page.until("!q('#yqk-btn-next').hidden", 6)
    await press(page, "KeyN", "n")
    await page.until("last.local_title?.includes('02.mkv') && last.ready && !last.loading", 12)
    await page.until("q('#yqk-series [data-skip=personal]')?.offsetWidth", 5)
    await call(page, "control.pause")
    await page.until("last.paused", 5)
    await asyncio.sleep(2.5)
    await snap(page, "片头-02-续集")
    before = await pipe.get("time-pos")
    assert before < 6
    await click(page, "#yqk-series [data-skip=personal]")
    await value(pipe, "time-pos", near(8, .2))
    actual = await pipe.get("time-pos")
    await page.until("q('#yqk-undo button')?.offsetWidth", 4)
    await snap(page, "片头-03-跳过与撤销")
    await click(page, "#yqk-undo button")
    await value(pipe, "time-pos", near(before, .25))
    print("通过  单窗跨两集自动提示，mpv 实测起点、跳过、撤销", before, actual, await pipe.get("time-pos"))


async def single(tmp):
    page, _ = released(tmp)
    page.settings.pop("windows", None)
    source = movie(page)
    episodes_dir = source.parent / "灯塔"
    episodes_dir.mkdir()
    for n in (1, 2):
        shutil.copyfile(source, episodes_dir / f"暮色灯塔 S01E{n:02}.mkv")
    page.args = [str(episodes_dir / "暮色灯塔 S01E01.mkv")]
    Path(page.data).mkdir(exist_ok=True)
    (Path(page.data) / "window.json").write_text('{"check_updates":false}', encoding="utf8")
    with (Path(page.config).parent / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
        f.write("\nao=null\n")
    old = rig.HOST
    try:
        rig.HOST = page.host_dir
        await page.start()
        await page.until("!!document.querySelector('#yqk-shell')", 10)
        await page.js("""window.q=s=>document.querySelector(s);window.last={};window.problems=[];
            window.addEventListener('error',e=>problems.push(e.message));
            window.addEventListener('unhandledrejection',e=>problems.push(String(e.reason)));
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='playback.updated')last=m.payload;
            })""")
        await page.until("last.ready && last.dur>10", 15)
        await call(page, "control.pause")
        await page.until("last.paused", 5)
        pipe = peers.player_pipe(page)
        try:
            await pipe.connect(timeout=3)
            await episodes(page, pipe)
            assert not await page.js("problems"), await page.js("problems")
        finally:
            pipe.close()
    finally:
        rig.HOST = old
        if getattr(page, "hwnd", None):
            await page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-party-", ignore_cleanup_errors=True) as tmp:
        with patch.object(moments, "verify", together):
            asyncio.run(single(tmp) if "--single" in sys.argv else moments.run(tmp))
