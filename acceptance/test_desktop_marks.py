"""真窗口里的书签、音轨和字幕时间：两个客户端同看一部片，全都只影响自己。

界面走真实按钮、按键和弹层。存盘、脱敏和各种错误由 test_bookmarks.py、test_tracks.py 验收。
不碰系统剪贴板。保存窗口会显示出来，加 --dialog 才走一遍，只发窗口消息，不动鼠标和键盘。
"""
import asyncio
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, drag
from test_tracks import bilingual

ROWS = "Array.from(document.querySelectorAll('.mark-go'),b=>Array.from(b.children,x=>x.textContent).join(' '))"
FLAGS = "document.querySelectorAll('.yqk-flags i').length"


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.5)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("marks-" + name + ".png")))


async def press(page, key, **more):
    await page.js("document.body.dispatchEvent(new KeyboardEvent('keydown',%s))" % json.dumps(
        {"key": key, "bubbles": True, "cancelable": True, **more}))


async def open_tool(page, sel):
    # 没人动鼠标时播控栏会自己收起。先唤醒，弹层开着就不会再收
    await page.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await click(page, sel)


async def save(player, folder, text):
    """第一次取消，第二次存下来，核对文件和票根原文一字不差。"""
    user, out = ctypes.WinDLL("user32"), folder / "票根 测试.md"
    user.SendMessageW.argtypes = user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p)
    walk = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def find(parent, match):
        got = []

        def see(hwnd, _):
            name, title, pid = ctypes.create_unicode_buffer(99), ctypes.create_unicode_buffer(99), wintypes.DWORD()
            user.GetClassNameW(hwnd, name, 99)
            user.GetWindowTextW(hwnd, title, 99)
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == player.proc.pid and match(name.value, title.value, user.GetDlgCtrlID(hwnd)):
                got.append(hwnd)
            return True

        user.EnumChildWindows(wintypes.HWND(parent), walk(see), 0) if parent else user.EnumWindows(walk(see), 0)
        return got

    for press in (2, 1):                    # IDCANCEL、IDOK
        await click(player, "[data-mark-act=save]")
        for _ in range(60):
            await asyncio.sleep(.1)
            box = find(None, lambda name, title, _: name == "#32770" and title == "保存观影票根")
            edit = box and find(box[0], lambda name, _, key: name == "Edit" and key == 1001)
            if edit:
                break
        assert edit, "没有等到保存窗口"
        await asyncio.sleep(.4)
        path = ctypes.create_unicode_buffer(str(out))
        user.SendMessageW(edit[0], 0x000C, 0, ctypes.cast(path, ctypes.c_void_p))
        user.PostMessageW(box[0], 0x0111, press, None)
        if press == 1:
            await player.until("document.body.innerText.includes('票根已保存')", 6)
        else:
            await asyncio.sleep(.6)
            assert not out.exists() and not await player.js("document.body.innerText.includes('票根已保存')")
    assert out.read_bytes() == text.encode("utf-8")
    print("通过  保存窗口能取消，存下的文件和票根原文一致，UTF-8 不带 BOM")


async def bookmarks(host, player, guest, viewer):
    for p in (player, viewer):
        await p.until("q('#yqk-btn-marks')?.hidden===false", 6)
    await player.js("""window.copied=[];
        Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{copied.push(t)}}})""")
    await open_tool(player, "#yqk-btn-marks")
    go = "q('.mark-form .primary').textContent"
    assert (await player.js(go)).startswith("在 00:")
    await click(player, ".mark-form .primary")
    await player.until(ROWS + ".length===1", 4)
    await player.js("""{const i=q('.mark-note input');i.focus();i.value='主角第一次变身';
        i.dispatchEvent(new InputEvent('input',{bubbles:true}))}""")
    typed = await player.js(go)
    start = await player.js("last.pos")
    await player.until("last.pos>%s" % (start + 1.2), 5)
    assert await player.js(go) == typed, "the noted moment moved while typing"
    await click(player, "[data-mark-act=hot]")
    await player.js("q('.mark-form').requestSubmit()")
    await player.until(ROWS + ".length===2 && !!q('.mark-row.hot')", 4)
    await shot(player, "list")
    await click(player, "#yqk-tools [data-action=close]")
    await press(player, "b")
    await player.until(FLAGS + "===3", 4)
    await host.js("hallRequest('bookmark.add',{entry:last.entry,pos:20,note:'面板这边加的'})")
    await player.until(FLAGS + "===4", 4)
    await shot(player, "flags")
    await shot(host, "panel")
    title = "q('.panel-grip span')"
    assert await host.js("%s.textContent==='观影小屋' && %s.scrollWidth<=%s.clientWidth && "
                         "q('.panel-room [data-act=mode-solo]').offsetWidth>0" % (title, title, title)), "the room name is cut"
    assert not await viewer.js("!!q('.yqk-flags i')"), "bookmarks leaked to the other viewer"
    assert await viewer.js("hallRequest('bookmark.list',{entry:last.entry}).then(p=>p.items.length)") == 0
    print("通过  按钮和按键都能插眼，写备注时停在那一刻，另一窗口的改动即时出现，朋友那边没有")

    await open_tool(player, "#yqk-btn-marks")
    await player.until(ROWS + ".length===4", 4)
    rows = await player.js(ROWS)
    times = [row.split()[0] for row in rows]            # 同一秒里的两个书签，文字先后不算数
    assert times == sorted(times) and rows[-1] == "00:20 面板这边加的", rows
    assert await player.js("q('.marks-box').innerText.includes('只有自己跳过去，朋友继续看')")
    await click(player, ".mark-go")
    await player.until("room.private && last.pos<6", 5)
    await click(player, "[data-mark-act=ticket]")
    await player.until("document.querySelectorAll('.mark-ticket li').length===4", 4)
    await shot(player, "ticket")
    await click(player, "[data-mark-act=copy]")
    await player.until("copied.length===1", 3)
    text = await player.js("copied[0]")
    assert text.startswith("# 一起看 · 观影票根") and "高能" in text
    assert not any(word in text for word in ("主角", "面板", "SyncCheck", "观影小屋", "小橘", "\\")), text
    # 只问宿主认不认识，空内容不会打开保存窗口
    assert await player.js("hallRequest('window.save_text',{text:''}).catch(e=>e.message)") == "INVALID_TEXT"
    if "--dialog" in sys.argv:
        await save(player, Path(host.config).parent, text)
    assert await viewer.js("!room.private && !last.paused && !room.playback.paused")
    print("通过  跳书签只动自己，票根不带备注、片名、房间和昵称，复制走本机，朋友继续放映")


async def tracks(host, player, viewer):
    folder = Path(host.config).parent
    pipe, other = peers.player_pipe(player), peers.player_pipe(viewer)
    try:
        await asyncio.gather(pipe.connect(timeout=3), other.connect(timeout=3))
        frame, movie, srt = folder / "frame.jpg", folder / "双音轨测试.mkv", folder / "测试字幕.srt"
        await pipe.command("screenshot-to-file", str(frame), "video")
        movie.write_bytes(bilingual(frame.read_bytes()))
        srt.write_text("1\n00:00:00,000 --> 00:00:07,500\n字幕时间测试\n", encoding="utf-8-sig")
        before = await other.get("aid"), await other.get("sub-delay")
        await player.js("hallRequest('open',{input:%s})" % json.dumps(str(movie)))
        await player.until("last.ready && last.dur>7 && last.dur<9", 10)
        await player.js("hallRequest('control.pause',{})")
        await player.until("last.paused && %s===0 && !q('#yqk-btn-marks').hidden" % FLAGS, 5)
        await drag(host, {"items": [], "files": [str(srt)]}, "queue")
        await host.until("document.body.innerText.includes('已加载本地字幕')", 5)

        await open_tool(player, "#yqk-btn-sub")
        await player.until("q('#yqk-tools [data-action=audio]')?.hidden===false", 4)
        await click(player, "#yqk-tools [data-action=audio]")
        names = "Array.from(document.querySelectorAll('#audio-list [data-voice]'),b=>b.dataset.name)"
        assert await player.js(names) == ["日语", "中文"]
        assert await pipe.get("aid") == 1
        await click(player, '#audio-list [data-voice="2"]')
        await player.until("q('#audio-list [aria-pressed=true]')?.dataset.voice==='2'", 4)
        assert await pipe.get("aid") == 2
        await shot(player, "audio")

        await click(player, "#yqk-tools [data-action=subtitles]")
        await player.until("!!q('#subtitle-list output')", 4)
        await player.js("for(const n of ['0.5','0.5','-0.1'])q('#subtitle-list [data-shift=\"'+n+'\"]').click()")
        await player.until("q('#subtitle-list output').textContent==='晚 0.9 秒'", 4)
        assert abs(await pipe.get("sub-delay") - .9) < .001
        await shot(player, "subtitle")
        await click(player, '#subtitle-list [data-shift="0"]')
        await player.until("q('#subtitle-list output').textContent==='0 秒'", 4)
        assert await pipe.get("sub-delay") == 0
        assert (await other.get("aid"), await other.get("sub-delay")) == before
        print("通过  真 mpv 换了音轨、字幕前后各调一次再归零，换片后旧书签不残留，朋友那边不变")
    finally:
        pipe.close()
        other.close()


async def verify(host, player, guest, viewer):
    await bookmarks(host, player, guest, viewer)
    await tracks(host, player, viewer)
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-marks-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
