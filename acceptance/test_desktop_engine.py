"""Test a dual ZIP under YQK_RELEASES, optionally with --player <trusted absolute path>."""
import argparse
import asyncio
import ctypes as c
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from measure_desktop import Process, k, w
from test_desktop_dual import click, pages, released, rig
from test_desktop_upgrade import call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
from online.setup_media import local_player


def children(root):
    """Only inspect descendants of this test's host, never existing player windows."""
    snap = w.HANDLE(k.CreateToolhelp32Snapshot(2, 0))
    assert snap.value != w.HANDLE(-1).value
    table = {}
    try:
        row = Process(size=c.sizeof(Process))
        more = k.Process32FirstW(snap, c.byref(row))
        while more:
            table[row.pid] = row.parent, row.exe.lower()
            more = k.Process32NextW(snap, c.byref(row))
    finally:
        k.CloseHandle(snap)
    family = {root}
    while True:
        new = {pid for pid, (parent, _) in table.items() if parent in family} - family
        if not new:
            return {pid: table[pid][1] for pid in family - {root}}
        family.update(new)


async def check_page(panel, engine, fallback):
    """偏好设置写明正在用哪个。外部播放器时小面板当遥控，mpv 才有的入口收起。"""
    await click(panel, "[data-act=drawer-settings]")
    await panel.until("!!q('.yqk-engine')", 6)
    rows = await panel.js("Array.from(document.querySelectorAll('.yqk-engine button'),b=>[b.querySelector('strong').textContent,"
                          "b.getAttribute('aria-checked')==='true',b.disabled,b.querySelector('em')?.textContent||''])")
    using = [row[0] for row in rows if row[3] == "正在用"]
    note = await panel.js("q('.yqk-engine').parentElement.innerText")
    if fallback:
        assert using == ["内置 mpv"] and "上次选的没能打开" in note, (rows, note)
    else:
        own = {"mpv": "电脑里的 mpv", "vlc": "VLC", "mpc-hc": "MPC-HC", "mpc-be": "MPC-BE"}[engine]
        assert using == [own] and rows[0][2] and "Setup.cmd" in note, (rows, note)      # 这份包里没有内置 mpv
        assert [row[0] for row in rows if row[1]] == [own], rows
    assert "\\" not in note and ":/" not in note, "the page shows a program path"
    await shot(panel, "设置-" + ("回退" if fallback else engine))
    await click(panel, "#yqk-drawer [data-act=drawer-close]")
    assert await panel.js("!!q('.yqk-co-seek')") == (engine != "mpv")
    if engine == "mpv":
        return
    name = {"vlc": "VLC", "mpc-hc": "MPC-HC", "mpc-be": "MPC-BE"}[engine]
    assert (await panel.js("q('.yqk-mini-bar .yqk-kicker').textContent")).endswith(" · " + name)
    hidden = await panel.js("['[data-act=go-player]','[data-act=go-home]','[data-act=drawer-url]'].map(s=>document.querySelectorAll(s).length).join()+q('#yqk-dock-ear').hidden")
    assert hidden == "0,0,0true", hidden
    await panel.until("!!q('.yqk-co-tools [data-tool=marks]')", 6)
    await click(panel, ".yqk-co-tools [data-tool=marks]")
    await click(panel, ".mark-form .primary")
    await panel.until("document.querySelectorAll('.mark-row').length===1", 5)
    assert await panel.js("q('#yqk-meter').hidden"), "the on-picture notice has no picture to sit on"
    assert await panel.js("(r=>r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight)(q('#yqk-tools').getBoundingClientRect())")
    await shot(panel, "遥控-" + engine)
    await click(panel, "#yqk-tools [data-action=close]")
    await panel.js("{const s=q('.yqk-co-seek');s.value=30;s.dispatchEvent(new Event('change'))}")
    await panel.until("Math.abs(last.pos-30)<4", 8)
    can = await panel.js("((c)=>[c.audio_delay===true,c.audio_tracks===true])(window.caps)")
    assert await panel.js("!!q('.yqk-co-tools [data-tool=audio]')") == any(can), can
    if any(can):
        await click(panel, ".yqk-co-tools [data-tool=audio]")
        if can[0]:                                           # VLC 能调声音早晚，数由播放器报回来
            await panel.until("q('.sound-box output')?.textContent==='0 秒'", 6)
            for _ in range(2):
                await click(panel, '[data-tune=delay][data-value="0.1"]')
            await panel.until("q('.sound-box output').textContent==='晚 0.2 秒'", 6)
            await shot(panel, "声音-" + engine)
            await click(panel, '[data-tune=delay][data-value="0"]')
            await panel.until("q('.sound-box output').textContent==='0 秒'", 6)
        if can[1]:                                           # MPC 能换音轨
            await panel.until("!/正在/.test(q('#audio-list')?.textContent||'正在')", 6)
            await shot(panel, "声音-" + engine)
        assert await panel.js("(r=>r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight)(q('#yqk-tools').getBoundingClientRect())")
        await click(panel, "#yqk-tools [data-action=close]")
        print("通过  小面板上的声音工具：", "声音早晚" if can[0] else "音轨")
    ticket = Path(os.environ.get("YQK_TEST_OPEN") or Path(panel.config).parent / "票.yqk-replay.json")
    ticket.write_text(json.dumps({"format": "yiqikan.replay", "version": 1, "events": [{"kind": "note", "at": 31, "text": "朋友在这里说"},
        {"kind": "quiz", "at": 33, "text": "猜一猜", "options": ["甲", "乙"], "answer": 0, "reveal_at": 50}]}, ensure_ascii=False), encoding="utf-8")
    await asyncio.sleep(1.5)                               # 刚跳转完位置还没确认，后端会先拒绝
    await click(panel, ".yqk-co-tools [data-tool=marks]")
    await click(panel, "#yqk-tools [data-action=replay]")
    await click(panel, "[data-replay=open]")
    if not os.environ.get("YQK_TEST_OPEN"):
        await rig.file_dialog(panel, ticket)
    await panel.until("!!q('[data-replay=save]')", 8)
    await click(panel, "#yqk-tools [data-action=close]")
    await panel.js("{const s=q('.yqk-co-seek');s.value=34;s.dispatchEvent(new Event('change'))}")
    await panel.until("!!q('.cue.is-quiz')", 8)
    assert await panel.js("(r=>r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight)(q('.cue.is-quiz').getBoundingClientRect())")
    await click(panel, '[data-cue-pick="0"]')
    await panel.until("q('.cue.is-quiz small')?.textContent.startsWith('选好了')", 5)
    confirmed = await call(panel, "replay.get", entry=await panel.js("last.entry"))
    assert [q["choice"] for q in confirmed["quizzes"]] == [0], confirmed
    await shot(panel, "陪看-" + engine)
    print("通过  小面板当遥控：能插书签、拖进度、陪看猜题，没有放映窗和链接入口")


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.5)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("engine-" + name + ".png")))


async def check_onward(panel, engine):
    """Exercise the actual companion panel, including its keyboard handler."""
    button = ".yqk-mini-actions [data-tool=next]"
    await panel.until("q('%s')?.title.includes('EP2.mkv')" % button, 8)
    assert await panel.js("last.local_title==='海上来信 EP1.mkv'")
    await click(panel, button)
    await panel.until("last.local_title==='海上来信 EP2.mkv' && last.ready && last.pos>.2 && !last.loading", 14)
    await panel.until("q('%s')?.title.includes('EP10.mkv')" % button, 8)
    await shot(panel, "下一集-" + engine)
    await panel.js("document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'n',code:'KeyN',bubbles:true,cancelable:true}))")
    await panel.until("last.local_title==='海上来信 EP10.mkv' && last.ready && last.pos>.2 && !last.loading", 14)
    await panel.until("!q('%s')" % button, 8)
    print("通过", engine, "小面板点下一集到 EP2，按 N 到 EP10，末集收起入口")


async def check_subtitles(panel, engine, *, empty=False, paused=False):
    """Use the actual companion panel. Re-read the player after each change."""
    button = ".yqk-co-tools [data-tool=subtitles]"
    await panel.until("!!q('%s')" % button, 6)
    assert await panel.js("caps.subtitles && !caps.secondary_subtitle && !caps.subtitle_encoding")
    assert await panel.js("caps.sub_delay") == (engine == "vlc")
    await click(panel, button)
    await panel.until("!!q('#subtitle-list [data-track],#subtitle-list small')", 8)
    assert not await panel.js("!!q('[data-action=subtitle-open],[data-second],[data-action=recode]')")
    info = await call(panel, "control.subtitles")
    if empty:
        assert not info["tracks"] and "没有可选" in await panel.js("q('#subtitle-list').innerText")
        await click(panel, "#yqk-tools [data-action=close]")
        print("通过", engine, "换到无字幕的下一集后没有残留旧轨")
        return
    ids = [t["id"] for t in info["tracks"]]
    assert len(ids) == len(set(ids)) == 2 and all(type(i) is int and i > 0 for i in ids), ids
    for key in (ids[1], ids[0]):
        sel = '[data-track="%d"]' % key
        await click(panel, sel)
        await panel.until("!!q('%s[aria-pressed=true]') && !q('#subtitle-list[aria-busy]')" % sel, 6)
        state = await call(panel, "control.subtitles")
        assert state["visible"] and [t["id"] for t in state["tracks"] if t["selected"]] == [key]
    for visible in (False, True):
        await click(panel, "[data-action=subtitle-toggle]")
        await panel.until("!!q('[data-action=subtitle-toggle][aria-pressed=%s]')" % str(visible).lower(), 6)
        state = await call(panel, "control.subtitles")
        assert state["visible"] is visible
        if visible:
            assert [t["id"] for t in state["tracks"] if t["selected"]] == ids[:1]
    assert await panel.js("!!q('#subtitle-list [data-shift]')") == (engine == "vlc")
    if engine == "vlc":
        for step, target in (("0.1", .1), ("-0.5", -.4), ("0", 0)):
            await click(panel, '[data-shift="%s"]' % step)
            await panel.until("Math.abs(Number(q('#subtitle-list').dataset.delay) - %s) < 0.001" % target, 6)
            assert abs((await call(panel, "control.subtitles"))["delay"] - target) < .001
            if target == -.4 and not paused:
                await shot(panel, "字幕延迟-" + engine)
    assert await panel.js("(r=>r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight)(q('#yqk-tools').getBoundingClientRect())")
    if not paused:
        await shot(panel, "内置字幕-" + engine)
    await click(panel, "#yqk-tools [data-action=close]")
    print("通过", engine, "暂停时" if paused else "播放中", "内置字幕切换、隐藏恢复、延迟能力与原生回读")


async def run(panel, choice, fallback=False, subtitle_fixture=None):
    rig.HOST = panel.host_dir
    assert panel.settings.get("windows") == "dual"
    folder = Path(panel.config).parent
    bundled = folder / "app/mpv.exe"
    assert bundled.is_file() == fallback
    panel.args = [str(folder / "media/SyncCheck.mkv")]
    config = Path(panel.data) / "player.json"
    assert config.parent == folder / "data"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps(choice, ensure_ascii=False), encoding="utf-8")
    engine = choice["engine"]
    embedded = engine == "mpv"
    if not embedded:
        for n in (1, 2, 10):
            media = subtitle_fixture if n == 1 and subtitle_fixture else folder / "media/SyncCheck.mkv"
            shutil.copyfile(media, folder / f"media/海上来信 EP{n}.mkv")
        panel.args = [str(folder / "media/海上来信 EP1.mkv")]
    handles = []
    try:
        await panel.start()
        player = await pages(panel)
        info = await call(panel, "window.players")
        assert info["active"] == engine and info["fallback"] == fallback, info
        assert info["bundled"] == info["builtin_active"] == fallback, info
        if not fallback:
            assert info["saved"] == engine
        assert all("path" not in candidate for candidate in info["candidates"])
        assert json.dumps(choice["path"]) not in json.dumps(info)
        # The desktop bridge must reject a raw path, even when paired with
        # an otherwise valid choice. No native modal is needed for this.
        for payload in ({"choice": choice["path"]}, {"choice": "browse", "path": choice["path"]}):
            try:
                await call(panel, "window.choose_player", **payload)
            except Exception as err:
                assert "BAD_REQUEST" in str(err), str(err)
            else:
                raise AssertionError("player path accepted from page")
        await panel.until("last.ready && !last.paused && last.pos > .2", 25)
        hello = await call(panel, "hello")
        state = hello.get("snapshot", hello)["player"]
        assert state["engine"] == engine and state["capabilities"]["embedded_video"] == embedded, state
        if embedded:
            assert player.mpv_window()
        else:
            assert not rig.u.IsWindowVisible(player.hwnd)
        await panel.js("window.caps=" + json.dumps(state["capabilities"]))
        if subtitle_fixture:
            await check_subtitles(panel, engine)
        await check_page(panel, engine, fallback)
        table = children(panel.proc.pid)
        executable = Path(choice["path"]).name.lower()
        assert list(table.values()).count(executable) == 1, table
        assert ("mpv.exe" in table.values()) == embedded, table
        for pid, name in table.items():
            if name in (executable, "python.exe", "pythonw.exe"):
                handle = w.HANDLE(k.OpenProcess(0x100000, False, pid))
                assert handle, (name, pid)
                handles.append((handle, name))
        await call(panel, "control.pause")
        await panel.until("last.ready && last.paused", 6)
        if subtitle_fixture:
            await check_subtitles(panel, engine, paused=True)
        await call(panel, "control.seek", pos=20, mode="absolute")
        await panel.until("last.paused && Math.abs(last.pos-20)<1.5", 8)
        await call(panel, "control.play")
        await panel.until("!last.paused && last.pos>21", 8)
        if not embedded:
            await check_onward(panel, engine)
            if subtitle_fixture:
                await check_subtitles(panel, engine, empty=True)
    finally:
        try:
            if getattr(panel, "hwnd", None):
                await panel.close()
                assert panel.proc.wait(timeout=5) == 0
                for handle, name in handles:
                    assert k.WaitForSingleObject(handle, 3000) == 0, name + " 未退出"
            elif getattr(panel, "proc", None) and panel.proc.poll() is None:
                panel.proc.terminate()
                panel.proc.wait(timeout=5)
        finally:
            for handle, _ in handles:
                k.CloseHandle(handle)
    assert json.loads(config.read_text(encoding="utf-8")) == choice
    print("通过", "设置失效时回退内置 mpv" if fallback else "无内置 mpv，使用 " + engine,
          "播放、暂停、跳转、继续和退出")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=Path, help="Only use a trusted local player executable")
    parser.add_argument("--quiet", action="store_true", help="Real VLC without a picture or sound, patched in the temporary copy only")
    parser.add_argument("--subtitle-fixture", type=Path, help="60 s silent MKV with two embedded SRT tracks for VLC / MPC")
    args = parser.parse_args()
    selected = local_player(args.player) if args.player else None
    if args.subtitle_fixture and (not selected or selected["engine"] == "mpv" or not args.subtitle_fixture.is_file()):
        parser.error("--subtitle-fixture requires an external --player and a local test file")
    with tempfile.TemporaryDirectory(prefix="yiqikan-engine-", ignore_cleanup_errors=True) as tmp:
        custom, fallback = released(tmp)
        external = Path(tmp) / "本机 播放器" / "mpv.exe"
        external.parent.mkdir()
        (Path(custom.config).parent / "app/mpv.exe").rename(external)
        choice = selected or local_player(external)
        if args.quiet:
            launcher = Path(custom.config).parent / "app/portable_config/scripts/yiqikan/yqk/remote_players.py"
            source, last = launcher.read_text(encoding="utf-8"), '"--no-video-title-show", "--quiet")'
            assert choice["engine"] == "vlc" and source.count(last) == 1
            launcher.write_text(source.replace(last, '"--no-video-title-show", "--vout=vdummy", "--aout=adummy", "--quiet")'), encoding="utf-8")
        asyncio.run(run(custom, choice, subtitle_fixture=args.subtitle_fixture))
        if choice["engine"] == "mpv":
            absent = Path(tmp) / "moved" / "mpv.exe"
            asyncio.run(run(fallback, {"engine": "mpv", "path": str(absent)}, fallback=True))


if __name__ == "__main__":
    main()
