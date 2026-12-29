"""解压临时包，验证房间排片与回看提示；--single 验证个人整理、撤销和真实跳转。

不使用系统键鼠。YQK_SHOTS 可选留图，YQK_WAVE_CLIP 可选替换为 32 秒以上的本机测试片。
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_browse import drag
from test_desktop_dual import WAKE, action, call, click, released, rig
from test_desktop_hall import keep
from test_desktop_preview import move
from test_desktop_subtitle_room import LOW, rows
from test_desktop_wave import mpv
from yqk.queue_store import QueueStore, make_item


HINT = "!!q('#yqk-rewind-hint')?.offsetWidth && !!q('[data-act=rewind-ack]')?.offsetWidth"
ORDER = "hallCall('playlist',{}).then(l=>l.items.map(it=>it.id))"


async def snap(page, name):
    await asyncio.sleep(.38)
    keep(page, "片单-" + name)


async def clear_notice(page):
    await page.js("q('#yqk-toast [data-act=dismiss-toast]')?.click()")


async def prefs(app, key, wanted):
    file = Path(app.data) / "playback-preferences.json"
    for _ in range(50):
        if file.is_file():
            got = json.loads(file.read_text(encoding="utf-8-sig")).get(key)
            if got == wanted and type(got) is type(wanted):
                return
        await asyncio.sleep(.1)
    raise AssertionError(("本机偏好未写入", key, wanted))


async def arrow(page, key, shift=False):
    await page.js("document.activeElement?.blur()")
    data = dict(key=key, code=key, windowsVirtualKeyCode=37 if key == "ArrowLeft" else 39,
                modifiers=8 if shift else 0)
    for event in ("rawKeyDown", "keyUp"):
        await page.cdp.send("Input.dispatchKeyEvent", dict(data, type=event), session=page.session)


async def play_next(page, scope, row):
    await clear_notice(page)
    button = '[data-act=play-next][data-scope=%s][data-id="%s"]' % (scope, row)
    line = '[data-drag-scope=%s][data-row-id="%s"]' % (scope, row)
    await page.until("!!q('%s')?.offsetWidth" % line, 6)
    await page.js("q('%s').scrollIntoView({block:'nearest'})" % line)
    await asyncio.sleep(.25)
    x, y = await page.js("(r=>[r.x+r.width*.5,r.y+r.height*.5])(q('%s').getBoundingClientRect())" % line)
    await move(page, x, y)
    await page.until("q('%s')?.offsetWidth" % button, 4)
    x, y = await page.js("(r=>[r.x+r.width*.5,r.y+r.height*.5])(q('%s').getBoundingClientRect())" % button)
    await move(page, x, y)
    await snap(page, ("个人" if scope == "personal" else "房间") + "排到下一部")
    await click(page, button)
    await page.until("q('%s')?.disabled && q('%s').title.includes('下一部')" % (button, button), 6)
    await clear_notice(page)


async def tidy(page, store, mode, remove):
    before = store.load()
    ids = [r["id"] for r in before["items"]]
    assert set(remove).issubset(ids) and before["current_id"] not in remove
    name = "清理已播完" if mode == "played" else "查重整理"
    await action(page, "queue-tidy")
    await page.until("q('[data-act=tidy-%s]:enabled')?.offsetWidth" % mode, 5)
    if mode == "duplicates":
        await snap(page, "整理预览")
    await action(page, "tidy-" + mode)
    await page.until("q('[data-act=tidy-confirm]')?.offsetWidth", 4)
    assert await page.js("q('.yqk-tidy strong').textContent.includes('%d 部')" % len(remove))
    await snap(page, name)
    assert store.load()["items"] == before["items"], "确认前不能移动"
    await action(page, "tidy-confirm")
    undo = "#yqk-toast [data-act=tidy-undo]"
    await page.until("q('%s')?.offsetWidth && q('%s').textContent.includes('撤销')" % (undo, undo), 5)
    after = store.load()
    assert [r["id"] for r in after["items"]] == [i for i in ids if i not in remove], name
    assert after["current_id"] == before["current_id"]
    assert {r["id"] for r in store.page(trash=True)["items"]} == remove
    await snap(page, name + "撤销")
    await click(page, undo)
    for _ in range(50):
        restored = store.load()
        if restored["items"] == before["items"] and not store.page(trash=True)["total"]:
            break
        await asyncio.sleep(.1)
    else:
        raise AssertionError(name + "没有原样恢复条目、顺序和回收站")
    await page.until("!q('[data-act=tidy-undo]') && q('#yqk-toast').textContent.includes('恢复')", 4)
    await clear_notice(page)
    await page.until("q('[data-act=queue-tidy]')?.offsetWidth", 4)
    print("通过  " + name + "确认后进入回收站、提示条撤销恢复原序和标记")


async def choose_step(page, seconds):
    await action(page, "drawer-settings")
    selector = '[data-act=pref-step][data-value="%d"]' % seconds
    await page.until("q('%s')?.offsetWidth" % selector, 5)
    await click(page, selector)
    await prefs(page, "seek_step", seconds)
    await page.until("q('%s')?.classList.contains('on')" % selector, 5)
    if seconds != 10:
        await click(page, "#yqk-drawer [data-act=drawer-close]")
        return
    await page.js("q('%s').scrollIntoView({block:'center'})" % selector)
    await snap(page, "偏好步长")
    await action(page, "drawer-keys")
    await page.until("q('.key-sheet')?.textContent.includes('10 秒')", 4)
    assert await page.js("['Ctrl','足迹'].every(t=>q('.key-sheet').textContent.includes(t))")
    await snap(page, "快捷键卡")
    await page.js("""[...document.querySelectorAll('.key-sheet .key-group')]
        .find(node => node.textContent.includes('足迹')).scrollIntoView({block:'center'})""")
    await snap(page, "快捷键卡细看")
    await click(page, "#yqk-drawer [data-act=drawer-close]")


async def steps(page):
    await page.js(WAKE)
    for selector in ("#yqk-btn-back10", "#yqk-btn-fwd10"):
        assert await page.js("(e=>e.title.includes('10') && e.getAttribute('aria-label')?.includes('10'))(q('%s'))" % selector)
    await call(page, "control.seek", pos=20, mode="absolute")
    await page.until("last.paused && Math.abs(last.pos-20)<.4", 6)
    for key, expected in [("ArrowRight", 30), ("ArrowLeft", 20), ("ctrl-back10", 10), ("ctrl-fwd10", 20)]:
        if key.startswith("Arrow"):
            await arrow(page, key)
        else:
            await action(page, key)
        await page.until("last.paused && Math.abs(last.pos-%d)<.4" % expected, 6)
        actual = await mpv(page, "time-pos")
        assert abs(actual - expected) < .4, (key, actual, expected)
        print("通过  %s → mpv %.3f 秒" % (key, actual))
    await snap(page, "十秒播控")


async def single(tmp):
    page, _ = released(tmp)
    page.settings.pop("windows", None)
    folder = Path(page.config).parent
    store = QueueStore(page.data)
    clip = Path(os.environ.get("YQK_WAVE_CLIP") or folder / "media/SyncCheck.mkv")
    names = ["暮色灯塔", "风从海上来", "夏日列车", "雨后小镇", "夏日列车", "月光电台"]
    paths = [folder / "media" / (n + ".mkv") for n in names]
    for path in set(paths):
        shutil.copyfile(clip, path)
    ids = store.add([make_item({"input": str(p)}) for p in paths])["ids"]
    assert len(set(ids)) == len(paths)
    for i in (1, 3):
        assert store.mark_played(ids[i])
    page.args = [str(paths[0])]
    (Path(page.data) / "window.json").write_text('{"check_updates":false}', encoding="utf8")
    with (folder / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
        f.write("\nao=null\n")
    old = rig.HOST
    try:
        rig.HOST = page.host_dir
        await page.start()
        # WebView2 can still be on about:blank. Install probes in the actual document.
        await page.until("!!document.querySelector('#yqk-shell')", 10)
        await page.js("""window.q=s=>document.querySelector(s);window.last={};window.problems=[];
            window.addEventListener('error',e=>problems.push(e.message));
            window.addEventListener('unhandledrejection',e=>problems.push(String(e.reason)));
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='playback.updated')last=m.payload;
            })""")
        await page.until("last.ready && last.dur>=32", 15)
        await call(page, "control.pause")
        await page.until("last.paused", 5)
        if os.environ.get("YQK_WAVE_CLIP"):
            await call(page, "control.seek", pos=6, mode="absolute")
            await page.until("Math.abs(last.pos-6)<.4", 5)
        assert store.load()["current_id"] == ids[0]
        await play_next(page, "personal", ids[5])
        for _ in range(50):
            if [r["id"] for r in store.load()["items"]] == [ids[0], ids[5], *ids[1:5]]:
                break
            await asyncio.sleep(.1)
        else:
            raise AssertionError("个人下一部没有移到当前项正后方")
        print("通过  个人排到下一部保留当前影片和其它条目相对顺序")
        await tidy(page, store, "duplicates", {ids[4]})
        await tidy(page, store, "played", {ids[1], ids[3]})
        await choose_step(page, 10)
        await steps(page)
        assert not await page.js("problems"), await page.js("problems")
    finally:
        rig.HOST = old
        if getattr(page, "hwnd", None):
            await page.close()


async def room_next(host, guest):
    root = Path(host.config).parent
    files = []
    for name in ("天色将晚", "海上的星光"):
        path = root / (name + ".mkv")
        shutil.copyfile(root / "media/SyncCheck.mkv", path)
        files.append(str(path))
    await drag(host, {"items": [], "files": files}, "room")
    for page in (host, guest):
        await page.until("room.count===3", 10)
    ids = await host.js(ORDER)
    now = await host.js("room.current.id")
    assert ids[0] == now
    if not await host.js("!!q('[data-drag-scope=room]')?.offsetWidth"):
        await action(host, "list-room")
    await play_next(host, "room", ids[2])
    expected = [now, ids[2], ids[1]]
    for page in (host, guest):
        await page.until(ORDER + ".then(ids=>JSON.stringify(ids)===JSON.stringify(%s))" % json.dumps(expected), 6)
        assert await page.js("room.current.id") == now
    await snap(guest, "另一端同步排序")
    print("通过  房间排到下一部，两个独立客户端的片单同序，当前项未切换")


async def rejoin(guest, viewer):
    await action(guest, "drawer-leave")
    await action(guest, "confirm-leave")
    # room.state can arrive before confirm-leave finishes closing its drawer.
    await guest.until("!room.connected && !room.connecting && q('#yqk-drawer').hidden", 8)
    await action(guest, "drawer-join")
    await guest.until("q('#yqk-join-nick')?.offsetWidth && q('#yqk-join-invite')?.offsetWidth", 5)
    await guest.js("""{q('#yqk-join-nick').value='阿蓝';q('#yqk-join-invite').value=window.testInvite;
        q('#yqk-form-join').requestSubmit()}""")
    # The room snapshot can precede both the panel transition and the playable
    # state. Recheck on the same UI turn to avoid acting on a stale waiting flag.
    await guest.until("""(() => {
        if (!room.connected || !room.current || !q('#yqk-drawer').hidden) return false;
        if (!room.waiting && !room.private) return !room.loading && !!room.playback;
        const back = [...document.querySelectorAll('[data-act=room-back]:enabled')].find(b=>b.offsetWidth);
        if (!back) return false;
        back.click();
        return true;
    })()""", 10)
    await viewer.until("room.connected && !room.waiting && !room.private && !room.loading && last.ready && !last.paused", 10)
    for _ in range(13):
        assert not await viewer.js(HINT)
        await asyncio.sleep(.2)
    print("通过  已确认的朋友退房后重新入房同看，不重复提示")
    await action(guest, "drawer-settings")
    await guest.until("q('[data-act=pref-rewind-reset]')?.offsetWidth", 5)
    await action(guest, "pref-rewind-reset")
    await prefs(guest, "rewind_seen", False)
    print("通过  朋友可从偏好设置重新开启提示")


async def check_sidecar(page, role):
    # Both the local open and the late room load must attach the fixture.
    # Allow mpv to display the cue after its room seek, without selecting it for the user.
    for _ in range(50):
        if "海风" in (await mpv(page, "sub-text") or ""):
            break
        await asyncio.sleep(.1)
    sid = await mpv(page, "sid")
    tracks = [(t["id"], t.get("external"), t.get("selected"))
              for t in await mpv(page, "track-list") if t.get("type") == "sub"]
    assert (sid, True, True) in tracks and "海风" in (await mpv(page, "sub-text") or ""), (
        "样片外挂字幕未就绪", role, sid, tracks, await mpv(page, "time-pos"))
    print("通过  %s 外挂字幕轨 %s 已选中且显示样片台词" % (role, sid))


async def together(host, player, guest, viewer):
    for page in (viewer, player):
        await page.until(HINT, 6)
    await viewer.until("last.pos>3.5", 6)
    await asyncio.gather(check_sidecar(player, "房主"), check_sidecar(viewer, "来宾"))
    await clear_notice(viewer)
    await viewer.js(WAKE)
    await asyncio.sleep(.4)
    hint, size = await viewer.js("[q('#yqk-rewind-hint').getBoundingClientRect().bottom * devicePixelRatio,innerHeight*devicePixelRatio]")
    assert 0 < hint < size * .72, "提示不可挤到字幕区"
    await snap(viewer, "回看提示与字幕")
    assert "海风" in (await mpv(viewer, "sub-text") or ""), "样片字幕没有加载"
    if not os.environ.get("YQK_WAVE_CLIP"):
        top, _, count = rows(viewer.shot(), LOW)
        assert count > 60 and top > hint, ("真实字幕被覆盖", hint, top, count)
    await action(viewer, "rewind-ack")
    await viewer.until("!(" + HINT + ")", 4)
    await prefs(guest, "rewind_seen", True)
    await choose_step(host, 3)
    await player.until("q('#yqk-btn-back10').title.includes('3 秒')", 5)
    await player.js("hallRequest('control.seek',{pos:last.dur*.4,mode:'absolute',scope:'room'})")
    for page in (player, viewer):
        await page.until("last.ready && !last.paused && last.pos > last.dur*.39", 8)
    await arrow(player, "ArrowLeft", shift=True)
    await player.until("room.private && !(" + HINT + ")", 6)
    await prefs(host, "rewind_seen", True)
    me, friend = await peers.positions(player, viewer)
    assert abs(friend - me - 3) < 1.2, (me, friend)
    assert await viewer.js("!room.private && !last.paused")
    print("通过  房间提示位于字幕上方，确认、Shift 回看均记住，朋友不跟跳，实测相差 %.3f 秒" % (friend - me))
    await action(player, "room-back")
    await player.until("!room.private && !room.loading", 8)
    await room_next(host, guest)
    await rejoin(guest, viewer)
    for page in (host, player, guest, viewer):
        assert not await page.js("problems"), await page.js("problems")


async def dual(tmp):
    boot = peers.boot

    async def prepare(app):
        folder = Path(app.config).parent
        clip = Path(os.environ.get("YQK_WAVE_CLIP") or folder / "media/SyncCheck.mkv")
        fixture = folder / "media/暮色灯塔.mkv"
        assert fixture.resolve().is_relative_to(Path(tmp).resolve()) and not fixture.exists()
        shutil.copyfile(clip, fixture)
        fixture.with_suffix(".srt").write_text(
            '1\n00:00:00,000 --> 00:01:30,000\n<font color="#%02x%02x%02x">听见海风了吗？</font>\n' % LOW, encoding="utf8")
        if app.args:
            app.args = [str(fixture)]
        player = await boot(app)
        # 只暂存在来宾这次的测试 WebView 内，用于复验退房再进，不写日志和文件。
        await app.js("""document.addEventListener('submit',e=>{
            if(e.target.id==='yqk-form-join')window.testInvite=q('#yqk-join-invite').value;
        },true)""")
        return player

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", together):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-ergonomics-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(single(tmp) if "--single" in sys.argv else dual(tmp))
