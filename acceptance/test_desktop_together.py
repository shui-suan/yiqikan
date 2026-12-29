"""真窗口里和朋友在一起的感觉：朋友在干什么、按 E 同频、下一集接着放、看完收进票夹。

两个双窗客户端、两台 mpv、一台本机服务器，不联网，不碰系统鼠标、键盘和剪贴板。
第一次选替代片源时只向测试进程的文件框发送消息。历史票和续集仅写入测试副本。
规则由 test_presence.py、test_episode_match.py、test_diary.py 和 test_room_extras.py 验收，这里看四扇真窗口能不能走通。
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_browse import drag
from test_desktop_dual import action, click, released, rig
from yqk.diary import Diary
from yqk.queue_store import QueueStore, make_item

MINE = "夏日海岸 EP%02d.mkv"
LABEL = "(q('.yqk-peers')?.textContent||'')"
BANNER = "(q('#yqk-stage-banner:not([hidden])')?.textContent||'')"


async def shot(page, name, wait=.5):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(wait)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("一起-" + name + ".png")))


def returning(tmp):
    """把上次和阿蓝看的剧留在甲的本机票夹里。乙没有这些文件和历史。"""
    host, guest = released(tmp)
    movie = Path(host.config).parent / "星夜列车 S02E06.mkv"
    shutil.copyfile(os.environ["YQK_CHECK_VIDEO"], movie)
    QueueStore(host.data).add([make_item({"input": str(movie)})])
    Diary(host.data).archive(dict(id="d_" + "a" * 24, ended_at=int(time.time()) - 86400,
                                  duration_s=1560, room="昨日小屋", peers=["阿蓝"],
                                  title="星夜列车 S02E05.mkv", kind="file"))
    return host, guest


async def on_join(page, key):
    """借用双窗同看流程，在两人到齐、还未分享时核对重逢提示。"""
    if key == "drawer-join":
        await page.js("""window.reunionLeak=false;
            chrome.webview.addEventListener('message', e => {
                if (/星夜列车|昨日小屋/.test(JSON.stringify(e.data))) reunionLeak=true;
            })""")
    if key == "drawer-share-current":
        await page.until("!!q('.yqk-reunion [data-act=reunion-review]')?.offsetWidth", 8)
        assert await page.js("""(() => {
            const box = selector => q(selector).getBoundingClientRect();
            return box('#yqk-chat-input').bottom <= box('#yqk-side-body').bottom &&
                   box('#yqk-messages').height >= 40 && box('#yqk-room-members').top > box('.yqk-reunion').bottom;
        })()"""), "重逢、提示和表情行同时出现时不能挤掉聊天框"
        before = await page.js("last.entry")
        candidate = await page.js("hallRequest('diary.reunion',{room_session:room.room_session}).then(r=>r.candidate)")
        assert candidate and candidate["by"] == "阿蓝" and candidate["episode"] == 6
        assert candidate["source"] == "queue" and candidate["next_title"] == "星夜列车 S02E06.mkv"
        assert str(Path(page.config).parent) not in str(candidate)
        assert await page.js("/阿蓝.*星夜列车 S02E05/.test(q('.yqk-reunion').innerText)")
        await shot(page, "老朋友重逢")
        await click(page, "[data-act=reunion-review]")
        await page.until("!!q('.yqk-reunion [data-act=reunion-play]')?.offsetWidth && "
                         "q('.yqk-reunion').innerText.includes('星夜列车 S02E06.mkv')", 5)
        await shot(page, "仅本机续看")
        await click(page, "[data-act=reunion-dismiss]")
        await page.until("!q('.yqk-reunion')", 5)
        assert before is not None and await page.js("last.entry") == before
        assert await page.js("room.count===0 && !room.current && last.paused")
        print("通过  昨晚的老朋友进房，本机找到同剧第 6 集，不自动开播、不往房间放片")
    await action(page, key)


async def beat(page):
    for kind in ("keydown", "keyup"):
        await page.js("document.body.dispatchEvent(new KeyboardEvent('%s',{key:'e',code:'KeyE',bubbles:true,cancelable:true}))" % kind)


async def company(host, player, guest, viewer):
    """朋友倒回去看，这边写着落后几秒；回来了就只剩人数。"""
    await host.until("room.members.every(m=>m.activity==='ready') && room.pulse===true", 8)
    await player.until("last.pos>4", 10)
    await viewer.js("hallRequest('control.seek',{pos:.5,mode:'absolute',scope:'personal'})")
    await host.until("room.members.some(m=>m.name==='阿蓝' && m.activity==='rewinding' && m.lag_s>=3)", 8)
    for page in (host, player):
        await page.until("/阿蓝\\s*落后 \\d+ 秒/.test(%s) || /落后 \\d+ 秒/.test([...document.querySelectorAll('.yqk-member')].map(m=>m.textContent).join())" % LABEL, 5)
    await shot(host, "朋友落后")
    await beat(viewer)
    await viewer.until("(q('#yqk-toast')?.innerText||'').includes('回到房间')", 5)
    await viewer.js("hallCall('back',{})")
    await host.until("room.members.every(m=>m.activity==='ready')", 8)
    await player.until("/2\\s*人/.test(%s)" % LABEL, 5)
    print("通过  朋友倒回去看，面板和放映窗都写着落后几秒，回来就收起；自己看的时候发不出心跳")


async def heart(everyone, player, viewer):
    """前后脚按 E：四扇窗口各收到两下，第二下是同频，票夹里当场记下。"""
    for page in everyone:
        await page.js("""window.beats=[];chrome.webview.addEventListener('message',({data:m})=>{
            if(m.type==='plugin.event'&&m.payload.name==='room.pulse')beats.push(m.payload.data)})""")
    await beat(player)
    await viewer.until("beats.length===1 && beats[0].by==='小橘' && !beats[0].resonance", 4)
    await asyncio.sleep(.4)
    await beat(viewer)
    for page in everyone:
        await page.until("beats.length===2 && beats[1].resonance===true && beats[1].peers.length===2 && beats[1].streak===1", 4)
    # 金光从第二次动作约 460 ms 后开始。等到两边光束合流再取证。
    await shot(player, "同频", .63)
    await shot(viewer, "同频-朋友那边", 0)
    print("通过  前后脚按 E，四扇窗口都收到，第二下算同频")


async def episodes(host, player, guest, viewer):
    """朋友没有这部：第一集自己挑，第二集点一下就接着放。"""
    root = Path(host.config).parent
    clip = Path(os.environ["YQK_CHECK_VIDEO"])
    picked = os.environ.get("YQK_TEST_PICK")               # 隐身的测试宿主不弹窗口，路径由环境变量给
    mine = Path(picked).parent if picked else root / "只有我知道的文件夹"
    mine.mkdir(exist_ok=True)
    for n in (1, 2):
        shutil.copyfile(clip, root / ("OwnersShow S01E%02d.mkv" % n))
        shutil.copyfile(clip, mine / (MINE % n))
    # 房主把两集一起拖进房间片单，先放第一集
    await drag(host, {"items": [], "files": [str(root / ("OwnersShow S01E%02d.mkv" % n)) for n in (1, 2)]}, "room")
    await host.until("room.count===3", 10)
    ids = await host.js("hallCall('playlist',{}).then(l=>l.items.map(it=>it.id))")
    await host.js("hallCall('select',{id:%d})" % ids[1])
    await guest.until("!!q('#yqk-stage-banner [data-act=room-substitute]')?.offsetWidth && !!room.missing", 12)
    await host.until("room.members.some(m=>m.activity==='missing')", 6)
    await player.until("/阿蓝\\s*缺片/.test(%s)" % LABEL, 5)
    await click(guest, "[data-act=room-substitute]")
    if not picked:
        await rig.file_dialog(guest, mine / (MINE % 1))
    await viewer.until("room.substitute && !room.missing && !room.loading && last.ready", 15)
    await host.js("hallCall('select',{id:%d})" % ids[2])
    where = "#yqk-stage-banner [data-act=room-episode]"
    for page in (guest, viewer):
        await page.until("%s.includes('第 2 集')" % BANNER, 12)
    assert await viewer.js("room.missing && !room.substitute"), "没点以前不自己放"
    await shot(guest, "下一集")
    await click(guest, where)
    await viewer.until("room.substitute && !room.missing && !room.loading && last.ready", 15)
    if await player.js("room.playback.paused"):              # 换片以后房间先停着，等人点播放
        await player.js("hallRequest('control.play',{scope:'room'})")
    for page in (player, viewer):
        await page.until("!last.paused && last.pos>.5", 8)
    await guest.until("!q('%s')?.offsetWidth" % where, 5)
    for page in (host, player):
        seen = await page.js("JSON.stringify([room,last,document.body.innerText])")
        assert "夏日海岸" not in seen and "只有我知道" not in seen
    print("通过  第一集自己挑，换到第二集横幅上点一下就跟上，朋友那边看不到文件名")


async def recap(page, ticket):
    """从真实票夹进月度、年度回顾，核对与复制按钮同源的脱敏 Markdown，不占用系统剪贴板。"""
    # 只替换此测试 WebView 页面的剪贴板对象。拦截未生效就不点击复制。
    await page.js("""{window.reports=[];window.localCopy={writeText:async s=>reports.push(s)};
        Object.defineProperty(navigator,'clipboard',{value:localCopy,configurable:true})}""")
    await click(page, "[data-act=diary-recap]")
    for unit, caption, value in (("month", "月度", ticket["date"][:7]), ("year", "年度", ticket["date"][:4])):
        if unit == "year":
            await click(page, "[data-act=diary-period][data-id=year]")
        await page.until("!!q('.dy-period [data-id=%s][aria-pressed=true]') && "
                         "!!q('.dy-recap [data-act=diary-recap-copy]:enabled')?.offsetWidth && "
                         "/1 次/.test(q('.dy-recap .dy-peak')?.innerText||'')" % unit, 6)
        got = await page.js("hallRequest('diary.recap',%s)" % json.dumps({"period": unit, "value": value}))
        assert got["stats"]["resonance_count"] == 1 and got["top"]["id"] == ticket["id"]
        assert value + " 观影回顾" in got["markdown"] and "同频 1 次" in got["markdown"]
        assert not any(word in got["markdown"] for word in ("小橘", "阿蓝", "观影小屋", "SyncCheck", ".mkv", "://", ticket["id"]))
        await shot(page, caption + "回顾")
        if not await page.js("navigator.clipboard === localCopy"):
            raise AssertionError("剪贴板隔离未生效")
        await click(page, "[data-act=diary-recap-copy]")
        await page.until("reports.length===1", 4)
        assert await page.js("reports.shift()") == got["markdown"]
        await page.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
    await page.js("delete navigator.clipboard")
    await click(page, "[data-act=diary-back]")
    await page.until("!!q('.dy-night .dy-ticket')?.offsetWidth", 6)
    print("通过  真实同频记录同时计入月度、年度，回顾 Markdown 不含片名、昵称、房间名或票号")


async def tickets(host, guest, viewer):
    """票夹里有刚才那部：和谁看的、同频一次；撕掉就没了，盘上也没有。"""
    store = Path(guest.data) / "diary.json"
    text = store.read_text(encoding="utf8")
    assert "夏日海岸" not in text and "只有我知道" not in text and str(Path(guest.config).parent) not in text
    warm = [r for r in json.loads(text)["items"] if r["moments"]]
    assert len(warm) == 1 and warm[0]["peers"] == ["小橘"], warm
    for page in (viewer, guest):
        if page is viewer:
            # 双窗的正常入口在小面板。放映窗额外验证同一 action 的宽版布局。
            await page.js("""{const b=document.createElement('button');b.dataset.act='diary-show';
                q('#yqk-shell').append(b);b.click();b.remove()}""")
        else:
            await action(guest, "drawer-leave")
            await action(guest, "confirm-leave")
            await guest.until("!room.active && !!q('.dy-strip')?.offsetWidth", 8)
            await guest.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")
            await click(guest, ".dy-strip")
        await page.until("!!q('.dy-day.has') && !!q('.dy-night .dy-ticket')", 6)
        if page is guest:
            await recap(guest, warm[0])
        await shot(page, "票夹-" + ("放映窗" if page is viewer else "面板"), .8)
        await click(page, '.dy-night .dy-ticket[data-id="%s"]' % warm[0]["id"])
        await page.until("/双人场/.test(q('.dy-stub')?.textContent||'') && /同频 ×1/.test(q('.dy-stub').textContent) && document.querySelectorAll('.dy-line i').length===1", 6)
        await shot(page, "一张票-" + ("放映窗" if page is viewer else "面板"))
        if page is viewer:
            await click(page, "[data-act=diary-close]")
    await click(guest, "[data-act=diary-tear]")
    await guest.until("/确定/.test(q('.dy-ops .sure')?.textContent||'')", 3)
    await click(guest, "[data-act=diary-tear]")
    await guest.until("!q('.dy-full') && !q('#yqk-diary [data-id=\"%s\"]')" % warm[0]["id"], 6)
    assert warm[0]["id"] not in store.read_text(encoding="utf8")
    await click(guest, "[data-act=diary-close]")
    other = [row for row in json.loads((Path(host.data) / "diary.json").read_text(encoding="utf8"))["items"] if row["moments"]]
    assert len(other) == 1 and warm[0]["id"] != other[0]["id"] and other[0]["peers"] == ["阿蓝"], "各收各的"
    print("通过  票夹里写着和谁看的、同频几次，撕掉以后盘上也没有了，朋友那张还在")


async def verify(host, player, guest, viewer):
    everyone = (host, player, guest, viewer)
    assert await guest.js("reunionLeak === false"), "重逢提示只属于留过票的一方"
    for page in (guest, viewer):
        assert not await page.js("JSON.stringify([room,last,document.body.innerText]).includes('星夜列车')")
    await company(host, player, guest, viewer)
    await heart(everyone, player, viewer)
    await episodes(host, player, guest, viewer)
    await tickets(host, guest, viewer)
    for page in everyone:
        assert not await page.js("problems"), await page.js("problems")
    print("通过  没有脚本报错")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-together-", ignore_cleanup_errors=True) as tmp:
        with (patch.object(peers, "released", returning), patch.object(peers, "action", on_join),
              patch.object(peers, "verify", verify)):
            asyncio.run(peers.run(tmp))
