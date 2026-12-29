"""Temporary Windows desktop. Two mpv processes for the room, --single for the local queue and diary."""
import asyncio
from datetime import datetime, timedelta
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import test_desktop_moments as moments
import test_hall_peers as peers
from test_desktop_browse import drag
from test_desktop_dual import action, call, click, released, rig
from test_desktop_ergonomics import ORDER, clear_notice
from test_desktop_hall import keep
from yqk.diary import Diary
from yqk.queue_store import QueueStore, make_item


async def draw(page, scope, ids):
    by_id = {str(k): k for k in ids}
    await clear_notice(page)
    await click(page, f"[data-act=queue-roll][data-scope={scope}]")
    await page.until("!!q('.yqk-roll')?.offsetWidth", 6)
    pick = by_id[await page.js("q('.yqk-roll').dataset.id")]
    assert pick in ids[1:], (pick, ids)
    await action(page, "roll-again")
    await page.until("q('.yqk-roll')?.dataset.id!==%s && !!q('.yqk-roll')" % json.dumps(str(pick)), 4)
    pick = by_id[await page.js("q('.yqk-roll').dataset.id")]
    if pick == ids[1]:
        assert await page.js("q('[data-act=roll-next]').disabled")
        await action(page, "roll-again")
        await page.until("!!q('[data-act=roll-next]:enabled')", 5)
        pick = by_id[await page.js("q('.yqk-roll').dataset.id")]
    assert pick in ids[2:], (pick, ids)
    if scope == "room":
        label = await page.js("q('.yqk-roll-title').textContent")
        assert label == f"片单第 {ids.index(pick)+1} 部", label
    await asyncio.sleep(.5)
    keep(page, "随手抽-" + ("个人" if scope == "personal" else "房间"))
    return [ids[0], pick] + [x for x in ids[1:] if x != pick]


async def together(host, player, guest, viewer):
    panels = host, guest
    stages = player, viewer
    # A fully covered WebView can suspend its canvas. Expose both stages on the
    # isolated desktop so both real hall canvases remain visible in the captures.
    for p, left in zip(stages, (10, max(240, rig.u.GetSystemMetrics(0) // 2))):
        rig.u.SetWindowPos(p.hwnd, None, left, 80, 0, 0, 0x15)
    await asyncio.sleep(.4)
    await player.js("hallRequest('control.pause',{scope:'room'})")
    for p in (*panels, *stages):
        await p.until("room.countdown_available && room.playback?.paused && last.ready && last.paused", 8)
    start = "[data-rest-place=panel] [data-count=start]"
    for p in panels:
        await clear_notice(p)
        await p.until("!!q('%s')?.offsetWidth" % start, 5)
    await click(host, start)
    for p in stages:
        await p.until("!!room.countdown && !!q('#yqk-countdown')?.offsetWidth", 4)
    await click(viewer, "#yqk-countdown button")
    for p in (*panels, *stages):
        await p.until("!room.countdown && q('#yqk-countdown').hidden", 4)
    await asyncio.sleep(3.2)
    assert all([await p.js("last.paused && room.playback.paused") for p in stages])
    print("PASS guest cancelled; no late play")
    t0 = time.monotonic()
    await click(host, start)
    for beat in [3, 2, 1]:
        for p in stages:
            await p.until("q('#yqk-countdown b').textContent==='%d' && !!q('#yqk-countdown').offsetWidth" % beat, 3)
            assert await p.js("last.paused && getComputedStyle(q('#yqk-countdown')).transform==='none'")
        if beat in (3, 2):
            await asyncio.sleep(.28)
            keep(player, "开演-房主-%d" % beat)
            keep(viewer, "开演-朋友-%d" % beat)
    for p in stages:
        await p.until("!room.countdown && !room.playback.paused && !last.paused && q('#yqk-countdown').hidden", 6)
    elapsed = time.monotonic() - t0
    assert 2.85 < elapsed < 7, elapsed
    await asyncio.sleep(.8)
    pos = await peers.positions(*stages)
    assert min(pos) > 0 and abs(pos[0] - pos[1]) < .6, pos
    print("PASS simultaneous play", round(elapsed, 3), pos)
    await player.js("hallRequest('control.pause',{scope:'room'})")
    root = Path(host.config).parent
    files = []
    for title in ("天色将晚", "海上的星光", "月光电台"):
        dest = root / (title + ".mkv")
        shutil.copyfile(root / "media/SyncCheck.mkv", dest)
        files.append(str(dest))
    await drag(host, {"items": [], "files": files}, "room")
    for p in panels:
        await p.until("room.count===4", 8)
    ids = await host.js(ORDER)
    if not await host.js("!!q('[data-drag-scope=room]')?.offsetWidth"):
        await action(host, "list-room")
    expected = await draw(host, "room", ids)
    assert await host.js(ORDER) == ids
    await action(host, "roll-next")
    for p in panels:
        await p.until(ORDER + ".then(ids=>JSON.stringify(ids)===JSON.stringify(%s))" % json.dumps(expected), 6)
        assert await p.js("room.current.id") == ids[0]
    print("PASS roll, reroll, promote in both room clients, no switch")
    for p in (*panels, *stages):
        assert not await p.js("problems"), await p.js("problems")


async def single(tmp):
    page, _ = released(tmp)
    page.settings.pop("windows", None)
    folder = Path(page.config).parent
    store = QueueStore(page.data)
    clip = folder / "media/银幕测试.mkv"
    subprocess.run([str(folder / page.settings["mpv"]), "--no-config", "--load-scripts=no",
                    "--no-audio", "--ovc=libx264", "--ovcopts=preset=ultrafast", "--of=matroska",
                    "--o=" + str(clip), "av://lavfi:testsrc2=size=256x144:rate=8:duration=360"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=35)
    films = [clip]
    for title in ("列车开往春天", "夏日冰室", "风从海上来"):
        films.append(folder / ("media/" + title + ".mkv"))
        shutil.copyfile(folder / "media/SyncCheck.mkv", films[-1])
    ids = store.add([make_item({"input": str(p)}) for p in films])["ids"]
    page.args = [str(clip)]
    diary = Diary(page.data)
    stamp = datetime.now().replace(hour=1, minute=20, second=0, microsecond=0)
    date = (stamp - timedelta(hours=5)).date().isoformat()
    diary.archive(dict(id="d_" + "1"*24, title="午夜末班车", kind="url", ended_at=int(stamp.timestamp()),
                       duration_s=3620, film_s=4000, peers=["小橘"]))
    (Path(page.data) / "window.json").write_text('{"check_updates":false}', encoding="utf8")
    with (folder / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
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
        await page.until("last.ready && last.dur>350", 12)
        await call(page, "control.play")
        expected = await draw(page, "personal", ids)
        assert [r["id"] for r in store.load()["items"]] == ids
        await action(page, "roll-next")
        for _ in range(50):
            if [r["id"] for r in store.load()["items"]] == expected:
                break
            await asyncio.sleep(.1)
        else:
            raise AssertionError("personal order")
        assert store.load()["current_id"] == ids[0]
        print("PASS personal roll without autoplay")
        await page.until("last.pos>=40", 55)
        await call(page, "control.pause")
        await page.until("last.paused", 5)
        pos = await page.js("last.pos")
        assert 40 <= pos < 55, pos
        await call(page, "queue.select", id=expected[1])
        await page.until("last.ready && last.dur<120 && last.dur>0", 10)
        await call(page, "control.pause")
        await page.js("q('[data-act=go-home]').click()")
        await page.until("!!q('.dy-strip')?.offsetWidth", 8)
        tickets = (await call(page, "diary.list"))["items"]
        assert len(tickets) == 1 and tickets[0]["date"] == date, tickets
        print("PASS no ticket after", pos, "seconds out of 360")
        await click(page, ".dy-strip")
        await page.until("q('.dy-night')?.innerText.includes('次日 01:20')", 6)
        assert await page.js("!!q('.dy-day.has[data-id=\"%s\"]')?.offsetWidth" % date)
        # At minimum height the selected ticket is below the fold. Enlarge the real
        # panel so the calendar date and the next-day closing time share one frame.
        rig.user_resize(page.hwnd, 470, 930)
        await asyncio.sleep(.6)
        keep(page, "月历-凌晨散场示例")
        print("PASS late ticket fixture", stamp.isoformat(), "->", date)
        assert not await page.js("problems"), await page.js("problems")
    finally:
        rig.HOST = old
        if getattr(page, "hwnd", None):
            await page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-premiere-", ignore_cleanup_errors=True) as tmp:
        with patch.object(moments, "verify", together):
            asyncio.run(single(tmp) if "--single" in sys.argv else moments.run(tmp))
