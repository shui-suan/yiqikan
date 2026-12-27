"""两个独立桌面窗口，在本机地址建房。使用独立片单，不接触剪贴板和日用配置。"""
import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from test_desktop import ROOT, click, fit, rig

# --server 使用同次构建的服务端。--guest04、--test05 需要另备旧版桌面包。
RELEASES = Path(os.environ.get("YQK_RELEASES") or ROOT / "dist")


def archive_version(folder):
    return next((v for v in ("Test18", "Test17", "Test16", "Test15", "Test14")
                 if (folder / f"Yiqikan-Win64-UI-{v}.zip").is_file()), "Test18")


LATEST = archive_version(RELEASES)


def released(tmp, archive_dir=None):
    archive_dir = archive_dir or RELEASES
    latest = archive_version(archive_dir)
    apps = []
    for name in ["甲", "乙"]:
        version = "Test04" if "--guest04" in sys.argv and name == "乙" else ("Test05" if "--test05" in sys.argv else latest)
        archive = archive_dir / ("Yiqikan-Win64-UI-" + version + ".zip")
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive.with_suffix(".zip.sha256").read_text().split()[0]
        print("窗口", name, version)
        with zipfile.ZipFile(archive) as z:
            host = Path(tmp) / ("独立 " + name)
            folder = host / "bin"
            for info in z.infolist():
                rel = Path(info.filename).relative_to(archive.stem)
                assert ".." not in rel.parts and not rel.drive
                path = folder / rel
                assert path.resolve().is_relative_to(folder.resolve())
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as source, path.open("xb") as dest:
                    shutil.copyfileobj(source, dest)
            app = rig.App(tmp, name, args=[str(folder / "media/SyncCheck.mkv")] if name == "甲" else [])
            app.host_dir = str(host)
            app.config = str(folder / "desktop.json")
            app.settings = json.loads(Path(app.config).read_text(encoding="utf-8"))
            app.data = str(folder / app.settings["data"])
            apps.append(app)
    return apps


async def action(app, key):
    if key in ("drawer-create", "drawer-join") and await app.js(
            "!!document.querySelector('#yqk-header [data-act=drawer-room]')"):
        await click(app, "#yqk-header [data-act=drawer-room]")
        if key == "drawer-join":
            return
    await click(app, "[data-act=" + key + "]")


async def playhead(app, pos):
    await app.js("(()=>{const e=document.querySelector('#yqk-seek');e.value=%d;"
                 "e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))})()" % pos)
    await app.until("Math.abs(last.pos-%d)<0.5" % pos, 8)


@contextlib.asynccontextmanager
async def connection(mode, tmp):
    if mode == "server":
        archive = RELEASES / ("Yiqikan-Server-" + LATEST + ".zip")
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive.with_suffix(".zip.sha256").read_text().split()[0]
        with zipfile.ZipFile(archive) as z:
            z.extract("yiqikan-room.pyz", tmp)
        port = rig.free_port()
        proc = await asyncio.create_subprocess_exec(sys.executable, "-X", "utf8", "yiqikan-room.pyz",
            "--port", str(port), cwd=tmp, stdout=asyncio.subprocess.PIPE)
        try:
            line = await asyncio.wait_for(proc.stdout.readline(), 10)
            assert str(port) in line.decode()
            key = (Path(tmp) / "yiqikan-room.key").read_text().strip()
            assert key not in line.decode()
            yield {"external": "localhost:%d" % port, "code": key}
        finally:
            if proc.returncode is None:
                proc.terminate()
            await proc.wait()
    elif mode == "map":
        # 仅在本机回环上模拟穿透工具，内外端口不同。
        local = rig.free_port()
        wire = bytearray()
        async def pipe(reader, writer):
            try:
                while True:
                    chunk = await reader.read(16384)
                    if not chunk:
                        break
                    wire.extend(chunk)
                    writer.write(chunk)
                    await writer.drain()
            except ConnectionError:
                pass
            finally:
                writer.close()

        async def forward(reader, writer):
            r, w = await asyncio.open_connection("127.0.0.1", local)
            await asyncio.gather(pipe(reader, w), pipe(r, writer))

        delayed = "--deferred" in sys.argv
        async with await asyncio.start_server(forward, "127.0.0.1", 0, start_serving=not delayed) as relay:
            outer = relay.sockets[0].getsockname()[1]
            assert outer != local
            yield {"external": "localhost:%d" % outer, "local_port": local, "_relay": relay if delayed else None}
            assert len(wire) > 500 and b'"playlist"' not in wire and "可以开始了".encode() not in wire
            print("通过  转发使用两个不同的 TCP 端口，转发流中未出现明文聊天或片单")
    else:
        yield {}


async def trash_and_undo(a, b):
    """An observer can drag a recommendation to trash and undo without joining playback."""
    ids = await a.js("entriesSeen.map(it=>it.id)")
    await b.until("q('#yqk-landing')?.querySelectorAll('[data-drag-scope=room]').length===3", 6)
    await b.js("""(()=>{
        const row=q('#yqk-landing').querySelectorAll('[data-drag-scope=room]')[2];
        window.dragData=new DataTransfer();
        row.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dragData}));
    })()""")
    await b.until("q('#yqk-trash-drop.is-open')?.offsetWidth", 4)
    await b.js("""(()=>{
        const zone=q('#yqk-trash-drop'), r=zone.getBoundingClientRect();
        const init={bubbles:true, cancelable:true, dataTransfer:dragData,
            clientX:r.left+r.width/2, clientY:r.top+r.height/2};
        for (const type of ['dragover','drop']) zone.dispatchEvent(new DragEvent(type,init));
    })()""")
    await b.until("q('[data-act=undo-trash]')?.offsetWidth && entriesSeen.length===2", 4)
    await a.until("entriesSeen.length===2", 4)
    assert await a.js("entriesSeen.map(it=>it.id)") == ids[:2]
    await action(b, "undo-trash")
    for app in (a, b):
        await app.until("entriesSeen.length===3", 6)
        assert await app.js("entriesSeen.map(it=>it.id)") == ids
    assert await b.js("room.waiting && innerWidth===360 && !last.dur && draft.value==='这条还没发'")
    print("通过  等候中拖进房间回收站，另一端同步移除，撤销即恢复原顺序，不拉起播放器")


async def permission_tracks(a, b):
    """A owns the room. The lower track belongs to B while B is replaying."""
    await action(a, "room-control-mode")
    await b.until("room.control_mode==='host' && !room.can_control", 6)
    await playhead(b, 9)
    await b.until("room.private && q('#yqk-seek-public')?.offsetWidth && q('#yqk-seek-public').disabled", 6)
    assert await a.js("last.paused && Math.abs(last.pos-14)<0.35")
    await action(a, "room-control-mode")
    await b.until("room.can_control && room.private && !q('#yqk-seek-public').disabled", 6)
    await b.js("""(()=>{const bar=q('#yqk-seek-public');bar.value=17;
        bar.dispatchEvent(new Event('input'));bar.dispatchEvent(new Event('change'))})()""")
    await a.until("last.paused && Math.abs(last.pos-17)<0.35", 6)
    await b.until("room.private && Math.abs(room.playback.pos-17)<0.35", 6)
    assert await b.js("last.paused && Math.abs(last.pos-9)<0.35")
    await action(b, "room-back")
    await b.until("!room.private && Math.abs(last.pos-17)<0.35", 6)
    print("通过  房主锁定只允许个人回看，解锁后拖房间副轨不动个人进度，回房对齐")


async def hold(a, b):
    """A holds → while the room plays: A alone goes 2x and leaves the room clock, B stays at 1x."""
    await action(a, "ctrl-toggle")
    for app in (a, b):
        await app.until("!last.paused && !room.private", 8)
    arrow = "document.dispatchEvent(new KeyboardEvent('%s',{key:'ArrowRight',bubbles:true}))"
    await a.js("document.activeElement?.blur();" + arrow % "keydown")
    await a.until("room.private && room.boost && last.rate===2 && !document.querySelector('#yqk-boost').hidden", 4)
    await b.until("room.members.some(m=>m.status==='away')", 6)
    await asyncio.sleep(2.5)
    assert await b.js("!room.private && !last.paused && last.rate===1")
    assert await a.js("!document.querySelector('#yqk-seek-room').hidden && "
                      "/房间 \\d/.test(document.querySelector('#yqk-time-room').textContent)")
    await a.js(arrow % "keyup")
    await a.until("!room.boost && last.rate===1 && room.private && room.replay && "
                  "document.querySelector('#yqk-boost').hidden && room.catchup?.direction==='ahead' && "
                  "!!document.querySelector('[data-act=room-back]')?.offsetWidth", 4)
    await asyncio.sleep(1.1)                    # playback.updated is sent once a second
    ahead = await a.js("last.pos") - await b.js("last.pos")
    assert ahead > 1.2, ahead
    print("通过  房间播放中长按 →：自己 2× 并离开房间进度，朋友仍 1×；松开恢复 1×，领先 %.1f 秒" % ahead)
    await action(a, "room-back")
    await a.until("!room.private && Math.abs(last.pos-room.playback.pos)<0.5", 7)
    if not await a.js("room.ready"):
        await action(a, "room-ready")
        await a.until("room.ready", 4)
    await action(a, "ctrl-toggle")
    for app in (a, b):
        await app.until("last.paused", 8)
    await playhead(a, 24)
    await b.until("last.paused && Math.abs(last.pos-24)<0.5", 8)
    print("通过  回到房间进度后两边重新对齐")


async def catchup(a, b):
    """A reviews the shared video locally, B never receives A's replay seeks."""
    await a.until("room.catchup?.gap>14 && !room.catchup.active", 5)
    await click(a, "#yqk-btn-rate")
    await click(a, '[data-rate="1.5"]')
    await a.until("last.rate===1.5", 4)
    await click(a, "#yqk-btn-rate")
    await click(a, "[data-action=catchup]")
    await a.until("room.private && room.catchup.active && !last.paused && last.pos>9.5 && last.rate>1", 6)
    assert await b.js("last.paused && Math.abs(last.pos-24)<0.5")
    await action(a, "ctrl-toggle")
    await a.until("last.paused && room.catchup.suspended", 4)
    await action(a, "cancel-catchup")
    await a.until("room.private && !room.catchup.active && last.rate===1.5", 4)
    print("通过  倍速菜单、暂停、取消恢复 1.5×，朋友仍暂停在 24 秒")
    await action(a, "room-catchup")
    await a.until("room.private && room.catchup.active && !last.paused", 5)
    if "--hold" in sys.argv:
        # Interrupt automatic catch-up with a slow press, then let the same
        # session recalculate against the still paused room clock.
        arrow = "document.dispatchEvent(new KeyboardEvent('%s',{key:'ArrowLeft',bubbles:true}))"
        await a.js("document.activeElement?.blur();" + arrow % "keydown")
        try:
            await a.until("room.boost && room.catchup?.suspended && last.rate===0.5", 4)
            assert await b.js("last.paused && Math.abs(last.pos-24)<0.5")
        finally:
            await a.js(arrow % "keyup")
        await a.until("room.private && !room.boost && room.catchup?.active && "
                      "!room.catchup.suspended && last.rate>1", 4)
        print("通过  追赶中长按 ← 临时慢放，松手后按当前差值恢复追赶")
    await a.until("!room.private && last.paused && last.rate===1 && Math.abs(last.pos-24)<0.36", 20)
    assert await b.js("last.paused && Math.abs(last.pos-24)<0.5")
    print("通过  追到朋友暂停处，自动回房", await a.js("last.pos"), await b.js("last.pos"))
    await action(a, "mode-solo")
    await playhead(a, 22)
    await b.until("room.members.some(m=>m.status==='away')", 6)
    assert await b.js("last.paused && Math.abs(last.pos-24)<0.5 && Math.abs(room.playback.pos-24)<0.5")
    if not await b.js("room.ready"):
        await action(b, "room-ready")
        await b.until("room.ready", 4)
    await action(b, "ctrl-toggle")
    await b.until("!last.paused && last.pos>24", 6)
    await a.until("room.catchup?.gap>2 && !room.catchup.paused", 5)
    await action(a, "room-catchup")
    await a.until("room.private && last.rate>1 && last.rate<=2 && !last.paused", 5)
    print("通过  播放中已启动追赶", await a.js("room.catchup"))
    await a.until("!room.private && !room.catchup && last.rate===1 && !last.paused", 27)
    assert await b.js("!last.paused && last.pos>25")
    if "--hold" in sys.argv:
        await a.js("q('#video-slot').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
        await click(a, "#yqk-btn-lock")
        await a.until("document.querySelector('#yqk-btn-lock').getAttribute('aria-pressed')==='true'")
    await action(b, "ctrl-toggle")
    await a.until("last.paused && !room.private", 6)
    if "--hold" in sys.argv:
        await a.js("q('#video-slot').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
        await click(a, "#yqk-btn-lock")
        print("通过  本机锁住播放操作后仍响应对方暂停")
    # playback.updated caches position at 1 Hz. Sample both after the pause.
    for app in (a, b):
        await app.until("last.paused && room.playback.paused && Math.abs(last.pos-room.playback.pos)<0.31", 6)
    assert abs(await a.js("last.pos") - await b.js("last.pos")) <= 0.31
    print("通过  播放中自动恢复 1× 同看，朋友暂停后两边对齐", await a.js("last.pos"), await b.js("last.pos"))
    await action(a, "mode-solo")
    await playhead(a, 9)


async def paired(a, b, mode, settings):
    relay = settings.pop("_relay", None)
    for app in (a, b):
        if hasattr(app, "host_dir"):
            rig.HOST = app.host_dir
        await app.start()
        await app.until("!!document.querySelector('#yqk-landing')")
        await app.js("""window.last={};window.faults=[];window.room={};window.changes=0;
          window.q=s=>document.querySelector(s);window.entriesSeen=[];
          // During a compact/full transition the renderer can be between frames.
          // Only the matching optional thumbnail may fall back to direct layout.
          const snapshots = new Set(), post = chrome.webview.postMessage.bind(chrome.webview);
          window.snapshotFallbacks = 0;
          chrome.webview.postMessage = msg => {
            if(msg?.type==='window.snapshot' && msg.payload?.max_width===960)
              snapshots.add(msg.id);
            return post(msg);
          };
          chrome.webview.addEventListener("message", ({data:m})=>{
            const preview = !m.event && snapshots.delete(m.id);
            if(preview && m.error?.code==='NO_VIDEO') snapshotFallbacks++;
            else if(!m.event && m.error) faults.push(m.error.code);
            if(m.type==='playback.updated') last=m.payload;
            if(m.type==='plugin.event' && m.payload.name==='playlist_updated')entriesSeen=m.payload.data.items;
            if(m.type==='plugin.event' && m.payload.name==='room_updated'){
              room=m.payload.data;changes++;
            }
          })""")
    await a.until("document.querySelector('#yqk-seek')?.max>30")
    await action(a, "ctrl-toggle")
    await action(a, "drawer-create")
    await click(a, '#yqk-drawer [name=network][value=' + mode + '] + span')
    if mode == "vpn":
        await a.until("document.querySelector('#yqk-drawer [name=address]').options.length > 1", 4)
        await a.js("document.querySelector('#yqk-drawer [name=address]').selectedIndex=1")
    await a.js("""const form=document.querySelector('#yqk-drawer form');
        for (const [k,v] of Object.entries(%s)) form.elements[k].value=v;
        form.querySelector('#yqk-create-room').value='测试 放映室';
        form.querySelector('#yqk-create-nick').value='观众甲';
        form.requestSubmit()""" % json.dumps({**settings, "external": ""} if relay else settings))
    if relay:
        await a.until("!!document.querySelector('#yqk-form-mapping') && room.connected", 12)
        assert not await a.js("!!document.querySelector('[data-act=copy-invite]') || 'mapping' in room")
        assert await a.js("document.querySelector('.net-listening code').textContent") == "127.0.0.1:%d" % settings["local_port"]
        proc = await a.js("document.querySelector('.net-listening small').textContent")
        assert "PID " in proc and ".exe" in proc
        print("通过  外部地址留空，当前监听进程", proc.split(" ·")[0])
        await action(a, "drawer-close")
        for _ in range(2):
            _, probe = await asyncio.open_connection("127.0.0.1", settings["local_port"])
            probe.close()
            await probe.wait_closed()
        # Only after successful local probes can the forwarder start accepting connections.
        await relay.start_serving()
        await action(a, "drawer-invite")
        assert await a.js("document.querySelector('.net-listening small').textContent") == proc
        async def publish(value):
            await a.js("""{const f=document.querySelector('#yqk-form-mapping');
              f.elements.external.value=%s; f.requestSubmit()}""" % json.dumps(value))
            await a.until("!!document.querySelector('#yqk-drawer .yqk-invite-box span')", 5)
            return await a.js("document.querySelector('#yqk-drawer .yqk-invite-box span').textContent")
        initial = await publish("tcp://old.example.org:9001")
        assert initial.split()[1] == "old.example.org:9001"
        await action(a, "edit-external")
        updated = await publish(settings["external"])
        assert updated.split()[2:] == initial.split()[2:]
        assert await a.js("document.querySelector('.net-listening small').textContent") == proc
        print("通过  先检测监听再启动转发，关闭并重开邀请栏、生成和更新地址后保持同一进程和房间")
    await a.until("!!document.querySelector('#yqk-drawer .yqk-invite-box span')", 19)
    invite = await a.js("document.querySelector('#yqk-drawer .yqk-invite-box span').textContent")
    assert invite.startswith("YQK4-" + mode + " ")
    if "external" in settings:
        assert invite.split()[1] == settings["external"]
    assert not await a.js("'invite' in room || 'invitation' in room")
    await action(a, "drawer-close")
    await action(b, "drawer-join")
    if "--wrong-key" in sys.argv:
        pieces = invite.split()
        pieces[2] = ("A" if pieces[2][0] != "A" else "B") + pieces[2][1:]
        await b.js("""{const form=document.querySelector('#yqk-form-join');
            form.querySelector('#yqk-join-nick').value='观众乙';
            form.querySelector('#yqk-join-invite').value=%s;
            form.requestSubmit()}""" % json.dumps(" ".join(pieces)))
        await b.until("faults.includes('AUTH_FAILED') && !room.connected && !room.connecting", 7)
        assert await b.js("""document.querySelector('#yqk-join-nick').value==='观众乙' &&
            document.querySelector('#yqk-join-invite').value.startsWith("YQK4-") &&
            !document.querySelector('#yqk-form-join [type=submit]').disabled""")
        assert await b.js("faults.splice(0).join() === 'AUTH_FAILED'")
        print("通过  拒绝错误连接码，保留加入表单，允许原地重试")
    await b.js("""const form=document.querySelector('#yqk-form-join');
        form.querySelector('#yqk-join-nick').value='观众乙';
        form.querySelector('#yqk-join-invite').value=%s;
        form.requestSubmit()""" % json.dumps(invite))
    for app in (a, b):
        await app.until("room.connected && room.members.length===2 && room.room==='测试 放映室'", 19)
        assert await app.js("room.count===0")
    print("通过  创建、邀请、加入有空格的中文房间，个人影片未自动共享")
    await b.js("""document.querySelector('#yqk-chat-input').value='可以开始了';
        document.querySelector('#yqk-chat-form').requestSubmit()""")
    await a.until("document.querySelector('#yqk-messages')?.innerText.includes('可以开始了')", 5)
    await b.js("""window.draft=document.querySelector('#yqk-chat-input');
        draft.value='这条还没发'; draft.focus()""")
    await action(a, "drawer-share-current")
    if "--direct" in sys.argv:
        await action(a, "share-now")
    else:
        await action(a, "share-queue")
        for app in (a, b):
            await app.until("room.count===1 && !room.current", 5)
        await action(a, "go-home")
        await a.until("!!document.querySelector('#yqk-landing [data-act=pick-room]')?.offsetWidth")
        await action(a, "pick-room")
    if "--guest04" not in sys.argv and "--test05" not in sys.argv:
        await b.until("room.waiting && !!document.querySelector('[data-act=room-back]')?.offsetWidth", 6)
        assert await b.js("innerWidth===360 && !last.dur && !room.loading && draft.value==='这条还没发'")
        if "--actions" in sys.argv:
            from test_desktop_browse import drag
            await drag(b, {"items": [{"mimeType": "text/uri-list", "data": "https://example.invalid/news.mp4"}]}, "room")
            extra = Path(b.dir) / "room-extra.mkv"
            source = Path(b.config).parent / "media/SyncCheck.mkv" if "--zip" in sys.argv else rig.CHECK_VIDEO
            shutil.copyfile(source, extra)
            await drag(b, {"items": [], "files": [str(extra)]}, "room")
            await a.until("entriesSeen.length===3", 6)
            assert await a.js("entriesSeen[1].kind==='url' && entriesSeen[2].kind==='file' && !entriesSeen.some(x=>x.played)")
            assert await b.js("room.waiting && innerWidth===360 && !last.dur")
            print("通过  在小面板直接拖网址和文件进房，未替换当前片，未自动展开")
            await trash_and_undo(a, b)
        await action(b, "room-back")
        print("通过  对方开片时留在小面板，保留聊天草稿，点加入后才加载影片")
    for app in (a, b):
        await app.until("!!room.current && document.querySelector('#yqk-seek')?.max>30 && last.paused")
        await fit(app)
        if app is b and "--guest04" not in sys.argv and "--test05" not in sys.argv:
            assert await b.js("draft===document.querySelector('#yqk-chat-input') && draft.value==='这条还没发'")
            await b.js("draft.blur()")
        if not await app.js("room.ready"):
            await action(app, "room-ready")
    await a.until("room.members.every(m=>m.ready)")
    print("通过  聊天、分享、双方准备", "立即一起看" if "--direct" in sys.argv else "先入片单再选片")
    await action(a, "ctrl-toggle")
    await b.until("!last.paused && last.pos>0.4", 8)
    await action(b, "ctrl-toggle")
    await a.until("last.paused", 8)
    await a.until("room.members.every(m=>m.status==='watching')", 6)
    await asyncio.sleep(1.1)
    if "--actions" in sys.argv:
        await a.until("entriesSeen[0].played && !entriesSeen[1].played")
        await playhead(a, 4)
        await b.until("last.paused && Math.abs(last.pos-4)<0.5", 8)
        taps = """document.activeElement?.blur();
          for(let n=0;n<2;n++)for(let t of ['keydown','keyup'])
            document.dispatchEvent(new KeyboardEvent(t,{key:'ArrowRight',bubbles:true}))"""
        await asyncio.gather(a.js(taps), b.js(taps))
        for app in (a, b):
            await app.until("last.paused && Math.abs(last.pos-14)<0.35", 6)
        await asyncio.sleep(1.1)
        for app in (a, b):
            assert await app.js("last.paused && Math.abs(last.pos-14)<0.35")
        print("通过  两人从同一进度各快进两次，4 秒跳到 14 秒，已播放标记同步")
        await permission_tracks(a, b)
    await playhead(a, 24)
    await b.until("last.paused && Math.abs(last.pos-24)<0.5", 8)
    print("通过  双向同步播放、暂停、跳转", await a.js("last.pos"), await b.js("last.pos"))
    if "--hold" in sys.argv:
        await hold(a, b)
    await action(a, "mode-solo")
    await a.until("room.private && !document.querySelector('#yqk-stage-banner').hidden", 5)
    await playhead(a, 9)
    await b.until("room.members.some(m=>m.status==='away')", 6)
    await asyncio.sleep(1)
    assert await b.js("last.paused && Math.abs(last.pos-24)<0.5")
    assert await a.js("Math.abs(last.pos-9)<0.5")
    if "--catchup" in sys.argv:
        await catchup(a, b)
    await action(a, "room-back")
    await a.until("!room.private && Math.abs(last.pos-room.playback.pos)<0.5", 7)
    print("通过  自己看时跳到 9 秒不改变对方的 24 秒，回到房间重新对齐")
    if "--actions" in sys.argv:
        await action(a, "go-home")
        await a.until("innerWidth===360 && !q('.yqk-flip-ghost') && !!q('[data-act=drawer-leave]')?.offsetWidth")
    await action(a, "drawer-leave")
    await action(a, "confirm-leave")
    if relay:
        await a.until("!room.connected && !room.connecting", 6)
        try:
            _, probe = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", settings["local_port"]), 3)
        except ConnectionRefusedError:
            print("通过  创建者离开时释放本地端口")
        else:
            probe.close()
            raise AssertionError("本机监听未停止")
    if mode == "server":
        await b.until("room.connected && room.members.length===1", 7)
        print("通过  独立服务器在创建者退房后仍可观看")
        await action(b, "drawer-leave")
        await action(b, "confirm-leave")
    await b.until("room.connected===false && !room.connecting", 7)
    personal = ("#yqk-landing" if "--actions" in sys.argv else "#yqk-side") + " [data-act=pick-personal]"
    await a.until("!room.connected && !!document.querySelector('%s')" % personal)
    assert await a.js("document.querySelectorAll('%s').length===1" % personal)
    for app in (a, b):
        await app.until("!document.querySelector('.yqk-flip-ghost,.yqk-drag-backdrop')", 3)
        if count := await app.js("snapshotFallbacks"):
            print("过渡截图暂不可用，已完成布局且没有遮罩残留", count)
        assert not await app.js("faults.length")
        assert invite.split()[2] not in app.log()
        companion = Path(app.config).parent / "app/portable_config/scripts/yiqikan/yiqikan.log"
        if companion.exists():
            assert invite.split()[2] not in companion.read_text(encoding="utf8", errors="replace")
    print("通过  退房与个人片单保留，运行日志不含连接码")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-two-", ignore_cleanup_errors=True) as tmp:
        if "--zip" in sys.argv:
            apps = released(tmp)
        else:
            shutil.copytree(rig.host_bin(), Path(tmp) / "bin")
            rig.HOST = tmp
            media = Path(tmp) / "media"
            media.mkdir()
            video = shutil.copyfile(rig.CHECK_VIDEO, media / "SyncCheck.mkv")
            conf = "auto_connect=no\nfilename_privacy=hash\nmedia_dirs=%s\n" % media
            apps = [rig.App(tmp, name, ui=str(ROOT / "desktop" / "app"), conf=conf, args=args)
                    for name, args in [("甲", [str(video)]), ("乙", [])]]
        try:
            mode = next((s for s in ("map","vpn","server") if "--" + s in sys.argv), "lan")
            print("联调模式", mode)
            async with connection(mode, tmp) as settings:
                await paired(*apps, mode, settings)
        except Exception:
            for app in apps:
                if app.cdp and not app.cdp.closed.is_set():
                    print(await app.js("""({errors:window.faults,updates:window.changes,
                        active:window.room?.connected,ready:window.room?.ready,
                        private:window.room?.private,count:window.room?.count,
                        t:window.last?.pos,paused:window.last?.paused})"""))
            raise
        finally:
            for app in reversed(apps):
                if hasattr(app, "hwnd"):
                    await app.close()
                elif hasattr(app, "proc") and app.proc.poll() is None:
                    app.proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
