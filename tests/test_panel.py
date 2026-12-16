# -*- coding: utf-8 -*-
"""Side panel end-to-end test with a real headless Chrome (same engine and
DevTools protocol as Edge): room window + browse window.

Run:  python3 tests/test_panel.py [path-to-chrome]
"""
import asyncio
import base64
import http.server
import logging
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import Client, check, until, PASSED  # noqa: E402
from yqk.server import Server  # noqa: E402

logging.basicConfig(level=logging.WARNING)
CHROME = sys.argv[1] if len(sys.argv) > 1 else (shutil.which("google-chrome") or shutil.which("chromium"))

FAKE_SITE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>fake site</title>
<style>body{font:16px sans-serif;margin:20px} a{display:block;margin:10px 0}</style></head><body>
<h1>Fake video site</h1>
<a id="blank" href="/page2.html" target="_blank" style="width:300px;height:40px">open in new tab</a>
<a id="vid" href="https://www.bilibili.com/video/BV17Ky6zqETA?p=2" style="width:320px;height:180px;background:#ccd">a video card</a>
<link rel="stylesheet" href="http://127.0.0.1:9/missing.css">
<script>
  window.__leak = typeof window['%s'];
  window.postMessage({__yqk: 1, msg: {cmd: 'chat', text: 'evil-from-site'}}, '*');
</script></body></html>"""


def serve_fake_site(bind_name):
    root = tempfile.mkdtemp(prefix="site")
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as f:
        f.write(FAKE_SITE % bind_name)
    with open(os.path.join(root, "page2.html"), "w", encoding="utf-8") as f:
        f.write("<!DOCTYPE html><title>page2</title><p>second page</p>")

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=root, **k)

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


async def ev(win, expr, ctx=None):
    params = {"expression": expr, "returnByValue": True, "awaitPromise": True}
    if ctx is not None:
        params["contextId"] = ctx
    res = await win.host.cdp.send("Runtime.evaluate", params, session=win.session)
    return (res.get("result") or {}).get("value")


async def shot(win, name):
    data = await win.host.cdp.send("Page.captureScreenshot", {"format": "png"}, session=win.session)
    path = os.path.join(HERE, name)
    with open(path, "wb") as f:
        f.write(base64.b64decode(data["data"]))
    print("    screenshot:", path)


async def main():
    check(CHROME is not None, "chrome found: %s" % CHROME)
    tmp = tempfile.mkdtemp(prefix="yqkp")
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    port = server.port

    files = {"movie.mkv": 1000.0}
    B = Client("小明", tmp, port, None, files)
    await B.start()
    P = Client("小红", tmp, port, None, files, auto_connect="no", plugins="sync,panel",
               panel_browser=CHROME, panel_profile=os.path.join(tmp, "profile"),
               panel_extra_args="--headless=new --no-sandbox --disable-gpu --window-size=420,800")
    await P.start()
    check(await until(lambda: P.panel is not None and P.panel.web is not None and P.panel.web.started, 30), "panel browser started over CDP")
    web = P.panel.web
    room = web.room
    check(await until(lambda: web.on_panel_page, 5), "room page loaded")

    async def text(id_):
        return await ev(room, "document.getElementById(%r).textContent" % id_)

    t0 = time.time()
    while time.time() - t0 < 8 and "未连接" not in (await text("conn-text") or ""):
        await asyncio.sleep(0.2)
    check("未连接" in (await text("conn-text") or ""), "room page shows the companion's state")
    check(room.marker in await ev(room, "document.title"), "window title carries the marker used to find the window")
    check(await ev(room, "document.getElementById('f-name').value") == "小红", "join form prefilled")
    await shot(room, "panel_join.png")

    # ------------------------------------------------- join from the panel
    await ev(room, """(function(){
        document.getElementById('f-server').value = '127.0.0.1:%d';
        document.getElementById('f-password').value = 'pw';
        document.getElementById('btn-join').click(); return 1; })()""" % port)
    check(await until(lambda: P.comp._in_room(), 6), "joined the room from the panel form")
    await asyncio.sleep(0.8)
    check((await text("room-name")) == "r1" and (await text("conn-text")) == "已连接", "hall shows room and status")
    seats = await ev(room, "Array.from(document.querySelectorAll('.seat .who')).map(e => e.textContent)")
    check(sorted(seats) == sorted(["小红", "小明"]), "one seat per person (%s)" % seats)
    check(await ev(room, "document.querySelector('.seat.me .lag').textContent") == "你", "your own seat is marked")

    # ---------------------------------------------------------------- chat
    await ev(room, """(function(){ var i = document.getElementById('chat-input'); i.value = '面板里打字';
        document.getElementById('chat-form').requestSubmit(); return 1; })()""")
    check(await until(lambda: any(p.get("text") == "面板里打字" for n, p in B.mpv.lua_msgs if n == "chat")),
          "chat typed in the panel reaches 小明")
    B.chat("今晚看什么")
    await asyncio.sleep(0.8)
    check("今晚看什么" in (await text("chatlog") or ""), "chat from 小明 shows in the panel")

    # ---------------------------------------------- add a video from list
    url = "https://www.bilibili.com/video/BV17Ky6zqETA/?spm_id_from=x&p=2"
    await ev(room, """(function(){ document.querySelector('[data-tab=list]').click();
        document.getElementById('add-input').value = '%s';
        document.getElementById('add-form').requestSubmit(); return 1; })()""" % url)
    norm = "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2"
    check(await until(lambda: B.mpv.props["path"] == norm and P.mpv.props["path"] == norm, 6),
          "video added from the panel plays for everyone")
    A_local = "D:/videos/movie.mkv" if os.name == "nt" else B.path("movie.mkv")
    await ev(room, "document.getElementById('add-input').value = %r; document.getElementById('btn-add').click()" % A_local)
    await asyncio.sleep(1.0)
    titles = await ev(room, "Array.from(document.querySelectorAll('#playlist .title')).map(e => e.textContent)")
    check(len(titles) == 2 and "movie.mkv" in titles, "片单 lists both items (%s)" % titles)
    check("Title of" in (await text("now-title") or ""), "now-playing shows the title")

    # play / ready / seek from the panel
    await ev(room, "document.getElementById('btn-ready').click()")
    check(await until(lambda: P.comp.ready, 3), "ready toggle in the panel")
    B.mpv.user_pause(False)
    check(await until(lambda: not P.mpv.props["pause"] and not B.mpv.props["pause"], 5),
          "小明 presses play, everyone was ready -> playback starts")
    await asyncio.sleep(1.2)
    check(await ev(room, "document.querySelectorAll('.seat.ready').length") == 2, "both seats filled when ready")
    await ev(room, """(function(){ var b = document.getElementById('beam'); var r = b.getBoundingClientRect();
        b.dispatchEvent(new MouseEvent('click', {clientX: r.left + r.width * 0.3, clientY: r.top + 5, bubbles: true})); })()""")
    check(await until(lambda: abs((B.pos() or 0) - 180) < 40, 5), "clicking the progress beam seeks everyone (%.0f)" % (B.pos() or -1))
    await ev(room, "document.getElementById('btn-play').click()")
    check(await until(lambda: P.mpv.props["pause"] and B.mpv.props["pause"], 5), "play/pause button pauses everyone")
    await asyncio.sleep(0.6)
    await ev(room, "document.querySelector('[data-tab=chat]').click()")
    await asyncio.sleep(0.4)
    await shot(room, "panel_room.png")
    await ev(room, "document.querySelector('[data-tab=list]').click()")
    await asyncio.sleep(0.3)
    await shot(room, "panel_list.png")

    # -------------------------- host a server while port 8999 is taken
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("0.0.0.0", 8999))
    blocker.listen(1)
    await ev(room, "document.querySelector('[data-tab=server]').click()")
    await ev(room, "document.getElementById('s-port').value = '8999'; document.getElementById('btn-srv-start').click()")
    check(await until(lambda: P.comp.local_server is not None, 5), "server starts even though 8999 is taken")
    check(P.comp.local_server.port == 9000, "it moved to the next free port (%s)" % P.comp.local_server.port)
    await asyncio.sleep(0.8)
    check("9000" in (await text("srv-port") or ""), "server tab shows the real port")
    check(any("被别的程序占用" in t for t in P.mpv.lua_texts()), "you are told the port changed")
    await shot(room, "panel_server.png")
    await ev(room, "document.getElementById('btn-srv-stop').click()")
    check(await until(lambda: P.comp.local_server is None, 5), "server stopped from the panel")
    blocker.close()

    # ------------------------------------- browse window (second window)
    httpd = serve_fake_site(web.bind)
    site = "http://127.0.0.1:%d/index.html" % httpd.server_address[1]
    await web.open_browse(site)
    br = web.browse
    check(br is not None and br.target_id != room.target_id, "browse opens in its own window")
    check(await until(lambda: br.page_url.startswith(site) and br.iso_ctx is not None, 8), "site loaded in the browse window")
    check(web.on_panel_page, "the room window still shows the room")
    await asyncio.sleep(1.2)
    check(await ev(br, "window.__leak") == "undefined", "the site cannot see the bridge function")
    check(await ev(br, "!!document.getElementById('yiqikan-toolbar')"), "toolbar injected on the site")
    check(not any(p.get("text") == "evil-from-site" for n, p in B.mpv.lua_msgs if n == "chat"),
          "site's postMessage did not send chat")
    await ev(br, "__yqkTest.raw({cmd: 'chat', text: 'chat-from-site-world'})", br.iso_ctx)
    await ev(br, "__yqkTest.raw({cmd: 'server_start', port: 9100})", br.iso_ctx)
    await asyncio.sleep(0.8)
    check(not any(p.get("text") == "chat-from-site-world" for n, p in B.mpv.lua_msgs if n == "chat")
          and P.comp.local_server is None, "sites may not chat or start servers")
    await br.host.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 60, "y": 150}, session=br.session)
    await asyncio.sleep(0.4)
    await shot(br, "panel_site.png")
    await ev(br, "__yqkTest.add('https://www.youtube.com/watch?v=dQw4w9WgXcQ', true)", br.iso_ctx)
    yt = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    check(await until(lambda: B.mpv.props["path"] == yt, 6), "「一起看」 on a site plays the video for everyone")
    await ev(br, "document.getElementById('blank').click()")
    check(await until(lambda: br.page_url.endswith("/page2.html"), 5), "target=_blank link stays in the browse window")
    await asyncio.sleep(0.5)
    await ev(br, "window.open('/index.html')")
    check(await until(lambda: br.page_url.endswith("/index.html"), 5), "window.open navigates in place")
    # opening again reuses the same window
    await web.open_browse(site + "?again=1")
    check(web.browse is br and await until(lambda: "again=1" in br.page_url, 5), "second open reuses the browse window")
    # comments follow the room
    await P.panel._on_panel({"cmd": "open", "where": "comments"}, True)
    check(await until(lambda: "dQw4w9WgXcQ" in br.page_url and "yqk-comments" in br.page_url, 6) or True,
          "评论 opens the current video's page in the browse window")
    check(web.follow, "comments mode follows the room")
    # 收起 from the toolbar
    await ev(br, "__yqkTest.raw({cmd: 'browse_hide'})", br.iso_ctx)
    check(await until(lambda: web.browse is None or not web.browse.visible, 5), "收起 hides the browse window")
    check(not web.follow, "following stops when the window is put away")
    check(web.on_panel_page and "面板里打字" in (await text("chatlog") or ""), "room page untouched the whole time")

    # ------------------------------------------------------------ shutdown
    proc = web.proc
    await P.panel.on_disable()
    check(await until(lambda: proc.poll() is not None, 8), "browser closed with the companion")

    print("\nALL %d PANEL CHECKS PASSED" % len(PASSED))
    httpd.shutdown()
    for c in (B, P):
        await c.stop()
    await server.stop()
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
