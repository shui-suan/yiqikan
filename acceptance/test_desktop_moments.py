"""跨双窗实测同频与本机书签、票夹剧照、私看跳转和散场后回到高能时刻。

只向两个测试副本的 WebView 投递 CDP 键鼠，使用同包独立服和 mpv。
可指定 YQK_WAVE_CLIP 为本机测试 MKV，YQK_SHOTS 为留图目录。
"""
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_dual import WAKE, action, click
from test_desktop_hall import keep
from test_desktop_preview import move
from test_desktop_marks import open_tool
from test_desktop_replay import pick
from test_desktop_together import beat
from test_desktop_wave import mpv, ordinary
from yqk import diary_posters
from yqk.queue_store import QueueStore, make_item


HOT = 4
NOTE = "海面上的第一束光"
BOOK = ".yqk-footprints i[data-kind=hot]"
PULSE = ".yqk-footprints i[data-kind=beat]"
HIGH = ".dy-when button[data-act=diary-moment][data-kind=high]"
BEAT = ".dy-when button[data-act=diary-moment][data-kind=resonance]"


async def snap(page, name):
    await asyncio.sleep(.42)
    keep(page, "足迹-" + name)


async def hover(page, selector, text):
    await page.js(WAKE)
    await page.until("!q('#yqk-shell').matches('.idle,.tucking') && !q('#yqk-seek').disabled", 4)
    await asyncio.sleep(.25)
    x, y = await page.js("""(() => {
        const r=q('#yqk-seek').getBoundingClientRect();
        const at=Number(q('%s').style.getPropertyValue('--at'));
        return [r.left + 5.5 + (r.width - 11) * at, r.top + r.height / 2];
    })()""" % selector)
    await move(page, x, y)
    await page.until("!!q('.yqk-seek-tip')?.offsetWidth && q('.yqk-seek-tip').innerText.includes(%s)"
                     % json.dumps(text), 4)
    return x, y


async def footprints(host, player, viewer):
    await ordinary(player)
    await host.until("room.members.every(m=>m.activity==='ready') && room.pulse===true", 10)
    duration = await player.js("last.dur")
    assert duration >= 25, "请提供至少 25 秒的测试视频"
    # Pick a real local ticket through the native dialog. Its text never goes on the ruler.
    source = Path(os.environ.get("YQK_TEST_OPEN") or Path(host.config).parent / "一起等天亮.yqk-replay.json")
    if not source.exists():
        source.write_text(json.dumps(dict(format="yiqikan.replay", version=1, events=[
            dict(kind="note", at=22, text="仔细看那只海鸥"),
            dict(kind="highlight", at=31, text="天亮了！")])), encoding="utf8")
    await open_tool(player, "#yqk-btn-marks")
    await click(player, "#yqk-tools [data-action=replay]")
    await pick(host, player, "[data-replay=open]", source)
    await player.until("!!q('[data-replay=save]')", 8)
    await click(player, "#yqk-tools [data-action=close]")
    replay = ".yqk-footprints i[data-kind=replay]"
    await player.until(f"!!q('{replay}')", 5)
    assert not await viewer.js(f"!!q('{replay}')")
    await player.js("""window.tickets=[];window.syncBeats=[];
        chrome.webview.addEventListener('message',({data:m})=>{
          if(m.type==='diary.updated') tickets.push(m.payload.revision);
          if(m.type==='plugin.event'&&m.payload.name==='room.pulse') syncBeats.push(m.payload.data);
        })""")
    await host.js("hallRequest('bookmark.add',{entry:last.entry,pos:%s,highlight:true,note:%s})"
                  % (HOT, json.dumps(NOTE)))
    await host.js("hallRequest('bookmark.add',{entry:last.entry,pos:Math.round(last.dur*.71),note:'船要靠岸了'})")
    await player.until(f"!!q('{BOOK}') && !!q('.yqk-footprints i[data-kind=mark]')", 5)
    assert not await viewer.js(f"!!q('{BOOK}')")
    await player.js("hallRequest('control.seek',{pos:last.dur*.34,mode:'absolute',scope:'room'})")
    for p in (player, viewer):
        await p.until("last.ready && !last.paused && last.pos>=last.dur*.33", 7)
    await host.until("room.members.every(m=>m.activity==='ready')", 8)
    await beat(player)
    await player.until("syncBeats.length===1", 3)
    await asyncio.sleep(.32)
    await beat(viewer)
    await player.until("syncBeats[1]?.resonance && tickets.length>0", 5)
    for p in (player, viewer):
        await p.until(f"!!q('{PULSE}')", 4)
    pos = await player.js("syncBeats[1].pos")
    await player.until(f"last.pos>{pos}+3", 6)
    await hover(player, replay, "陪看票")
    assert "仔细看" not in await player.js("q('.yqk-seek-tip').innerText")
    await snap(player, "陪看票与书签")
    x, y = await hover(player, PULSE, "和阿蓝同频")
    await snap(player, "时间轴同频刻度")
    before = await peers.positions(player, viewer)
    for event in ("mousePressed", "mouseReleased"):
        await player.cdp.send("Input.dispatchMouseEvent", {
            "type": event, "x": x, "y": y, "button": "left", "clickCount": 1,
            "buttons": int(event == "mousePressed")}, session=player.session)
    await player.until(f"room.private && Math.abs(last.pos-{pos})<1.4", 6)
    await asyncio.sleep(.4)
    after = await peers.positions(player, viewer)
    assert after[0] < before[0]-1 and after[1] >= before[1]-.3, (before, after)
    assert await viewer.js("!room.private && !room.playback.paused && !last.paused")
    await hover(player, BOOK, NOTE)
    await snap(player, "高能书签私看")
    await move(player, 15, 15)
    print("PASS 高能书签仅本机可见，同频双端可见，点击主轨同频只回看自己，双 mpv", before, after)


async def tickets(host, player):
    # 查到真实 JPEG，先比对桥接、磁盘、票号；再确认各画布实际绘制来自解码的剧照。
    ticket = await host.until("""hallRequest('diary.list',{}).then(p=>p.items.find(
        t=>t.poster && t.peers.includes('阿蓝') && t.marks.high>0))""", 8)
    key = ticket["id"]
    poster = await player.js(f"hallRequest('diary.poster',{{id:'{key}'}})")
    assert poster["id"] == key and poster["image"].startswith("data:image/jpeg;base64,")
    data = base64.b64decode(poster["image"].partition(",")[2], validate=True)
    assert data == diary_posters.read(host.data, key)
    assert diary_posters.validate(data)
    disk = (Path(host.data) / "diary.json").read_text(encoding="utf8")
    assert json.loads(disk)["items"] and str(Path(host.config).parent) not in disk
    assert NOTE not in disk and "base64," not in disk
    print("PASS diary.updated 后票夹封面为本机干净 JPEG，字节数", len(data))
    await action(host, "drawer-leave")
    await action(host, "confirm-leave")
    await host.until("!room.active && !!q('.dy-strip')?.offsetWidth", 8)
    await player.until("!room.active", 5)
    await host.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
    await click(host, ".dy-strip")
    # 与 test_desktop_together 一样，同一动作另在放映窗验证宽版。
    await player.js("""{const b=document.createElement('button');b.dataset.act='diary-show';
        q('#yqk-shell').append(b);b.click();b.remove()}""")
    drawn = """(selector=>{const c=q(selector);return !!c?.offsetWidth && c.width>1 &&
        c.dataset.drawn?.split(',')[3]==='1'})"""
    for p in (host, player):
        for prefix in (".dy-day.has", ".dy-night .dy-ticket"):
            await p.until(f"""{drawn}('{prefix} canvas[data-art="{key}"]')""", 7)
        await snap(p, "月历" + ("小窗" if p is host else ""))
    await click(player, "[data-act=diary-view][data-id=wall]")
    await player.until(f"""{drawn}('.dy-wall canvas[data-art="{key}"]')""", 5)
    await snap(player, "票根墙")
    await action(player, "diary-close")
    await click(host, f'.dy-night .dy-ticket[data-id="{key}"]')
    await host.until(f"""!!q('{BEAT}') && !!q('{HIGH}') && {drawn}('.dy-full canvas[data-art="{key}"]')""", 6)
    await snap(host, "单张电影票")
    await click(host, HIGH)
    await host.until("!!q('[data-act=diary-revisit]')?.offsetWidth", 4)
    await snap(host, "确认重温")
    await action(host, "diary-revisit")
    await player.until(f"last.ready && !last.paused && !room.active && Math.abs(last.pos-{HOT})<1.6", 10)
    pos = await mpv(player, "time-pos")
    assert abs(pos-HOT) < 2, pos
    # 落点已经由 mpv 取证，暂停在这一帧，对照播放器时钟和同一刻度的时间读数。
    await player.js("hallRequest('control.pause',{})")
    await player.until(f"last.paused && !!q('{BOOK}')", 4)
    await hover(player, BOOK, NOTE)
    await player.until("q('#yqk-time-cur')?.offsetWidth && q('.yqk-seek-tip')?.innerText.includes('00:04')", 4)
    await snap(player, "高能回跳重温")
    print("PASS 月历、票根墙、电影票显示真实剧照，确认后由本机打开原片，目标 / mpv", HOT, pos)


async def verify(host, player, guest, viewer):
    try:
        await footprints(host, player, viewer)
        await tickets(host, player)
        for p in (host, player, guest, viewer):
            assert not await p.js("problems"), await p.js("problems")
    except (AssertionError, TimeoutError):
        print("现场", await player.js("""[last.pos,last.ready,last.paused,room.private,window.tickets,
            window.syncBeats?.length,q('.yqk-seek-tip')?.innerText,problems.length]"""))
        print("票夹", await host.js("hallRequest('diary.list',{}).then(p=>p.items.map(t=>[t.poster,t.marks]))"))
        raise


async def run(tmp):
    boot = peers.boot
    clients = []

    async def prepare(app):
        folder = Path(app.config).parent
        clip = Path(os.environ.get("YQK_WAVE_CLIP") or folder / "media/SyncCheck.mkv")
        fixture = folder / "media/暮色灯塔.mkv"
        assert fixture.resolve().is_relative_to(Path(tmp).resolve()) and not fixture.exists()
        shutil.copyfile(clip, fixture)
        if not clients:
            QueueStore(app.data).add([make_item({"input": str(fixture)})])
            app.args = [str(fixture)]
        clients.append(app)
        return await boot(app)

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", verify):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-moments-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
