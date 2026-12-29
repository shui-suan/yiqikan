"""在隔离的正式程序副本中验证双端胶囊与真实票图。--single 验证 AB 循环片段。"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
from unittest.mock import patch

import test_desktop_moments as moments
import test_hall_peers as peers
from test_desktop_cinema import movie
from test_desktop_dual import WAKE, action, call, click, released, rig
from test_desktop_hall import keep
from test_desktop_marks import open_tool
from test_desktop_together import beat
from test_desktop_tools import near, press, value
from test_desktop_wave import mpv, ordinary

LOCK = "[data-act=spoiler-compose]"
SAVE = "[data-act=diary-save-png]"
LOOP = ".mark-row.clip [data-mark-act=loop]"


async def snap(page, name):
    await asyncio.sleep(.36)
    keep(page, name)


async def send(page, line):
    await page.js("""((v)=>{const e=q('#yqk-chat-input'); e.value=v;
      e.dispatchEvent(new Event('input',{bubbles:true})); e.form.requestSubmit()})""" + "(" + json.dumps(line) + ")")
    await page.until("!q('#yqk-chat-input').value", 4)


async def sealed(host, player, guest, viewer):
    await host.until(f"room.spoiler && q('{LOCK}')?.offsetWidth", 6)
    await host.until("room.members.every(m=>m.activity==='ready')", 7)
    await click(host, LOCK)
    await host.js("""{const field=q('.sp-compose input');field.value='6';
        field.dispatchEvent(new Event('input',{bubbles:true}));
        q('#yqk-chat-input').value='灯塔后面还藏着一只海鸥'}""")
    await snap(host, "胶囊-01-设置")
    await send(host, "灯塔后面还藏着一只海鸥")
    await guest.until("!!q('.sp-card:not(.opened)')?.offsetWidth", 4)
    await snap(guest, "胶囊-02-密封")
    await send(host, "/spoiler end 等片尾的彩蛋")
    await guest.until("document.querySelectorAll('.sp-card').length===2", 5)
    for p in (guest, host):
        assert not await p.js("/海鸥|彩蛋/.test(q('#yqk-messages').innerHTML)")
        rows = await p.js("hallCall('spoiler',{op:'list',room_item_id:String(room.current.id)})")
        assert len(rows["items"]) == 2 and all("text" not in x for x in rows["items"])
    target = rows["items"][0]["at"]
    await host.js("q('#yqk-messages').querySelectorAll('[data-act=spoiler-open]')[1].click()")
    await host.until("q('#yqk-messages').innerText.includes('彩蛋')", 3)
    await guest.until("q('#yqk-messages').innerText.includes('海鸥')", 10)
    assert not await guest.js("q('#yqk-messages').innerText.includes('彩蛋')")
    pos = await mpv(viewer, "time-pos")
    assert target-.25 <= pos < target+3, (target, pos)
    await snap(guest, "胶囊-03-到点拆封")
    print("通过  两端未拆封时均无正文，发件人提前拆封第二条不影响来宾，第一条公共目标、乙 mpv", target, pos)


async def private_review(player, guest, viewer):
    await ordinary(viewer)
    await viewer.js("hallRequest('bookmark.add',{entry:last.entry,pos:2,end_pos:5})")
    await viewer.js(WAKE)
    await open_tool(viewer, "#yqk-btn-marks")
    await viewer.until(f"q('{LOOP}')?.offsetWidth", 5)
    await click(viewer, LOOP)
    await viewer.until("room.private && last.pos<5", 5)
    assert await mpv(viewer, "ab-loop-a") == "no"
    assert await player.js("!room.private && !last.paused && last.pos>8")
    assert not await guest.js("q('#yqk-messages').innerText.includes('彩蛋')")
    print("通过  乙端片段从跟看到私看，仅跳起点，不给全房设置循环，甲乙秒数", await peers.positions(player, viewer))
    await viewer.js("hallCall('back',{})")
    await viewer.until("!room.private && !last.paused && last.pos>8", 6)
    await player.js("hallRequest('control.seek',{pos:last.dur-2.7,mode:'absolute',scope:'room'})")
    await guest.until("q('#yqk-messages').innerText.includes('彩蛋')", 9)
    print("通过  重新跟看后乙端本机到片尾自行拆封")


async def ticket(host, player, guest, viewer):
    await ordinary(player)
    await host.js("hallRequest('bookmark.add',{entry:last.entry,pos:4,highlight:true,note:'绝不能出现在票面'})")
    await beat(player)
    await asyncio.sleep(.4)
    await beat(viewer)
    ticket = await host.until("""hallRequest('diary.list',{}).then(p=>p.items.find(
        t=>t.poster && t.peers.includes('阿蓝') && t.marks.high>0 && t.marks.resonance>0))""", 9)
    key = ticket["id"]
    await private_review(player, guest, viewer)
    await action(host, "drawer-leave")
    await action(host, "confirm-leave")
    await host.until("!room.active && !!q('.dy-strip')?.offsetWidth", 8)
    assert not await host.js("!!q('.sp-card')")
    await player.until("!room.active", 5)
    await player.js("""{const b=document.createElement('button');b.dataset.act='diary-show';
        q('#yqk-shell').append(b);b.click();b.remove()}""")
    selector = f'.dy-night .dy-ticket[data-id="{key}"]'
    await player.until(f"q('{selector}')?.offsetWidth", 7)
    await click(player, selector)
    await player.until(f"""q('{SAVE}:enabled')?.offsetWidth && q('.dy-full canvas[data-art="{key}"]')?.dataset.drawn?.split(',')[3]==='1'""", 7)
    await player.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
    await snap(player, "电影票-详情与导出")
    target = os.environ.get("YQK_TEST_SAVE")               # 隐身的测试宿主不弹窗口，路径由环境变量给
    out = Path(target) if target else Path(host.config).parent / "暮色灯塔 同看.png"
    assert not out.exists()
    await click(player, SAVE)
    if not target:
        await rig.file_dialog(player, out)
    await player.until("document.body.innerText.includes('票图已保存')", 8)
    data = out.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack_from(">II", data, 16) == (1440, 864)
    assert data.endswith(b"IEND\xaeB\x60\x82") and 8192 < len(data) <= 2097152
    if os.environ.get("YQK_SHOTS"):
        shutil.copyfile(out, Path(os.environ["YQK_SHOTS"]) / "电影票-暮色灯塔.png")
    print("通过  真实影片剧照、同频与高能，保存对话框导出 1440 × 864 PNG，字节数", len(data))


async def together(host, player, guest, viewer):
    await sealed(host, player, guest, viewer)
    await ticket(host, player, guest, viewer)
    for p in (host, player, guest, viewer):
        assert not await p.js("problems"), await p.js("problems")


async def clips(page, pipe):
    await page.js(WAKE)
    for pos, code, key in ((8, "BracketLeft", "["), (12, "BracketRight", "]")):
        await call(page, "control.seek", pos=pos, mode="absolute")
        await page.until(f"Math.abs(last.pos-{pos}) < .15", 5)
        await press(page, code, key)
        await asyncio.sleep(.35)
    await value(pipe, "ab-loop-a", near(8, .15))
    await value(pipe, "ab-loop-b", near(12, .15))
    await open_tool(page, "#yqk-btn-rate")
    await page.until("q('[data-tune=save-clip]')?.offsetWidth", 4)
    await snap(page, "片段-01-存为片段")
    await click(page, "[data-tune=save-clip]")
    await page.until("!!q('.yqk-clip-track i')", 6)
    await page.js("q('#yqk-tools [data-action=close]')?.click();document.activeElement?.blur()")
    await press(page, "Backslash", "\\")
    await value(pipe, "ab-loop-a", "no")
    await call(page, "control.seek", pos=20, mode="absolute")
    await page.until("last.pos>19", 5)
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(1.8)  # Let the loop-off notice fade before photographing the track.
        await page.js(WAKE)
        await snap(page, "片段-微轨")
    await page.js(WAKE)
    await open_tool(page, "#yqk-btn-marks")
    await page.until(f"q('{LOOP}')?.offsetWidth", 5)
    await page.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
    await snap(page, "片段-02-书签与微轨")
    await click(page, LOOP)
    await value(pipe, "time-pos", near(8, .2))
    await value(pipe, "ab-loop-a", near(8, .15))
    await value(pipe, "ab-loop-b", near(12, .15))
    await page.js("q('#yqk-tools [data-action=close]')?.click()")
    await call(page, "control.play")
    await page.until("last.pos>9 && !last.paused", 5)
    await page.js(WAKE)
    await snap(page, "片段-03-循环中")
    seen = []
    for _ in range(105):
        seen.append(await pipe.get("time-pos"))
        if len(seen)>1 and seen[-2] > 11.5 and seen[-1] < 8.4:
            break
        await asyncio.sleep(.05)
    assert max(seen) > 11.5 and 7.9 <= seen[-1] < 8.4, seen[-5:]
    print("通过  点击片段重温后 mpv 自动回卷，末两次采样", seen[-2:])


async def single(tmp):
    page, _ = released(tmp)
    page.settings.pop("windows", None)
    page.args = [str(movie(page))]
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
        await page.until("last.ready && last.dur>21", 15)
        await call(page, "control.pause")
        await page.until("last.paused", 5)
        pipe = peers.player_pipe(page)
        try:
            await pipe.connect(timeout=3)
            await clips(page, pipe)
            assert not await page.js("problems"), await page.js("problems")
        finally:
            pipe.close()
    finally:
        rig.HOST = old
        if getattr(page, "hwnd", None):
            await page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-capsules-", ignore_cleanup_errors=True) as tmp:
        with patch.object(moments, "verify", together):
            asyncio.run(single(tmp) if "--single" in sys.argv else moments.run(tmp))
