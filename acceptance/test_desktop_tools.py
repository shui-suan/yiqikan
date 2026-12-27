"""真窗口里的本机播放工具：解码方式、章节和跳片头、画面、声音早晚、逐帧和循环、整季导入、从分享文案里取链接。

单个双窗客户端，全程本机，不联网。每一步都从页面上的按钮或按键走，再直接问 mpv 有没有真的变。
章节样片由自带测试片现场加一张章节表得来。协议、权限和后端边界由 test_playback_tools.py 验收，
房间里的限制由网页测试和 test_playback_tools.py 验收。最后会打开一次系统的选文件夹窗口，只向测试进程发窗口消息。
加 --only sound,season 只走其中几步。
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, pages, released, rig
from test_desktop_marks import open_tool

CHAPTERS = [(0, "序章"), (6, "OP"), (14.5, "第一幕"), (24, "第二幕"), (33.25, "预告")]
TEXT = "document.body.innerText"


def with_chapters(source, out, rows):
    """给测试片末尾添一张章节表，再在开头的目录里指过去。画面和声音一个字节不动。"""
    def size(n):
        return (n | 1 << 56).to_bytes(8, "big")

    def box(ident, body):
        return bytes.fromhex(ident) + size(len(body)) + body

    def read(at, keep=False):
        """读一个变长整数，返回值和它占几个字节。"""
        n = 9 - data[at].bit_length()
        value = int.from_bytes(data[at:at + n], "big")
        return (value if keep else value & (1 << 7 * n) - 1), n

    data = bytearray(source.read_bytes())
    at = 0
    while True:                                              # 找到装着整部片子的那一层
        ident, a = read(at, True)
        length, b = read(at + a)
        if ident == 0x18538067:
            break
        at += a + b + length
    head, room, begin = at + a, b, at + a + b
    assert begin + length == len(data)
    ident, a = read(begin, True)
    length, b = read(begin + a)
    assert ident == 0x114D9B74, "测试片开头应当是目录"
    index, end = bytes(data[begin + a + b:begin + a + b + length]), begin + a + b + length
    ident, a = read(end, True)
    spare, b = read(end + a)
    assert ident == 0xEC, "目录后面应当留着空位"
    limit = end + a + b + spare
    atoms = b"".join(box("b6", box("73c4", bytes([i + 1])) + box("91", int(start * 1e9).to_bytes(8, "big"))
                         + box("80", box("85", title.encode()) + box("437c", b"und"))) for i, (start, title) in enumerate(rows))
    table = box("1043a770", box("45b9", atoms))
    entry = box("4dbb", box("53ab", bytes.fromhex("1043a770")) + box("53ac", (len(data) - begin).to_bytes(8, "big")))
    front = box("114d9b74", index + entry)
    gap = limit - begin - len(front) - 9
    assert gap >= 0, "空位不够放新目录"
    data[begin:limit] = front + b"\xec" + size(gap) + bytes(gap)
    data += table
    data[head:head + room] = (len(data) - begin | 1 << 7 * room).to_bytes(room, "big")
    out.write_bytes(data)
    return out


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.5)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("tools-" + name + ".png")))


async def both(page, panel, name):
    """深浅各拍一张。主题从面板上换，两扇窗一起变。"""
    if not os.environ.get("YQK_SHOTS"):
        return
    for theme in ("light", "dark"):
        for _ in range(4):
            if await page.js("document.documentElement.dataset.theme") == theme:
                break
            await panel.js("q('[data-act=cycle-theme]').click()")
            await asyncio.sleep(.25)
        await panel.js("q('#yqk-toast [data-act]')?.click()")
        await shot(page, name + "-" + theme)


async def press(page, code, key):
    await page.js("document.body.dispatchEvent(new KeyboardEvent('keydown',%s))" % json.dumps(
        {"key": key, "code": code, "bubbles": True, "cancelable": True}))


async def value(pipe, prop, want, wait=4):
    """等 mpv 自己报出想要的数。"""
    good = want if callable(want) else lambda v: v == want
    got = None
    for _ in range(int(wait / .05)):
        got = await pipe.get(prop)
        if good(got):
            return got
        await asyncio.sleep(.05)
    raise AssertionError((prop, got))


def near(target, slack=.06):
    return lambda v: isinstance(v, (int, float)) and abs(v - target) <= slack


async def seek(player, pos):
    await player.js("(e=>{e.value=%s;e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))})(q('#yqk-seek'))" % pos)
    await player.until("Math.abs(last.pos-%s)<.6" % pos, 6)


async def decoder(panel, player, pipe):
    await click(panel, "[data-act=drawer-settings]")
    await panel.until("q('.yqk-hwdec [aria-pressed=true]')?.dataset.value==='auto-safe'", 8)
    for mode in ("no", "d3d11va", "auto-safe"):
        await panel.js("q('.yqk-hwdec').scrollIntoView({block:'center'})")
        await click(panel, '.yqk-hwdec [data-value="%s"]' % mode)
        await value(pipe, "hwdec", lambda v: v in (mode, [mode]))         # 新一些的 mpv 报成列表
        await panel.until("q('.yqk-hwdec [data-value=\"%s\"]').getAttribute('aria-pressed')==='true'" % mode, 5)
        if mode == "no":
            await panel.until("q('.yqk-hwdec small').textContent==='这部正在软解，由处理器来。'", 6)
            await both(panel, panel, "解码方式")
    await panel.until("/^这部正在/.test(q('.yqk-hwdec small').textContent)", 8)
    print("通过  解码方式三档都切到了 mpv 上，换回自动后写着：", await panel.js("q('.yqk-hwdec small').textContent"))
    await click(panel, "#yqk-drawer [data-act=drawer-close]")


async def chapters(panel, player, pipe):
    await player.until("document.querySelectorAll('.yqk-chaps i').length===%d" % (len(CHAPTERS) - 1), 8)
    spots = await player.js("Array.from(document.querySelectorAll('.yqk-chaps i'),i=>+getComputedStyle(i).getPropertyValue('--at'))")
    dur = await pipe.get("duration")
    assert all(abs(k - start / dur) < .002 for k, (start, _) in zip(spots, CHAPTERS[1:])), spots
    # 双窗初始化和切解码方式耗时不定，先确认本轮从序章起步。
    await seek(player, 1)
    await value(pipe, "time-pos", near(1))
    await value(pipe, "chapter", 0)
    for start, _ in CHAPTERS[1:4]:                           # 停着连按三下「下一章」，一章都不少
        await press(player, "PageDown", "PageDown")
        await value(pipe, "time-pos", near(start))
        await asyncio.sleep(.35)
    await press(player, "PageUp", "PageUp")                  # 正好在章首，直接退到上一章
    await value(pipe, "time-pos", near(CHAPTERS[2][0]))
    await seek(player, 21)                                   # 这一章放过一阵了，先回到章首
    await press(player, "PageUp", "PageUp")
    await value(pipe, "time-pos", near(CHAPTERS[2][0]))
    await open_tool(player, "#yqk-btn-marks")
    await player.until("!!q('#yqk-tools .book-tabs')?.firstElementChild", 5)
    if not await player.js("!!q('.chap-list')"):
        await click(player, "#yqk-tools [data-action=chapters]")
    await player.until("document.querySelectorAll('.chap-list .mark-row').length===%d" % len(CHAPTERS), 5)
    names = await player.js("Array.from(document.querySelectorAll('.chap-list .mark-go span'),e=>e.textContent)")
    assert names == [title for _, title in CHAPTERS], names
    await click(player, '.chap-list [data-chapter="1"]')
    await value(pipe, "time-pos", near(CHAPTERS[1][0]))
    await player.until("q('.chap-list [aria-current=true] .mark-go').dataset.chapter==='1'", 5)
    await both(player, panel, "章节")
    await click(player, "#yqk-tools [data-action=close]")
    print("通过  章节刻度和名字对得上，连着换章、回到章首、点名字都落在准确的位置")
    # 现在停在片头里。样片很短，平时不会露出跳片头，认得出片头才有
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await player.until("!!q('#yqk-btn-intro [data-tool=intro-go]')?.offsetWidth", 6)
    await both(player, panel, "跳片头")
    await click(player, "#yqk-btn-intro [data-tool=intro-go]")
    await value(pipe, "time-pos", near(CHAPTERS[2][0]))
    print("通过  停在片头里点一下，正好落在正片开头", CHAPTERS[2][0], "秒")


async def picture(panel, player, pipe):
    await open_tool(player, "#yqk-btn-brightness")
    await player.until("q('[data-tune=aspect][data-value=original]')?.getAttribute('aria-pressed')==='true'", 6)
    for name, want in (("4:3", 4 / 3), ("21:9", 21 / 9), ("16:9", 16 / 9)):
        await click(player, '[data-tune=aspect][data-value="%s"]' % name)
        await value(pipe, "video-aspect-override", near(want, .01))
    for turn in (270, 90):
        await click(player, '[data-tune=rotation][data-value="%d"]' % turn)
        await value(pipe, "video-rotate", turn)
    await player.until("q('[data-tune=rotation][data-value=\"90\"]').getAttribute('aria-pressed')==='true'", 4)
    await both(player, panel, "画面")
    await click(player, '[data-tune=rotation][data-value="0"]')
    await value(pipe, "video-rotate", 0)
    await click(player, '[data-tune=aspect][data-value="original"]')
    await value(pipe, "video-aspect-override", lambda v: v is not None and v <= 0)
    await click(player, "#yqk-tools [data-action=close]")
    print("通过  比例和旋转在 mpv 上真的变了，也能还原")


async def sound(panel, player, pipe):
    await open_tool(player, "#yqk-btn-sub")
    await click(player, "#yqk-tools [data-action=audio]")
    await player.until("q('.sound-box output')?.textContent==='0 秒'", 6)
    for _ in range(4):                                       # 一口气按四下，每一下都算
        await player.js("q('[data-tune=delay][data-value=\"0.05\"]').click()")
    await value(pipe, "audio-delay", near(.2, .001))
    await player.until("q('.sound-box output').textContent==='晚 0.2 秒'", 4)
    await click(player, '[data-tune=delay][data-value="-0.1"]')
    await value(pipe, "audio-delay", near(.1, .001))
    await both(player, panel, "声音")
    await click(player, '[data-tune=delay][data-value="0"]')
    await value(pipe, "audio-delay", near(0, .001))
    await click(player, "#yqk-tools [data-action=close]")
    print("通过  声音早晚连按四下加了 0.2 秒，再减再归零都对")


async def frames(panel, player, pipe):
    if not await pipe.get("pause"):
        await player.js("q('.yqk-shell').focus()")
        await press(player, "Space", " ")
    await value(pipe, "pause", True)
    await seek(player, 18)
    await asyncio.sleep(.4)
    spots = [await pipe.get("time-pos")]
    for code, key in (("Period", "."), ("Period", "."), ("Comma", ",")):
        await press(player, code, key)
        await asyncio.sleep(.45)
        spots.append(await pipe.get("time-pos"))
    one = spots[1] - spots[0]
    assert .005 < one < .1 and abs(spots[2] - spots[1] - one) < .004 and abs(spots[3] - spots[1]) < .004, spots
    print("通过  逐帧往前两帧、往回一帧，每帧", round(one * 1000, 1), "毫秒")
    await press(player, "BracketLeft", "[")
    await player.until("q('.yqk-loop')?.classList.contains('half')", 4)
    assert await pipe.get("ab-loop-a") == "no", "只定起点时还不该惊动播放器"
    await seek(player, 19)
    await asyncio.sleep(.3)
    await press(player, "BracketRight", "]")
    first = await value(pipe, "ab-loop-a", near(spots[3], .12))
    second = await value(pipe, "ab-loop-b", near(19, .2))
    await player.until("q('.yqk-loop') && !q('.yqk-loop').classList.contains('half')", 4)
    await open_tool(player, "#yqk-btn-rate")
    await player.until("!!q('.play-box [data-tune=a][aria-pressed=true]')", 5)
    await both(player, panel, "逐帧和循环")
    await click(player, "#yqk-tools [data-action=close]")
    await press(player, "Space", " ")
    await value(pipe, "pause", False)
    seen = []
    for _ in range(60):
        await asyncio.sleep(.05)
        seen.append(await pipe.get("time-pos"))
    wraps = sum(x - y > .4 for x, y in zip(seen, seen[1:]))
    assert wraps >= 2 and max(seen) < second + .15 and min(seen) > first - .15, (wraps, min(seen), max(seen))
    await press(player, "Backslash", "\\")
    await value(pipe, "ab-loop-a", "no")
    await value(pipe, "ab-loop-b", "no")
    await value(pipe, "time-pos", lambda v: v > second + .3, 6)
    assert not await player.js("q('.yqk-loop') && !q('.yqk-loop').hidden")
    print("通过  三秒里绕了", wraps, "圈，取消后接着往下放")
    # Restore the paused fixture after observing real playback beyond B.
    # The next check verifies that importing a season preserves that state.
    await press(player, "Space", " ")
    await value(pipe, "pause", True)
    await player.until("last.paused", 3)


async def share(panel, player):
    """贴一整段分享文字，只取出链接摆进输入框，不替人点确认。"""
    before = await panel.js("[last.entry, personal.length]")
    for page, text, want in ((panel, "【一段分享】 https://b23.tv/Abc012?share_source=copy 复制打开", "https://b23.tv/Abc012"),
                             (player, "看这个 https://www.bilibili.com/video/BV17Ky6zqETA/?p=2&spm_id_from=333 很好看", "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2")):
        await page.js("""{const d=new DataTransfer();d.setData('text/plain',%s);
            document.body.dispatchEvent(new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true}))}""" % json.dumps(text))
        await page.until("q('#yqk-url-input')?.value===%s" % json.dumps(want), 8)
        await asyncio.sleep(.6)
        assert await panel.js("[last.entry, personal.length]") == before and not await panel.js("!!last.loading")
        await both(page, panel, "分享文案-" + ("面板" if page is panel else "放映窗"))
        await click(page, "#yqk-drawer [data-act=drawer-close]")
        await page.until("q('#yqk-drawer').hidden", 4)
    print("通过  两扇窗里粘贴分享文字都只取出链接，没有自动打开")


async def season(panel, player, folder, pipe):
    """片单里加进一整季，按集数排，不打断正在放的。"""
    assert await pipe.get("pause")
    await player.until("last.paused", 3)                   # 页面晚一拍才知道暂停了
    before, count = await player.js("[last.entry, last.paused]"), await panel.js("personal.length")
    await panel.js("Array.from(document.querySelectorAll('[data-act=drawer-open]')).find(b=>b.offsetWidth).click()")
    await panel.until("!!q('#yqk-drawer [data-act=pick-folder]')", 5)
    await both(panel, panel, "添加影片")
    await click(panel, "#yqk-drawer [data-act=pick-folder]")
    if not os.environ.get("YQK_TEST_FOLDER"):
        await rig.file_dialog(panel, folder)
    await panel.until("personal.length===%d" % (count + 4), 12)
    said = await panel.js("q('#yqk-toast')?.innerText.replace(/\\s+/g,' ')")
    titles = ["EP%d.mkv" % n for n in (1, 2, 3, 10)]
    aliases = ["#" + hashlib.sha256(name.lower().encode()).hexdigest()[:16] for name in titles]
    assert await panel.js("personal.slice(-4).map(i=>i.name)") == aliases
    assert await panel.js("personal.slice(-4).map(i=>i.title)") == titles
    rows = await panel.js("Array.from(document.querySelectorAll('.yqk-row-title'),e=>e.textContent).slice(-4)")
    assert rows == titles, rows
    assert await player.js("[last.title, last.local_title]") == ["（隐藏的文件名）", "带章节.mkv"]
    assert await player.js("q('#yqk-deck-title').textContent") == "带章节.mkv"
    assert await player.js("[last.entry, last.paused]") == before, "导入不该打断正在放的"
    assert folder.name not in await panel.js(TEXT), "文件夹的名字和路径都不该出现"
    await both(panel, panel, "整季导入")
    print("通过  整季按 1、2、3、10 排好，没有打断播放。提示写着：", said)
    await climb(panel, player, pipe)


async def climb(panel, player, pipe):
    """拿刚导入的四集走一条放映路线：点开就有，出发就放第一部，点岔路换过去，放到片尾自己上一层。"""
    ready = "!!q('.sp-foot [data-sp=start]:not(:disabled)')"
    await click(panel, ".sp-strip[data-scope=personal]")
    await panel.until("document.querySelectorAll('.sp-map .sp-layer').length>=3 && " + ready, 5)
    await click(panel, "[data-sp=mine]")
    await click(panel, "[data-sp=none]")
    ids = await panel.js("Array.from(document.querySelectorAll('.sp-pick')).filter(b=>/EP\\d/.test(b.textContent)).map(b=>b.dataset.value)")
    assert len(ids) == 4, ids
    for i in ids:
        await panel.js("q('.sp-pick[data-value=\"%s\"]').click()" % i)
    await click(panel, "[data-sp=plan]")
    await panel.until("document.querySelectorAll('.sp-map .sp-layer').length===3 && " + ready, 5)
    assert "EP10" not in await panel.js("q('.sp-map').innerText"), "盲盒里是哪部，图上不写"
    assert await panel.js("document.querySelectorAll('.sp-wires path').length") == 4, "线没有画全"
    await both(panel, panel, "路线-点开就有")
    await click(panel, "[data-sp=start]")
    await player.until("last.local_title==='EP1.mkv' && last.ready && !last.loading", 10)
    await panel.until("!q('.yqk-route') && !!q('.sp-strip.live')", 5)

    async def finish(title):
        """跳到最后一秒，等它自己放到头，地图自己摊开。"""
        await player.until("last.local_title==='%s' && last.ready && !last.loading" % title, 10)
        await pipe.set("time-pos", await pipe.get("duration") - 1)
        await pipe.set("pause", False)
        await panel.until("last.ended && !!q('.yqk-route .sp-map')", 9)

    await finish("EP1.mkv")
    await panel.until("document.querySelectorAll('[data-sp=take]').length===2", 5)
    await both(panel, panel, "路线-单人岔路")
    await click(panel, "[data-sp=take][data-value=\"2\"]")
    await panel.until("q('.sp-node.miss')?.innerText.includes('EP2')", 5)
    await player.until("last.local_title==='EP3.mkv' && last.ready && !last.loading", 10)
    # 不等片尾，自己点看完了也行
    await panel.until("!q('.yqk-route')", 5)
    await click(panel, ".sp-strip[data-scope=personal]")
    await click(panel, "[data-sp=complete]")
    await panel.until("q('.sp-map').innerText.includes('盒里有 1 部')", 5)
    await click(panel, ".sp-map [data-sp=resolve]")
    await panel.until("q('.sp-map').innerText.includes('EP10')", 5)
    await finish("EP10.mkv")
    await panel.until("!!q('.sp-report') && !!q('.sp-seal')", 5)
    report = await panel.js("q('.sp-report').innerText")
    assert "遗憾岔路" in report and "月石 × 1" in report and "EP" not in report, report
    await both(panel, panel, "路线-单人散场")
    await click(panel, "[data-act=drawer-close]")
    print("通过  四集排成三层走到顶，点哪部放哪部，两次放到片尾都自己上一层，战报里没有本机文件名")


async def run(tmp, only=None):
    panel, _ = released(tmp)
    folder = Path(os.environ.get("YQK_TEST_FOLDER") or Path(tmp) / "某部番 第一季")
    folder.mkdir(exist_ok=True)
    source = Path(tmp) / "带章节.mkv"
    with_chapters(Path(panel.config).parent / "media/SyncCheck.mkv", source, CHAPTERS)
    for n in (10, 2, 1, 3):
        shutil.copyfile(source, folder / ("EP%d.mkv" % n))
    (folder / "EP1.ass").write_text("[Script Info]", encoding="utf-8")
    panel.args = [str(source)]
    try:
        player = await peers.boot(panel)
        await player.until("last.ready && last.dur>40", 15)
        await player.until("last.pos>.3", 8)
        pipe = peers.player_pipe(player)
        await pipe.connect(timeout=3)
        try:
            await press(player, "Space", " ")
            await value(pipe, "pause", True)
            for name, step in (("decoder", decoder), ("chapters", chapters), ("picture", picture),
                               ("sound", sound), ("frames", frames)):
                if not only or name in only:
                    await step(panel, player, pipe)
            if not only or "share" in only:
                await share(panel, player)
            if not only or "season" in only:
                await season(panel, player, folder, pipe)
            for page in (panel, player):
                assert await page.js("problems") == []
        finally:
            pipe.close()
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", metavar="STEPS")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-tools-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp, args.only and args.only.split(",")))
