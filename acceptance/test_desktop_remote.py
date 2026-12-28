"""Two real WebView2/MPV desktops on synthetic LAN and DAV endpoints.

Use an isolated Windows desktop, as this test drives the native library login.
Only the temp extractions get loopback fixtures. No system clipboard, remote
credentials, real NIC advertisements or private library are needed.
"""
import asyncio
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import socket
import tempfile
from threading import Thread
from urllib.parse import quote, unquote

import test_hall_peers as peers
from test_desktop_dual import action, click, released, rig
from test_library_playback import fixture

FOLDER = "季风 · 纪录片"
FILM = "03 潮水与风.mkv"


class Library(fixture.Fixture):
    def do_PROPFIND(self):
        folder = unquote(self.path)
        names = (["望向海岸/", "旅行日记/", FOLDER + "/", "看过的电影/", "树影与鸟鸣.mkv", "雪山来信.mkv"]
                 if folder == fixture.ROOT else
                 ["01 清晨的第一班渡轮.mkv", "02 岛上的鲸.mkv", FILM, "04 风从峡谷来.mkv",
                  "05 消失的水道.mkv", "06 月亮的背面.mkv", "07 追光的人.mkv", "08 沉入海底的信.mkv"]
                 + [f"{i:02d} 海边观测.mkv" for i in range(9, 44)])
        self.server.xml = fixture.listing(fixture.response(quote(folder), True), *(
            fixture.response(quote(folder + name), name.endswith("/"), len(self.server.movie)) for name in names))
        super().do_PROPFIND()


def local_only(app, port, tmp):
    folder = Path(app.config).parent.resolve()
    assert folder.is_relative_to(Path(tmp).resolve())
    code = folder / "app/portable_config/scripts/yiqikan/yqk"
    with (code / "plugins/room_api.py").open("a", encoding="utf8") as f:
        f.write(f"""
lan_rooms._NETWORKS = [ipaddress.ip_network("127.0.0.0/8")]
lan_rooms._PORT = {port}
networks = lambda: [dict(address='127.0.0.1', kind='lan', name='LAN')]
usable = lambda ip: str(ip) == '127.0.0.1'
""")
    with (code / "webdav.py").open("a", encoding="utf8") as f:
        f.write("""
_fixture_allowed = _allowed
def _allowed(ip, private, loopback):
    return str(ip) == '127.0.0.1' and _fixture_allowed(ip, private, True)
""")


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.7)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / (name + ".png")))


async def nearby(host, guest):
    await action(host, "drawer-create")
    await host.until("!!q('.lan-offer input')", 5)
    assert not await host.js("q('.lan-offer input').checked")
    await host.js("""q('#yqk-create-nick').value='阿蓝';q('#yqk-create-room').value='海岸放映室';
        q('.lan-offer input').click()""")
    await shot(host, "附近-允许发现")
    await click(host, "#yqk-form-create [type=submit]")
    await host.until("!!q('.lan-pass button')", 8)
    await click(host, ".lan-pass button")
    await host.until("q('.lan-pass code').textContent.length===22", 5)
    key = await host.js("q('.lan-pass code').textContent")
    await host.js("""document.head.appendChild(document.createElement('style')).textContent=
        '.lan-pass code, .yqk-invite-box span {-webkit-text-security:disc}'""")
    await shot(host, "附近-加入码已遮盖")
    await click(host, "#yqk-drawer [data-act=drawer-close]")
    await action(guest, "drawer-join")
    await guest.js("q('#yqk-join-nick').value='小橘'")
    await click(guest, "[data-lan-scan]")
    await guest.until("q('.lan-list b')?.textContent==='海岸放映室'", 6)
    await click(guest, ".lan-list button")
    await guest.js("q('.lan-join input').value=" + json.dumps(key))
    await shot(guest, "附近-查找到房间")
    await click(guest, "#yqk-form-join [type=submit]")
    for page in host, guest:
        await page.until("room.connected && room.members.length===2 && q('#yqk-drawer').hidden", 10)
        assert key not in await page.js("JSON.stringify(room)+document.body.innerText")
    print("PASS opt-in LAN, private 22-character code, passive loopback scan, two peers joined")


def label(hwnd):
    text = ctypes.create_unicode_buffer(100)
    rig.u.GetWindowTextW(w.HWND(hwnd), text, len(text))
    return text.value


async def native(page, endpoint):
    await click(page, "[data-dav=connect]")
    for _ in range(100):
        await asyncio.sleep(.1)
        dlg = next((h for h in rig.windows() if rig.pid_of(h) == page.proc.pid and
                    rig.u.IsWindowVisible(h) and label(h) == "连接私有片库"), None)
        if dlg:
            break
    assert dlg
    children = [h for h in rig.windows(dlg) if rig.pid_of(h) == page.proc.pid]
    edits = sorted((h for h in children if ".EDIT." in rig.class_of(h).upper()),
                   key=lambda h: (rig.client(h)[1], rig.client(h)[0]))
    assert len(edits) == 4  # First edit is the optional favorite alias.
    for h, value in zip(edits[1:], (endpoint, "小明", "验证")):
        text = ctypes.create_unicode_buffer(value)
        assert rig.u.SendMessageW(h, 0xC, 0, ctypes.addressof(text))
    for prefix in ("允许连接", "允许明文", "连接片库"):
        btn = next(h for h in children if label(h).startswith(prefix))
        assert rig.u.PostMessageW(btn, 0xF5, 0, 0)
    await page.until("!!q('.dav-files button')", 10)


async def browse(page, endpoint, first):
    if first:
        await action(page, "drawer-open")
        await click(page, "#yqk-drawer [data-act=drawer-vault]")
    else:
        await click(page, "#yqk-stage-banner [data-act=drawer-vault]")
    await page.until("!!q('[data-dav=connect]')", 5)
    await native(page, endpoint)
    if first:
        await shot(page, "片库-浏览")
    await click(page, '[data-dav=file][title="' + FOLDER + '"]')
    await page.until("!!q('[data-dav=next]')", 5)
    await click(page, "[data-dav=next]")
    await page.until("q('.dav-files')?.children.length===3", 5)
    await click(page, "[data-dav=prev]")
    await page.until("q('.dav-files')?.children.length===40", 5)
    await click(page, '[data-dav=file][title="' + FILM + '"]')
    print("PASS native login, root, folder, 40+3 rows and explicit file selection")


async def batch(host, guest, endpoint):
    await browse(host, endpoint, True)
    await host.js("""(()=>{let s=q('.dav-tools input');s.value='海边';
        s.dispatchEvent(new Event('input'));})()""")
    await host.until("q('.dav-files').children.length===35", 5)
    await host.js("""(()=>{let s=q('.dav-tools select');s.value='reverse';
        s.dispatchEvent(new Event('change'));})()""")
    await host.until("q('.dav-files button').title.startsWith('43 ')", 5)
    await click(host, "[data-dav=multi]")
    await click(host, "[data-dav=page]")
    await host.until("q('.dav-count').textContent.includes('35 /')", 5)
    await click(host, '.dav-files [data-row="1"]')
    await shot(host, "片库-筛选与批量")
    await click(host, "[data-dav=add]")
    await host.until("q('.dav-status').textContent.includes('34 部')", 5)
    rows = (await host.js("hallRequest('queue.list',{})"))["items"]
    chosen = [r for r in rows if r.get("temporary")]
    assert len(chosen) == 34 and [r["title"][:2] for r in chosen[:2]] == ["43", "41"]
    assert "海边" not in await guest.js("document.body.innerText+JSON.stringify(room)")
    assert "海边" not in (Path(host.data) / "queue.json").read_text("utf8")
    await click(host, '.dav-files [data-row="0"]')
    await click(host, "[data-dav=start]")
    await host.until("last.ready && last.title==='私有片库' && q('#yqk-drawer').hidden", 12)
    assert await host.js("last.item_id") == chosen[0]["id"]
    await host.js("hallRequest('queue.next',{})")
    await host.until("last.ready && last.item_id===" + json.dumps(chosen[1]["id"]), 10)
    await host.js("hallRequest('library.disconnect',{})")
    assert not any(x.get("temporary") for x in (await host.js("hallRequest('queue.list',{})"))["items"])
    assert "海边" not in (Path(host.data) / "queue.json").read_text("utf8")
    print("PASS full directory filter, reverse, 34 local-only rows, queue play/next, disconnect cleanup")


async def room_play(host, guest, endpoint):
    await browse(host, endpoint, True)
    await click(host, "[data-dav=play]")
    await host.until("last.ready && last.title==='私有片库' && q('#yqk-drawer').hidden", 12)
    assert not await guest.js("room.current")
    await action(host, "drawer-open")
    await click(host, "#yqk-drawer [data-act=drawer-vault]")
    await host.until("!!q('.dav-files button')", 5)
    await click(host, '[data-dav=file][title="' + FOLDER + '"]')
    await host.until("!!q('[data-dav=next]')", 5)
    await click(host, '[data-dav=file][title="' + FILM + '"]')
    await click(host, "[data-dav=confirm]")
    assert not await guest.js("room.current")
    await shot(host, "片库-私密分享")
    await click(host, "[data-dav=share]")
    await guest.until("room.waiting && !!q('#yqk-stage-banner [data-act=room-back]')?.offsetWidth", 8)
    await action(guest, "room-back")
    await guest.until("!!room.missing && !!q('#yqk-stage-banner [data-act=drawer-vault]')", 12)
    assert FILM not in await guest.js("document.body.innerText+JSON.stringify(room)")
    await browse(guest, endpoint, False)
    await shot(guest, "片库-匹配缺片")
    await click(guest, "[data-dav=match]")
    for page in host, guest:
        await page.until("!room.missing && !room.loading && last.ready && q('#yqk-drawer').hidden", 12)
        text = await page.js("JSON.stringify([room,last,personal])+document.body.innerText")
        for value in (endpoint, "验证", FILM, FOLDER, fixture.AUTH, "/yqk-dav/"):
            assert value not in text
    await host.js("hallRequest('control.seek',{pos:4,scope:'room'})")
    for page in host, guest:
        await page.until("last.pos>=3.7", 8)
    for page in guest, host:
        await action(page, "drawer-open")
        await click(page, "#yqk-drawer [data-act=drawer-vault]")
        await page.until("!!q('.dav-files button')", 5)
        await click(page, "[data-dav=leave]")
        await click(page, "[data-dav=disconnect]")
        await page.until("!!q('[data-dav=connect]')", 6)
        assert not (await page.js("hallRequest('library.status',{})"))["connected"]
    print("PASS private playback, explicit share, local matching, synced seek, no credentials / filenames outside library, disconnect")


async def run(tmp):
    http = fixture.ThreadingHTTPServer(("127.0.0.1", 0), Library)
    http.movie = Path(rig.CHECK_VIDEO).read_bytes()
    http.requests, http.status, http.block, http.content_range = [], None, None, None
    http.handle_error = lambda *args: None
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    old = rig.HOST
    host, guest = released(tmp)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            for page in host, guest:
                local_only(page, s.getsockname()[1], tmp)
        player, viewer = await peers.boot(host), await peers.boot(guest)
        await host.until("last.ready", 12)
        await nearby(host, guest)
        await batch(host, guest, f"http://127.0.0.1:{http.server_port}{fixture.ROOT}")
        await room_play(host, guest, f"http://127.0.0.1:{http.server_port}{fixture.ROOT}")
        for page in host, player, guest, viewer:
            assert not await page.js("problems.length")
    finally:
        rig.HOST = old
        for page in guest, host:
            if getattr(page, "hwnd", None):
                await page.close()
        http.shutdown()
        http.server_close()
        thread.join(3)


if __name__ == "__main__":
    from test_startup_failure import require_private_desktop
    require_private_desktop()
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-remote-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
