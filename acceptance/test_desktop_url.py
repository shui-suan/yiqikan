"""真实桌面包粘贴链接。默认使用本地临时视频，显式 --bili 才使用公开样片。"""
import asyncio
import contextlib
import http.server
import json
import re
import sys
import subprocess
import tempfile
import threading
from pathlib import Path

from test_desktop_room import released, action, rig, fit
from test_desktop import click
from test_desktop_dual import pages

SIGNED = "/stream?id=1&timestamp=123&id=2&si=abc&token=a%20b%2fc%3D&list=4,5"
BILI = "https://www.bilibili.com/video/BV1GJ411x7h7/"


@contextlib.contextmanager
def service(tmp, video, assets):
    data = video.read_bytes()
    sources = {name: ("video/x-matroska", data) for name in ["/test.mkv", SIGNED, "/video"]}
    class Hits(list):
        blocked = False
        cut_at = None
        resumed = False
        sent = 0

    hits = Hits()
    sources["/interrupted.mkv"] = ("video/x-matroska", data)
    if assets:
        # Produce short-lived MP4 and MPEG-TS fixtures with the shipped encoder.
        for fmt, name, mime in [("mp4","movie.mp4","video/mp4"), ("mpegts","part.ts","video/mp2t")]:
            dest = Path(tmp) / name
            subprocess.run([str(assets), "--no-config", "--load-scripts=no", "--no-audio", "--ovc=libx264",
                            "--ovcopts=preset=ultrafast", "--of=" + fmt, "--o=" + str(dest), str(video.resolve())],
                           cwd=tmp, capture_output=True, check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            sources["/"+name] = (mime, dest.read_bytes())
        sources["/watch.m3u8"] = ("application/vnd.apple.mpegurl", (
            b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:60\n#EXT-X-MEDIA-SEQUENCE:0\n"
            b"#EXTINF:59.933,\npart.ts\n#EXT-X-ENDLIST\n"))

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            hits.append(self.path)
            if hits.blocked or self.path not in sources:
                self.send_error(403)
                return
            mime, data = sources[self.path]
            m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            start = int(m[1]) if m else 0
            end = min(len(data), int(m[2]) + 1) if m and m[2] else len(data)
            if start >= end:
                self.send_error(416)
                return
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end-start))
            if m:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end-1, len(data)))
            self.end_headers()
            if self.command == "GET":
                if self.path == "/interrupted.mkv":
                    if hits.cut_at is None and end - start > 16384:
                        end = hits.cut_at = start + 16384
                        self.close_connection = True
                    elif hits.cut_at and start == hits.cut_at:
                        hits.resumed = True
                with contextlib.suppress(ConnectionError):
                    chunk = memoryview(data)
                    for off in range(start, end, 65536):
                        block = chunk[off:min(end, off + 65536)]
                        self.wfile.write(block)
                        hits.sent += len(block)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield "http://127.0.0.1:%d" % server.server_port, hits
        finally:
            server.shutdown()
            t.join()


async def launch(app):
    rig.HOST = app.host_dir
    # 仅在一次性副本中禁止声音，将调试日志留在临时目录。
    cfg = Path(app.config).parent / "app/portable_config/mpv.conf"
    with cfg.open("a", encoding="utf8") as f:
        f.write("\nao=null\nlog-file=./url-test.log\n")
    await app.start()
    # 双窗的表单和回复在面板，mpv、视频占位和播控在放映窗。pages 同时绑定各自的 HWND 和 WebView。
    player = await pages(app) if app.settings.get("windows") == "dual" else app
    await app.until("!!document.querySelector('#yqk-landing')")
    if player is app:
        await app.js("""window.last={};window.room={};
          chrome.webview.addEventListener("message", ({data:m})=>{
            if(m.type==='playback.updated') last=m.payload;
            if(m.type==='plugin.event' && m.payload.name==='room_updated')room=m.payload.data;
          })""")
    await app.js("""window.result=[];
      chrome.webview.addEventListener("message", ({data:m})=>{
        if(!m.event && (m.error || m.data?.status)) result.push(m.error?.code||m.data.status);
      })""")
    return player


async def wake_controls(player):
    """模拟宿主报告指针进入画面下沿，不移动系统鼠标。"""
    await player.js("""chrome.webview.dispatchEvent(new MessageEvent('message', {
        data:{event:true, type:'window.pointer', payload:{active:true, inside:true, bottom:true}}
    }))""")
    await player.until("!document.querySelector('#yqk-shell:is(.idle,.tucking)')", 3)


async def tool(player, name):
    await wake_controls(player)
    await click(player, "#yqk-deck #yqk-btn-" + name)


async def open_url(app, player, url, trusted=False):
    if not await app.js("!!document.querySelector('#yqk-quick [data-act=drawer-url]')?.offsetWidth"):
        await action(app, "drawer-open")
    await action(app, "drawer-url")
    await app.js("""{result=[];const e=document.querySelector('#yqk-url-input');
      e.value=%s; e.form.requestSubmit()}""" % json.dumps(url))
    if not trusted:
        await app.until("!!document.querySelector('[data-act=trust-confirm]')", 5)
        assert await app.js("result.join()==='UNTRUSTED_DOMAIN'")
        await action(app, "trust-confirm")
    await app.until("result.some(x=>x!=='UNTRUSTED_DOMAIN')", 35)
    status = await app.js("result.at(-1)")
    print("播放结果", status)
    if status != "loaded":
        return False
    await app.until("last.pos>0.3 && last.dur>20 && !last.paused", 10)
    await fit(player)
    return True


async def sharing(a, b, base, hits, late=False):
    a.args = []
    player = await launch(a)
    viewer = await launch(b)
    bili = "--bili" in sys.argv
    assert await open_url(a, player, BILI if bili else base + SIGNED, bili)
    await action(a, "drawer-create")
    await a.js("""{const f=document.querySelector('#yqk-form-create');
        f.querySelector('#yqk-create-nick').value='甲';f.requestSubmit()}""")
    await a.until("!!document.querySelector('.yqk-invite-box span')")
    invite = await a.js("document.querySelector('.yqk-invite-box span').textContent")
    await action(a, "drawer-close")

    async def join():
        await action(b, "drawer-join")
        await b.js("""{const f=document.querySelector('#yqk-form-join');
            f.querySelector('#yqk-join-nick').value='乙';
            f.querySelector('#yqk-join-invite').value=%s;f.requestSubmit()}""" % json.dumps(invite))
        await b.until("room.connected && room.members.length===2")

    if not late:
        await join()
    await action(a, "drawer-share-current")
    await action(a, "share-now")
    await a.until("room.current?.kind==='url'", 6)
    assert bili or await a.js("room.current.uri.includes('timestamp=123')")
    if late:
        await join()
    if "--test05" not in sys.argv:
        await b.until("room.waiting && !!document.querySelector('[data-act=room-back]')?.offsetWidth", 6)
        assert await b.js("innerWidth===360 && !room.untrusted && !room.loading && !last.dur")
        if viewer is not b:
            assert not rig.u.IsWindowVisible(viewer.hwnd)
        await action(b, "room-back")
    if bili:
        await b.until("last.dur>30 && last.paused && !room.failed && !room.untrusted", 35)
        await fit(viewer)
        print("通过  B站视频两端分别解析")
        await action(a, "drawer-leave")
        await action(a, "confirm-leave")
        await b.until("!room.connected && !room.connecting")
        return
    await b.until("room.untrusted && !!document.querySelector('[data-act=room-trust]')?.offsetWidth", 6)
    assert not await b.js("last.dur>1")
    hits.clear()
    await action(b, "mode-solo")
    await b.until("room.private && !room.untrusted", 4)
    await action(b, "room-back")
    await b.until("room.untrusted && !!document.querySelector('[data-act=room-trust]')?.offsetWidth")
    assert not hits
    if "--retry" in sys.argv:
        hits.blocked = True
        await action(b, "room-trust")
        await b.until("room.failed && !!document.querySelector('[data-act=room-back]')?.offsetWidth", 30)
        assert hits
        hits.clear()
        hits.blocked = False
        await action(b, "room-back")
        await b.until("room.untrusted && !!document.querySelector('[data-act=room-trust]')?.offsetWidth", 6)
        assert not hits
        print("通过  403 失败提示与重试前重新确认")
    await action(b, "room-trust")
    await b.until("!room.untrusted && last.dur>30 && last.paused", 10)
    await fit(viewer)
    assert hits and all(x == SIGNED for x in hits)
    print("通过  房间直链，先拒绝再回房单次确认，原始签名保留", "后加入" if late else "先加入")
    assert await open_url(a, player, base + "/video")
    await a.until("room.private", 5)
    await action(a, "drawer-share-current")
    await action(a, "share-now")
    await b.until("room.untrusted && room.current.uri.endsWith('/video')", 6)
    await action(b, "room-trust")
    await b.until("!room.untrusted && last.dur>30 && !room.failed", 10)
    await b.until("room.members.some(m=>m.me && m.status==='watching')", 6)
    print("通过  同一域名下一条需再次确认，并可继续播放")
    await action(a, "drawer-leave")
    await action(a, "confirm-leave")
    await b.until("!room.connected && !room.connecting")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-url-",ignore_cleanup_errors=True) as tmp, contextlib.ExitStack() as stack:
        apps = released(tmp)
        app = apps[1]
        folder = Path(app.config).parent
        encoder = folder / "app/mpv.exe" if "--formats" in sys.argv else None
        base, hits = stack.enter_context(service(tmp, folder / "media/SyncCheck.mkv", encoder))
        try:
            if "--room" in sys.argv:
                await sharing(*apps, base, hits, "--late" in sys.argv)
                return
            player = await launch(app)
            if "--personal-retry" in sys.argv:
                hits.blocked = True
                assert not await open_url(app, player, base + SIGNED)
                assert await app.js("result.at(-1)==='LOAD_FAILED'")
                await app.until("!!document.querySelector('[data-act=retry-open]')?.offsetWidth", 4)
                assert not await app.js("document.body.innerText.includes('token=')")
                hits.blocked = False
                hits.clear()
                await action(app, "retry-open")
                await app.until("!!document.querySelector('[data-act=trust-confirm]')?.offsetWidth", 5)
                assert not hits, "retry may not reuse trust_once"
                await action(app, "trust-confirm")
                await app.until("last.pos>.3 && last.dur>20 && !last.paused && last.ready", 12)
                assert hits and all(x == SIGNED for x in hits)
                assert not await app.js("!!document.querySelector('[data-act=retry-open]')?.offsetWidth")
                await fit(player)
                print("通过  个人链接遇到 403 后手动重试，重新确认域名，签名完整且未出现在提示中")
                return
            if "--interrupted" in sys.argv:
                assert await open_url(app, player, base + "/interrupted.mkv")
                await app.until("last.pos>3 && !last.buffering && last.ready", 12)
                assert hits.cut_at == 16384 and hits.resumed, "未从断流处继续传输"
                print("通过  实际 HTTP 响应中断后从第 16384 字节续传并继续播放")
                return
            if "--bili" in sys.argv:
                assert await open_url(app, player, BILI, True)
                print("通过  B站页面")
                if "--quality" in sys.argv:
                    await player.js("""window.loadedComments=false;
                      chrome.webview.addEventListener("message", ({data:m})=>{
                        if(m.type==="plugin.event" && m.payload.plugin_id==="danmaku" &&
                            m.payload.name==="loaded") loadedComments=true;
                      })""")
                    await tool(player, "quality")
                    await player.until("!!document.querySelector('#quality-rows [data-height]')", 6)
                    heights = await player.js("""Array.from(document.querySelectorAll(
                        '#quality-rows [data-height]'), e=>Number(e.dataset.height))""")
                    current = await player.js("last.height")
                    other = next(h for h in heights if h and h != current)
                    print("可选分辨率", heights)
                    bounds = await fit(player)
                    targets = [other]
                    if "--cycles" in sys.argv or "--stress" in sys.argv:
                        times = 5 if "--stress" in sys.argv else 2
                        targets += [h for h in heights if h and h != other] + [h for h in heights if h] * times
                    for index, target in enumerate(targets):
                        if index:
                            await tool(player, "quality")
                            await player.until("!!document.querySelector('#quality-rows [data-height]')", 6)
                        await click(player, '#quality-rows [data-height="%d"]' % target)
                        await player.until("last.height===%d && !last.paused && !last.buffering" % target, 16)
                        start = await player.js("last.pos")
                        if index:
                            assert start >= previous - .5, "切画质后进度倒退"
                        await player.until("last.pos>%f" % (start + .6), 12)
                        previous = await player.js("last.pos")
                        assert await fit(player) == bounds, "换画质不应改变视频区的尺寸或位置"
                        print("通过  在线切换分辨率并继续播放", current, target, bounds,
                              "播放条目", await player.js("last.comments?.entry"))
                        current = target
                    await tool(player, "sub")
                    await click(player, "#yqk-tools [data-action=plugin]")
                    await player.until("!!document.querySelector('#adjust-size')", 6)
                    await player.js("document.querySelector('#adjust-size').value=36")
                    await click(player, "#yqk-tools [data-action=apply]")
                    await player.until("loadedComments", 25)
                    print("通过  B站视频开启弹幕、修改字号并加载")
                    if "--preset" in sys.argv:
                        await player.js("window.loadedComments=false")
                        # Wait for the first catalog request before changing tabs.
                        # Use the same shelf and permission prompt as the market suite.
                        from test_desktop_market import STYLE, button, open_market, ready, tap
                        await app.js("window.q = s => document.querySelector(s)")
                        await open_market(app, "appearance")
                        await tap(app, STYLE + " .mk-pick")
                        await ready(app, ".mk-offer" + STYLE)
                        await button(app, "quick")
                        await ready(app, STYLE + '[data-state="on"]')
                        await player.until("loadedComments", 20)
                        await action(app, "drawer-close")
                        await tool(player, "sub")
                        await player.until("!!document.querySelector('#yqk-tools [data-action=market]')", 6)
                        rendered = list((folder / "app/portable_config").rglob("*.ass"))
                        assert any(",38," in p.read_text(encoding="utf-8-sig") for p in rendered)
                        print("通过  真实弹幕重新渲染为预设的 38 号字，播控可管理预设")
                return
            for target in ["/test.mkv", "/video", SIGNED] + (["/movie.mp4", "/watch.m3u8"] if encoder else []):
                hits.clear()
                ok = await open_url(app, player, base + target)
                print("请求",hits[:3])
                assert ok and target in hits
            if encoder:
                assert "/part.ts" in hits
                print("通过  MP4 和 HLS 分片")
            print("通过  普通直链、无扩展名和含签名参数直链")
        except Exception:
            if app.cdp:
                try:
                    print(await app.js("""(()=>{const p=window.last || {};
                        return {result:window.result,pos:p.pos,dur:p.dur,height:p.height,rate:p.rate,
                                ready:p.ready,loaded:p.loaded,paused:p.paused,buffering:p.buffering,
                                loading:p.loading,trust:!!document.querySelector('[data-act=trust-confirm]')};
                    })()"""))
                except Exception:
                    print("验收页面已断开")
            log = Path(app.config).parent / "app/url-test.log"
            if log.exists():
                for line in [s for s in log.read_text(encoding="utf8",errors="replace").splitlines()
                             if any(w in s.lower() for w in ["[e]", "failed", "ytdl_hook] running","error:", "ytdl_hook] using"])][-12:]:
                    print(re.sub(r'https?://\S+', 'URL', line)[:200])
            print('命中测试服务', hits[:5])
            raise
        finally:
            for obj in apps:
                if hasattr(obj, "hwnd"):
                    await obj.close()
                elif hasattr(obj, "proc") and obj.proc.poll() is None:
                    obj.proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
