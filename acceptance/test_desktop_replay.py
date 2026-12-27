"""真窗口里的陪看票、默契加速、撤销跳转和连接诊断：两个双窗客户端同看一部片。

票从系统文件窗口打开，回执从系统文件窗口存下。只向测试进程发窗口消息，不动鼠标和键盘，但窗口看得见。
票的格式、权限和弱网由 test_replay*.py、test_nitro.py、test_seek_undo.py 验收，这里看真界面能不能走通。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_dual import click, rig
from test_desktop_marks import open_tool

TICKET = [
    {"kind": "note", "at": 1, "text": "我先来占个座，给你留了桶爆米花。"},
    {"kind": "quiz", "at": 2.5, "text": "猜猜我在第八秒举哪面小旗？", "options": ["暂停歇会儿", "高能来了"], "answer": 1, "reveal_at": 8},
    {"kind": "highlight", "at": 8, "text": "高能来了！"},
]


async def shot(page, name, wait=.4):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(wait)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("replay-" + name + ".png")))


async def pick(app, page, sel, path):
    """按下按钮后，在文件窗口里填好路径。隐身的测试宿主不弹窗口，路径由环境变量给。"""
    await click(page, sel)
    if not os.environ.get("YQK_TEST_OPEN"):
        await rig.file_dialog(app, path)


async def ticket(host, player, viewer, folder, pipe):
    source, receipt = Path(os.environ.get("YQK_TEST_OPEN") or folder / "朋友的票.yqk-replay.json"), folder / "回执.yqk-replay.json"
    if not source.exists():
        source.write_text(json.dumps({"format": "yiqikan.replay", "version": 1, "events": TICKET}, ensure_ascii=False), encoding="utf-8")
    count = len(json.loads(source.read_text(encoding="utf-8"))["events"])
    await player.js("hallRequest('control.pause',{scope:'room'})")
    await player.until("last.paused && room.playback.paused", 5)
    await player.js("""window.stage=[];window.stageLine=new BroadcastChannel('yqk.hall');
        stageLine.onmessage=({data:m})=>{if(m.t==='say'||m.t==='seats')stage.push(m)}""")
    await open_tool(player, "#yqk-btn-marks")
    await click(player, "#yqk-tools [data-action=replay]")
    await pick(host, player, "[data-replay=open]", source)
    await player.until("!!q('[data-replay=save]') && q('.replay-box').innerText.includes('共 %d 条')" % count, 8)
    await player.until("stage.some(m=>m.t==='seats'&&m.list.some(s=>s.name==='陪看'&&s.ghost))", 4)
    await click(player, "#yqk-tools [data-action=close]")
    # The seek response acknowledges dispatch only. Start the cue test once
    # the public clock, replay cursor and paused decoder agree on the landing.
    # An import inside the first cue's landing band may already have spoken.
    await player.js("""stage.length=0; window.ticketEvents=[];
        chrome.webview.addEventListener('message',({data:m})=>{
            if(m.type==='replay.updated' && m.payload.loaded) ticketEvents.push('loaded');
            if(m.type==='replay.cue') ticketEvents.push(m.payload.cue.kind);
        })""")
    previous = await player.js("room.playback.rev")
    await player.js("hallRequest('control.seek',{pos:.2,mode:'absolute',scope:'room'})")
    await player.until(f"room.playback.rev>{previous} && room.playback.paused && "
                       "Math.abs(room.playback.pos-.2)<.05 && last.paused && !last.buffering && "
                       "Math.abs(last.pos-.2)<.15 && ticketEvents.includes('loaded')", 5)
    pts = await pipe.get("time-pos")
    assert pts is not None and abs(pts - .2) < .15, pts
    print("ticket seek confirmed, decoder PTS", pts)
    await player.js("hallRequest('control.play',{scope:'room'})")
    try:
        await player.until("ticketEvents.includes('note') && "
                           "stage.some(m=>m.t==='say'&&m.from==='陪看'&&m.text.includes('占个座'))", 6)
    except AssertionError:
        print("ticket delivery", await pipe.get("time-pos"),
              await player.js("[last.paused,room.playback.paused,room.playback.rev,ticketEvents,stage.map(m=>m.t),problems]"))
        raise
    assert await player.js("document.querySelectorAll('.cue').length") == 0
    await shot(player, "说话", .5)
    await player.until("!!q('.cue.is-quiz')", 5)
    box = await player.js("(()=>{const a=q('.cue').getBoundingClientRect(),b=q('#video-slot').getBoundingClientRect();return [a.left>=b.left,a.bottom<b.top+b.height*.7]})()")
    assert box == [True, True], box
    await shot(player, "猜题")
    await click(player, '[data-cue-pick="1"]')
    await player.until("q('.cue small').textContent.startsWith('选好了')", 4)
    await player.until("q('.cue.is-quiz small')?.textContent==='猜对了！'", 9)
    # The panel clock can lag by one broadcast. Measure the decoder at reveal.
    at = await pipe.get("time-pos")
    print("reveal decoder PTS", at, "panel snapshot", await player.js("last.pos"))
    assert 7.5 < at < 10.5, at
    await shot(player, "揭晓")
    await open_tool(player, "#yqk-btn-marks")
    await click(player, "#yqk-tools [data-action=replay]")
    await player.js("{const i=q('[name=say]');i.value='这题我会';i.dispatchEvent(new InputEvent('input',{bubbles:true}));q('[data-replay-form=react]').requestSubmit()}")
    await player.until("q('[name=say]').value===''", 4)
    await shot(player, "弹层")
    await pick(host, player, "[data-replay=save]", receipt)
    await player.until("document.body.innerText.includes('回执存好了')", 6)
    words = [e["text"] for e in json.loads(receipt.read_text(encoding="utf-8"))["events"]]
    assert "我选了 B · 高能来了" in words and "这题我会" in words, words
    assert await viewer.js("document.querySelectorAll('.cue').length") == 0
    assert not await viewer.js("hallRequest('replay.get',{entry:last.entry}).then(r=>r.loaded)")
    await click(player, '[data-replay="1"]')
    await player.until("q('.replay-box output').textContent==='+1 秒'", 4)
    assert await player.js("hallRequest('replay.get',{entry:last.entry}).then(r=>r.offset)") == 1
    assert await player.js("room.source_offset") == 0, "the ticket offset leaked into the room alignment"
    await click(player, "[data-replay=zero]")
    await player.until("q('.replay-box output').textContent==='0 秒'", 4)
    await click(player, "[data-replay=unload]")
    await player.until("!!q('[data-replay=open]')", 4)
    print("通过  从文件打开朋友的票，小人到点说话，猜题按时揭晓，回执带着选择和吐槽，对方没有")


async def nitro(player, viewer, pipes):
    await click(player, "#yqk-tools [data-action=close]")
    for p in (player, viewer):
        await p.until("room.nitro?.available && q('#yqk-btn-nitro')?.hidden===false", 8)
    hold = "q('#yqk-btn-nitro').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:1}))"
    free = "window.dispatchEvent(new PointerEvent('pointerup',{button:0,pointerId:1}))"
    await player.js(hold)
    await viewer.until("q('#yqk-btn-nitro').textContent==='1/2' && q('#yqk-btn-nitro').classList.contains('calling')", 4)
    assert await pipes[0].get("speed") == 1
    await viewer.js(hold)
    for p in (player, viewer):
        await p.until("room.nitro.active && !q('#yqk-boost').hidden && q('#yqk-boost').textContent.includes('默契加速')", 5)
    await asyncio.sleep(1.4)                                # 分几步升上去
    speeds = [await p.get("speed") for p in pipes]
    assert all(v > 1.7 for v in speeds), speeds
    await shot(player, "默契加速", .1)
    await viewer.js(free)
    for p in (player, viewer):
        await p.until("!room.nitro?.active && q('#yqk-boost').hidden", 5)
    await player.js(free)
    await asyncio.sleep(.8)
    speeds = [await p.get("speed") for p in pipes]
    assert all(abs(v - 1) < .06 for v in speeds), speeds
    print("通过  一人按住时对方看到 1/2，两人都按住一起 2 倍速，松开一个就都恢复")


async def undo(player, viewer, pipes):
    await player.js("hallRequest('control.pause',{scope:'room'})")
    await viewer.until("last.paused", 5)
    await player.js("hallRequest('control.seek',{pos:12,mode:'absolute',scope:'room'})")
    await viewer.until("Math.abs(last.pos-12)<.6", 6)
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await player.js("""{const s=q('#yqk-seek');s.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0}));
        s.value=40;s.dispatchEvent(new Event('input',{bubbles:true}));window.dispatchEvent(new PointerEvent('pointerup',{button:0}));s.dispatchEvent(new Event('change',{bubbles:true}))}""")
    await viewer.until("Math.abs(last.pos-40)<1.2", 6)
    await player.until("!q('#yqk-undo').hidden && q('#yqk-undo').innerText.includes('大家一起') && !q('#yqk-undo button').disabled", 5)
    await shot(player, "撤销")
    await click(player, "#yqk-undo button")
    for p in (player, viewer):
        await p.until("Math.abs(last.pos-12)<1", 6)
    assert await player.js("q('#yqk-undo').hidden")
    spots = [await p.get("time-pos") for p in pipes]
    assert abs(spots[0] - spots[1]) < .3, spots
    print("通过  拖远了出现撤销，点一下两边都回到原处")


async def diagnose(player, host):
    await player.js("""window.copied=[];Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{copied.push(t)}}})""")
    await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await click(player, "[data-tool=net]")
    await player.until("/\\d+ ms/.test(q('.net-rows')?.innerText||'')", 6)
    await shot(player, "诊断")
    await click(player, "[data-net=copy]")
    await player.until("copied.length===1", 4)
    text, secrets = await player.js("copied[0]"), ("观影小屋", "小橘", "阿蓝", "127.0.0.1", "SyncCheck", "yqk://", "YQK")
    assert "一起看" in text and not any(word in text for word in secrets), text
    await click(player, "#yqk-tools [data-action=close]")
    await click(host, ".yqk-room-title [data-tool=net]")
    await host.until("/\\d+ ms/.test(q('.net-rows')?.innerText||'')", 6)
    await shot(host, "面板诊断")
    await click(host, "#yqk-tools [data-action=close]")
    print("通过  房间状态和小面板都能点开诊断，复制的摘要不带房间、昵称和地址")


async def verify(host, player, guest, viewer):
    pipes = peers.player_pipe(player), peers.player_pipe(viewer)
    try:
        await asyncio.gather(*(p.connect(timeout=3) for p in pipes))
        folder = Path(os.environ["YQK_TEST_OPEN"]).parent if os.environ.get("YQK_TEST_OPEN") else Path(host.config).parent
        await ticket(host, player, viewer, folder, pipes[0])
        await nitro(player, viewer, pipes)
        await undo(player, viewer, pipes)
        await diagnose(player, host)
    finally:
        for pipe in pipes:
            pipe.close()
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
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-replay-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
