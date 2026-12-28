"""真窗口里的书签、音轨和字幕时间：两个客户端同看一部片，全都只影响自己。

界面走真实按钮、按键和弹层。存盘、脱敏和各种错误由 test_bookmarks.py、test_tracks.py 验收。
不碰系统剪贴板。保存窗口会显示出来，加 --dialog 才走一遍，只发窗口消息，不动鼠标和键盘。
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, drag, rig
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
    out = folder / "票根 测试.md"
    await player.js("""window.saveReplies=[];
        chrome.webview.addEventListener('message', ({data:m})=>{
          if(m.ok && typeof m.data?.saved==='boolean' && typeof m.data.cancelled==='boolean')
            saveReplies.push(m.data);
        })""")
    await click(player, "[data-mark-act=save]")
    await rig.file_dialog(player)
    await player.until("saveReplies.length===1", 5)
    assert await player.js("saveReplies[0]") == {"saved": False, "cancelled": True}
    assert not out.exists() and not await player.js("document.body.innerText.includes('票根已保存')")
    await click(player, "[data-mark-act=save]")
    await rig.file_dialog(player, out)
    await player.until("saveReplies.length===2 && document.body.innerText.includes('票根已保存')", 6)
    assert await player.js("saveReplies[1]") == {"saved": True, "cancelled": False}
    assert out.read_bytes() == text.encode("utf-8")
    print("通过  保存窗口能取消，存下的文件和票根原文一致，UTF-8 不带 BOM")


async def save_replay(host, player, viewer):
    """Save a draft from the list, without sending private annotations to the peer."""
    from yqk.replay_format import loads
    folder = Path(host.config).parent
    await click(player, "[data-mark-act=back]")
    for note, hot in [("这条会被合并", False), ("https://example.org/?key=PRIVATE", True)]:
        await host.js("hallRequest('bookmark.add',{entry:last.entry,pos:25,note:%s,highlight:%s})" %
                      (json.dumps(note), json.dumps(hot)))
    await player.until(ROWS + ".length===6", 4)
    sel = "[data-mark-act=replay]"
    await player.js("saveReplies.length=0")
    await click(player, sel)
    await rig.file_dialog(player)
    await player.until("saveReplies.length===1", 5)
    assert await player.js("saveReplies[0]") == {"saved": False, "cancelled": True}
    for index, include in enumerate((False, True), 1):
        path = folder / ("带备注.yqk-replay.json" if include else "纯时间.yqk-replay.json")
        if include:
            await click(player, "[data-mark-act=with-notes]")
        await click(player, sel)
        await rig.file_dialog(player, path)
        await player.until("saveReplies.length===%d" % (index + 1), 6)
        reply = await player.js("saveReplies.at(-1)")
        events = loads(path.read_text(encoding="utf8"))["events"]
        assert reply["saved"] and reply["count"] == len(events) == len({e["at"] for e in events})
        assert reply["merged"] == 6 - len(events) and reply.get("hidden_notes", 0) == int(include)
        assert set(reply) <= {"saved", "cancelled", "count", "merged", "hidden_notes"}
        assert events[-1] == {"kind": "highlight", "text": "高能", "at": 25}
        assert ("面板这边加的" in str(events)) == include
        assert not any(s in str(events) for s in ("PRIVATE", "https", "合并", "SyncCheck", "观影小屋"))
        assert not await viewer.js("!!q('.yqk-flags i')")
        if os.environ.get("YQK_SHOTS"):
            (Path(os.environ["YQK_SHOTS"]) / path.name).write_bytes(path.read_bytes())
    await shot(player, "saved-replay")
    print("通过  系统窗口取消、默认导出、带备注导出、脱敏隐藏、同刻高能优先和对端隔离")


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
    await shot(player, "replay-export")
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
    notes = "q('[data-mark-act=notes]')?.getAttribute('aria-checked')"
    assert await player.js(notes) == "false"
    await click(player, "[data-mark-act=notes]")
    await player.until(notes + "==='true' && q('.mark-ticket').innerText.includes('主角第一次变身')", 4)
    await click(player, "[data-mark-act=copy]")
    await player.until("copied.length===2", 3)
    rich = await player.js("copied[1]")
    assert "主角第一次变身" in rich and "面板这边加的" in rich
    assert not any(word in rich for word in ("SyncCheck", "观影小屋", "小橘", "\\"))
    if "--dialog" in sys.argv:
        await save(player, Path(host.config).parent, rich)
    await click(player, "[data-mark-act=back]")
    await click(player, "[data-mark-act=ticket]")
    await player.until(notes + "==='false' && !q('.mark-ticket em')", 4)
    await click(player, "[data-mark-act=copy]")
    await player.until("copied.length===3", 3)
    assert await player.js("copied[2]") == text
    if "--dialog" in sys.argv:
        await save_replay(host, player, viewer)
    assert await viewer.js("!room.private && !last.paused && !room.playback.paused")
    assert await viewer.js("hallRequest('bookmark.list',{entry:last.entry}).then(p=>p.items.length)") == 0
    print("通过  票根明确勾选才附备注，重开不附带，跳书签时朋友继续播放且未收到书签")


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
        # Local paths must enter through the native drop channel, never "open".
        await drag(host, {"items": [], "files": [str(movie)]}, "play")
        await player.until("last.ready && last.dur>7 && last.dur<9", 10)
        await player.js("hallRequest('control.pause',{})")
        await player.until("last.paused && %s===0 && !q('#yqk-btn-marks').hidden" % FLAGS, 5)
        await drag(host, {"items": [], "files": [str(srt)]}, "queue")
        await host.until("document.body.innerText.includes('已加载本地字幕')", 5)

        await open_tool(player, "#yqk-btn-sub")
        await player.until("q('#yqk-tools [data-action=audio]')?.hidden===false", 4)
        await click(player, "#yqk-tools [data-action=audio]")
        names = "Array.from(document.querySelectorAll('#audio-list [data-voice]'),b=>b.dataset.name)"
        # Audio delay alone exposes this tab before the track query has returned.
        await player.until("!!q('#audio-list [data-voice]')", 4)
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
