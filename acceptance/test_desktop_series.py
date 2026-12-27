"""真窗口里的公开片单、分组标签、画面预设、字幕编码和默认语言。单个双窗客户端，全程本机，不联网。

片单从系统文件窗口打开和存下，只向测试进程发窗口消息。解析、权限和格式由 test_series*.py、test_public_list*.py、
test_market_video*.py、test_subtitle_encoding*.py 验收。加 --online <公开链接> 再从真网站读一次目录，不加入片单。
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, drag, pages, released, rig
from test_desktop_market import open_market, turn
from test_desktop_marks import open_tool

STATUS = "q('.yqk-library [role=status]').textContent"
LIST = [("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "第一讲 从这里开始"), ("https://www.bilibili.com/video/BV17Ky6zqETA/?p=2", "第二讲 练习"),
        ("https://www.bilibili.com/video/BV17Ky6zqETA/?p=3", "第三讲 总结")]


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.5)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("series-" + name + ".png")))


async def both(panel, name):
    """深浅各拍一张。"""
    if not os.environ.get("YQK_SHOTS"):
        return
    for theme in ("dark", "light"):
        for _ in range(4):
            if await panel.js("document.documentElement.dataset.theme") == theme:
                break
            await panel.js("q('[data-act=cycle-theme]').click()")
            await asyncio.sleep(.2)
        await panel.js("q('#yqk-toast [data-act]')?.click()")
        await shot(panel, name + "-" + theme)


async def lists(panel, source, out):
    await click(panel, "[data-act=drawer-library]")
    await panel.until("!!q('[data-lib=import]') && !!q('[data-lib=tidy]')", 8)
    await click(panel, "[data-lib=import]")
    if not os.environ.get("YQK_TEST_OPEN"):
        await rig.file_dialog(panel, source)
    items = json.loads(source.read_text(encoding="utf-8"))["items"]
    await panel.until("q('.yqk-series [role=status]')?.textContent==='共 %d 部，已选 %d'" % (len(items), len(items)), 8)
    await panel.js("{const i=q('.yqk-series [name=group]');i.value='公开课';i.dispatchEvent(new InputEvent('input',{bubbles:true}))}")
    await both(panel, "导入预览")
    await click(panel, '.ser-item[data-index="2"]')
    await click(panel, "[data-ser=add]")
    await panel.until("document.body.innerText.includes('加了 %d 部')" % (len(items) - 1), 8)
    assert not await panel.js("last.loading"), "importing must not start playback"
    await click(panel, "[data-act=drawer-library]")
    await panel.until("Array.from(q('[name=group]')?.options||[],o=>o.value).includes('公开课')", 8)
    await panel.js("{const s=q('[name=group]');s.value='公开课';s.dispatchEvent(new Event('change',{bubbles:true}))}")
    await panel.until("document.querySelectorAll('.lib-row').length===Math.min(30,%d)" % (len(items) - 1), 8)
    await click(panel, "[data-lib=tidy]")
    await click(panel, "[data-lib=all]")
    await panel.js("q('[name=settags]').value='数学 周末看'")
    await both(panel, "整理")
    await panel.js("q('[data-lib-form=tags]').requestSubmit()")
    await panel.until("document.body.innerText.includes('贴好了标签')", 6)
    await click(panel, "[data-lib=tidy]")
    await panel.until("document.querySelectorAll('.lib-tags button').length>=2", 6)
    await both(panel, "分组和标签")
    await click(panel, "[data-lib=reset]")
    await panel.until(STATUS + ".startsWith('共 ')", 6)
    await click(panel, "[data-lib=export]")
    if not os.environ.get("YQK_TEST_OPEN"):
        await rig.file_dialog(panel, out)
    await panel.until("document.body.innerText.includes('存好了 %d 部，跳过 1 部')" % (len(items) - 1), 8)
    text = out.read_text(encoding="utf-8")
    assert len(json.loads(text)["items"]) == len(items) - 1
    assert not any(word in text for word in ("公开课\"", "周末看", "SyncCheck", ":\\\\", "file:")), text[:400]
    await click(panel, "#yqk-drawer [data-act=drawer-close]")
    print("通过  从文件挑几部加进分组，贴标签、按分组筛，导出只有公开网址，本机影片跳过")


async def picture(panel, pipe):
    before = [await pipe.get(k) for k in ("brightness", "contrast", "saturation", "gamma")]
    # Wait for the previous drawer to close and for a complete market page.
    # The market may retain a different tab. Never retry a failed market read.
    try:
        async with asyncio.timeout(12):
            await panel.until("q('#yqk-drawer').hidden", 3)
            await open_market(panel)
            if not await panel.js("!!q('[data-tab=appearance][aria-pressed=true]')"):
                await turn(panel, "appearance")
            await panel.until("!!q('.mk-shelf[aria-label=\"画面\"] [data-market-id=\"yiqikan.vivid\"]')", 12)
    except (AssertionError, TimeoutError):
        print("market state", await panel.js("""({
          drawer:q('#yqk-drawer')?.className, tab:q('[data-tab][aria-pressed=true]')?.dataset.tab,
          error:!!q('.mk-error'), retry:!!q('[data-mk=retry]'), cards:document.querySelectorAll('.mk-card').length
        })"""))
        raise
    await panel.js("q('.mk-shelf[aria-label=\"画面\"]').scrollIntoView({block:'center'})")
    await click(panel, '[data-market-id="yiqikan.vivid"] .mk-pick')
    await panel.until("q('.mk-offer')?.innerText.includes('调整本机播放的画面颜色')", 4)
    await both(panel, "画面预设")
    await click(panel, ".mk-offer [data-mk=quick]")
    await panel.until("q('[data-market-id=\"yiqikan.vivid\"]').dataset.state==='on'", 10)
    await asyncio.sleep(.5)
    tuned = [await pipe.get(k) for k in ("brightness", "contrast", "saturation", "gamma")]
    assert tuned != before and tuned[2] > before[2], (before, tuned)
    await click(panel, '[data-market-id="yiqikan.vivid"] [data-mk=detail]')
    await panel.until("!!q('.mk-tones')", 6)
    await both(panel, "画面详情")
    await click(panel, "[data-mk=back]")
    await panel.until("!!q('[data-plain=video] .mk-pick')", 6)
    await click(panel, "[data-plain=video] .mk-pick")
    await panel.until("q('[data-plain=video]').dataset.state==='on'", 8)
    await asyncio.sleep(.5)
    assert [await pipe.get(k) for k in ("brightness", "contrast", "saturation", "gamma")] == before
    await panel.js("q('#yqk-drawer [data-act=drawer-close], #yqk-drawer [data-mk=close]').click()")
    print("通过  鲜明动漫装上后 mpv 的颜色真的变了，点「原画」完全还原", before, tuned)


async def subtitles(panel, player, folder):
    srt = folder / "旧字幕.srt"
    srt.write_bytes("1\r\n00:00:00,000 --> 00:00:50,000\r\n這是一句繁體字幕，看得懂嗎\r\n".encode("big5"))
    await drag(panel, {"items": [], "files": [str(srt)]}, "queue")
    await panel.until("document.body.innerText.includes('已加载本地字幕')", 6)
    await open_tool(player, "#yqk-btn-sub")
    await click(player, "#yqk-tools [data-action=subtitles]")
    await player.until("!!q('[data-action=recode]')", 6)
    await click(player, "#yqk-tools [data-action=recode]")
    await player.until("!q('.tool-codes').hidden", 3)
    pipe = peers.player_pipe(player)
    await pipe.connect(timeout=3)
    try:
        for code, good in (("GB18030", False), ("Big5", True)):
            await click(player, '#yqk-tools [data-encoding="%s"]' % code)
            await player.until("q('.tool-codes [aria-pressed=true]')?.dataset.encoding==='%s'" % code, 6)
            await asyncio.sleep(.6)
            text = await pipe.get("sub-text") or ""
            assert ("看得懂嗎" in text) == good, (code, text)
        await shot(player, "换编码")
    finally:
        pipe.close()
    await click(player, "#yqk-tools [data-action=close]")
    print("通过  Big5 字幕认成简体会乱码，换回繁体立刻读对，原文件没动")


async def language(panel):
    await click(panel, "[data-act=drawer-settings]")
    await panel.until("!!q('[data-lang=subtitle]')", 6)
    await panel.js("{const s=q('[data-lang=subtitle]');s.value='zh-hans';s.dispatchEvent(new Event('change',{bubbles:true}))}")
    await panel.until("document.body.innerText.includes('下次打开影片时生效')", 5)
    await panel.js("q('.yqk-lang').scrollIntoView({block:'center'})")
    await both(panel, "默认语言")
    await click(panel, "#yqk-drawer [data-act=drawer-close]")
    await click(panel, "[data-act=drawer-settings]")
    await panel.until("q('[data-lang=subtitle]')?.value==='zh-hans'", 6)
    await click(panel, "#yqk-drawer [data-act=drawer-close]")
    print("通过  默认语言存得住")


async def online(panel, url):
    await click(panel, "[data-act=drawer-url]")
    await panel.js("{const i=q('#yqk-url-input');i.value=%s;i.dispatchEvent(new InputEvent('input',{bubbles:true}))}" % json.dumps(url))
    await click(panel, "[data-act=url-series]")
    await panel.until("(t=>t&&!t.startsWith('正在读'))(q('.yqk-series [role=status]')?.textContent)", 20)
    words = await panel.js("q('.yqk-series [role=status]').textContent")
    assert words.startswith("共 "), words                    # 网站的事说不准，读不出来就把原话带出来
    await click(panel, '.ser-item[data-index="1"]')
    await both(panel, "选集")
    print("通过  真网站读出目录：", await panel.js("q('.yqk-series [role=status]').textContent"))
    await click(panel, "#yqk-drawer [data-act=drawer-close]")


async def run(tmp, url):
    panel, _ = released(tmp)
    rig.HOST = panel.host_dir
    panel.settings["windows"] = "dual"
    folder = Path(panel.config).parent
    source = Path(os.environ.get("YQK_TEST_OPEN") or folder / "朋友的片单.yqk-list.json")
    out = Path(os.environ.get("YQK_TEST_SAVE") or folder / "导出.yqk-list.json")
    if not source.exists():
        source.write_text(json.dumps({"format": "yiqikan.list", "version": 1, "items": [{"url": u, "title": t} for u, t in LIST]}, ensure_ascii=False), encoding="utf-8")
    panel.args = [str(folder / "media/SyncCheck.mkv")]
    try:
        await panel.start()
        player = await pages(panel)
        await player.until("last.ready && last.dur>10", 15)
        pipe = peers.player_pipe(player)
        await pipe.connect(timeout=3)
        try:
            await lists(panel, source, out)
            if url:
                await online(panel, url)
            await picture(panel, pipe)
        finally:
            pipe.close()
        await subtitles(panel, player, folder)
        await language(panel)
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", metavar="URL")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-series-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp, args.online))
