"""真窗口里的本机看片小工具：上下两条字幕、夜里小声看、本机音轨、原画截图、同一文件夹的下一集、播放列表。

单个双窗客户端，全程本机，不联网。文件用真的拖放数据送进页面，不弹系统窗口；每一步都从页面上的按钮或按键走，再直接问 mpv 有没有真的变。
截图只验「存成图片」。「复制」会盖掉正在用电脑的人的剪贴板，由宿主的隔离检查 frame_clipboard 和网页检查负责。
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import wave

import test_hall_peers as peers
from test_desktop_dual import click, released
from test_desktop_tools import value

NIGHT = "yiqikan-night-balance"
SAID = "(q('#yqk-toast')?.innerText||'')"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.6)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("本机-" + name + ".png")))


async def press(page, code, key, **more):
    await page.js("document.body.dispatchEvent(new KeyboardEvent('keydown',%s))" % json.dumps(
        {"key": key, "code": code, "bubbles": True, "cancelable": True, **more}))


async def give(page, file, at):
    """真的拖放数据，落在页面自己的位置上，由页面自己处理。"""
    x, y = await page.js("(r=>[r.x+r.width/2,r.y+r.height/2])(q(%s).getBoundingClientRect())" % json.dumps(at))
    data = {"items": [], "files": [str(file)], "dragOperationsMask": 1}
    for kind in ("dragEnter", "dragOver", "drop"):
        await page.cdp.send("Input.dispatchDragEvent", {"type": kind, "x": x, "y": y, "data": data}, session=page.session)


async def menu(player, tab):
    """J 打开的那一叠，按名字翻到要的那页。"""
    await player.js("q('#yqk-toast [data-act=toast-dismiss]')?.click()")
    if await player.js("q('#yqk-tools').hidden"):
        await press(player, "KeyJ", "j")
        await player.until("!q('#yqk-tools').hidden", 4)
    if tab == "audio":
        await click(player, "#yqk-tools [data-action=audio]")


async def subs(pipe):
    return [t["id"] for t in await pipe.get("track-list") if t["type"] == "sub"]


async def captions(player, pipe, folder):
    lines = {"日本語": "もう一つは上に", "中文": "主字幕照旧在下面"}
    for name, text in lines.items():
        srt = folder / (name + ".srt")
        srt.write_text("1\n00:00:00,000 --> 00:01:00,000\n%s\n" % text, encoding="utf-8")
        had = len(await subs(pipe))
        await give(player, srt, "#video-slot")
        await player.until("/已加载本地字幕/.test(%s)" % SAID, 8)
        for _ in range(60):
            if len(await subs(pipe)) > had:
                break
            await asyncio.sleep(.05)
    ids = await subs(pipe)
    down = await value(pipe, "sid", lambda v: v == ids[-1])
    up = ids[-2]
    await menu(player, "subtitle")
    await player.until("!!q('#subtitle-list [data-second=\"%d\"]')" % up, 6)
    assert not await player.js("!!q('#subtitle-list [data-second=\"%d\"]')" % down), "正当主字幕的那条不用叠"
    await click(player, '#subtitle-list [data-second="%d"]' % up)
    await value(pipe, "secondary-sid", up)
    assert await pipe.get("sid") == down
    await value(pipe, "sub-text", lines["中文"])
    await value(pipe, "secondary-sub-text", lines["日本語"])
    await player.until("q('#subtitle-list [data-second=\"%d\"]').getAttribute('aria-pressed')==='true'" % up, 4)
    names = await player.js("Array.from(document.querySelectorAll('#subtitle-list [data-track]'), b => b.textContent)")
    assert names == [f"{up} · 日本語.srt", f"{down} · 中文.srt"], names
    assert str(folder) not in await player.js("document.body.innerText")
    await shot(player, "两条字幕")
    if os.environ.get("YQK_SHOTS"):                          # 藏着的窗口停着时不重画，请播放器自己连字幕一起截
        await pipe.command("screenshot-to-file", str(Path(os.environ["YQK_SHOTS"]) / "本机-两条字幕-画面.png"), "window")
    print("通过  两条字幕上下各放一条，主字幕没动")
    return up


async def snaps(player, pipe, data):
    """画面上叠着两条字幕时存一张，收起来再存一张，两张一模一样才算「原画面」。"""
    folder, taken = data / "screenshots", []
    for hide in (False, True):
        if hide:
            await click(player, "#subtitle-list [data-second][aria-pressed=true]")
            await value(pipe, "secondary-sid", lambda v: v in ("no", False))
            await click(player, "#subtitle-list [data-action=subtitle-toggle]")
            await value(pipe, "sub-visibility", False)
            await asyncio.sleep(.6)                          # 后端半秒里只收一张
        await press(player, "KeyS", "S", shiftKey=True)
        for _ in range(100):
            files = sorted(folder.glob("*.png")) if folder.is_dir() else []
            if len(files) > len(taken):
                break
            await asyncio.sleep(.05)
        new = [f for f in files if f not in taken]
        assert len(new) == 1, files
        await player.until("%s.includes(%s)" % (SAID, json.dumps(new[0].name)), 5)
        taken += new
    first, second = (f.read_bytes() for f in taken)
    size = struct.unpack(">II", first[16:24])
    assert first[:8] == b"\x89PNG\r\n\x1a\n" and list(size) == [await pipe.get("video-params/w"), await pipe.get("video-params/h")], size
    assert first == second, "截的是原画面，不该带上字幕"
    assert str(folder) not in await player.js("document.body.innerText"), "只说文件名，不说在哪个文件夹"
    await click(player, "#subtitle-list [data-action=subtitle-toggle]")
    await value(pipe, "sub-visibility", True)
    print("通过  截图存进数据目录，%d×%d，不带字幕" % size)


async def night(player, pipe):
    async def mine():
        return any(row.get("label") == NIGHT for row in await pipe.get("af") or [])

    async def turned(on):
        for _ in range(80):
            if await mine() == on:
                return
            await asyncio.sleep(.05)
        raise AssertionError(await pipe.get("af"))

    before = await pipe.get("volume")
    await menu(player, "audio")
    await player.until("q('[data-tune=loud]')?.textContent==='开启'", 6)
    await click(player, "[data-tune=loud]")
    await turned(True)
    await player.until("q('[data-tune=loud]').textContent==='已开启'", 4)
    assert await pipe.get("volume") == before
    await shot(player, "夜里小声看")
    print("通过  夜里小声看真的挂上了，音量没动")


async def dub(player, pipe, folder):
    for n, name in enumerate(("配音", "导演讲解"), 1):         # 样片自己没有声音，加两条才看得出换没换
        wav = folder / (name + ".wav")
        with wave.open(str(wav), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(bytes(8000 * 2 * 45))
        await player.js("q('#yqk-toast [data-act=toast-dismiss]')?.click()")
        await give(player, wav, "#video-slot")
        await value(pipe, "aid", n, 8)
        await player.until("/换成本机音轨了/.test(%s)" % SAID, 6)
    assert await pipe.get("current-tracks/audio/external") is True
    await player.until("q('#audio-list [aria-pressed=true]')?.dataset.voice==='2'", 6)
    assert await player.js("document.querySelectorAll('#audio-list [data-voice]').length") == 2
    names = await player.js("Array.from(document.querySelectorAll('#audio-list [data-voice] > span'), s => s.textContent)")
    assert names == ["配音.wav", "导演讲解.wav"], names
    assert str(folder) not in await player.js("document.body.innerText")
    await shot(player, "本机音轨")
    await click(player, "#yqk-tools [data-action=close]")
    print("通过  拖进来的本机音轨马上换上，声音列表跟着变")


async def onward(panel, player, pipe):
    titles = "personal.map(i=>i.title)"
    kept = await panel.js(titles)
    ready = "q('#yqk-btn-next') && !q('#yqk-btn-next').hidden && q('#yqk-btn-next').title.includes('%s')"
    await player.until(ready % "EP2.mkv", 8)
    await pipe.set("time-pos", await pipe.get("duration") - 1.5)
    await pipe.set("pause", False)
    await player.until("last.ended", 10)
    await player.until("!q('#yqk-ending').hidden && q('#yqk-ending strong').textContent.startsWith('下一集')", 6)
    assert await player.js("last.local_title") == "EP1.mkv", "不点就停在这儿"
    assert "下一集" not in await panel.js(SAID) and await panel.js("q('#yqk-ending').hidden"), "只有画面那个窗口说"
    await shot(player, "放完提下一集")
    await click(player, "#yqk-ending [data-act=ending-episode]")
    await player.until("last.local_title==='EP2.mkv' && last.ready && !last.loading && last.pos>.2", 12)
    await press(player, "KeyJ", "j")                         # 换了片，开关还跟着播放器，得重新问出来
    await player.until("!q('#yqk-tools').hidden", 4)
    await click(player, "#yqk-tools [data-action=audio]")
    await player.until("q('[data-tune=loud]')?.textContent==='已开启'", 6)
    await click(player, "[data-tune=loud]")
    await player.until("q('[data-tune=loud]').textContent==='开启'", 4)
    assert not any(row.get("label") == NIGHT for row in await pipe.get("af") or [])
    await click(player, "#yqk-tools [data-action=close]")
    await player.until(ready % "EP10.mkv", 8)
    await press(player, "KeyN", "n")
    await player.until("last.local_title==='EP10.mkv' && last.ready && !last.loading", 12)
    await player.until("q('#yqk-btn-next').hidden", 6)
    assert "下一集" not in await player.js(SAID), "换了片，上一部的那句收起来"
    assert await panel.js(titles) == [*kept, "EP2.mkv", "EP10.mkv"], "和平时打开影片一样记在后面，原来的顺序不动"
    print("通过  EP1 放完提一句，点了才放 EP2，再按 N 到 EP10，后面没有了就收起按钮，片单原来的顺序不动")


async def lists(panel, player, pipe, folder):
    before, count = await player.js("last.entry"), await panel.js("personal.length")
    # onward 已将前三集加入片单。此时才放入新样片，避免干扰「下一集」探测。
    for name in ("EP11.mkv", "EP12.mkv"):
        shutil.copyfile(folder / "EP1.mkv", folder / name)
    wanted = folder / "清单.m3u8"
    wanted.write_text("#EXTM3U\n#EXTINF:-1,乱写的名字\nEP12.mkv\nEP11.mkv\n", encoding="utf-8")
    await give(panel, wanted, "#yqk-landing")
    await panel.until("personal.length===%d" % (count + 2), 10)
    assert await panel.js("personal.slice(-2).map(i=>i.title)") == ["EP12.mkv", "EP11.mkv"], "照清单里的顺序"
    said = " ".join((await panel.js(SAID)).split())
    await shot(panel, "导入播放列表")
    queued = await panel.js("personal.map(i=>i.id)")
    await give(panel, wanted, "#yqk-landing")
    await panel.until("/都已经在片单里/.test(%s)" % SAID, 8)
    assert await panel.js("personal.map(i=>i.id)") == queued, "再次导入同一份清单不重复添加"
    wanted.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\npart.ts\n", encoding="utf-8")
    await give(panel, wanted, "#yqk-landing")
    await panel.until("!!q('#yqk-toast [data-act=drawer-url]')", 8)
    assert await panel.js("personal.length") == count + 2 and await player.js("last.entry") == before
    print("通过  播放列表照顺序加进片单，不打断正在放的；在线清单换个去处。提示写着：", said)


async def run(tmp):
    panel, _ = released(tmp)
    folder = Path(tmp) / "某部番"
    folder.mkdir()
    for n in (10, 2, 1):
        shutil.copyfile(Path(panel.config).parent / "media/SyncCheck.mkv", folder / ("EP%d.mkv" % n))
    panel.args = [str(folder / "EP1.mkv")]
    try:
        player = await peers.boot(panel)
        await player.until("last.ready && last.dur>40 && last.pos>.3", 20)
        pipe = peers.player_pipe(player)
        await pipe.connect(timeout=3)
        try:
            await press(player, "Space", " ")
            await value(pipe, "pause", True)
            await captions(player, pipe, folder)
            await snaps(player, pipe, Path(panel.data))
            await night(player, pipe)
            await dub(player, pipe, folder)
            await onward(panel, player, pipe)
            await lists(panel, player, pipe, folder)
            for page in (panel, player):
                assert await page.js("problems") == []
        except BaseException:
            for name, page in (("面板", panel), ("放映窗", player)):
                print("现场 ", name, await page.js("[last.local_title,last.pos,last.ended,%s,q('#yqk-tools').innerText.slice(0,200)]" % SAID))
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-local-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
