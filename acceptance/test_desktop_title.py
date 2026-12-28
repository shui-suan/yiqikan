"""两个双窗客户端、同包房间服。先打开分享卡、站上今晚专线的站台，再让后台片名回来。

默认只替换临时副本里的 HTTP 读取。YQK_TITLE_ONLINE=1 改用实际 B 站公开接口。
只播放包内的 SyncCheck，不播放链接，不碰系统键盘和剪贴板。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_dual import call, click
from test_desktop_metro import press, shot, says, stand, title_of

ONLINE = os.environ.get("YQK_TITLE_ONLINE") == "1"
URL = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
ROOM_URL = URL if ONLINE else URL + "?p=2"


def gate(app):
    return Path(app.config).parent / "answer"


def delay_response(app, tmp):
    """保留真实的 URL 过滤、解析、后台调度、落盘、联机和网页事件。"""
    module = Path(app.config).parent / "app/portable_config/scripts/yiqikan/yqk/public_titles.py"
    assert module.resolve(strict=True).is_relative_to(Path(tmp).resolve())
    source = module.read_text(encoding="utf8")
    assert "def _read(host, path):" in source
    source += f"""

_original_read = _read
def _read(host, path):
    import time
    from pathlib import Path
    assert host == 'api.bilibili.com' and path == '/x/web-interface/view?bvid=BV1qW4y1a7fU'
    gate = Path({str(gate(app))!r})
    gate.with_suffix('.waiting').touch()
    result = _original_read(host, path) if {ONLINE!r} else dict(code=0, data=dict(
        bvid="BV1qW4y1a7fU", title="镜头背后",
        pages=[dict(page=1, part="开场"), dict(page=2, part="长镜头")]))
    for _ in range(250):
        if gate.exists():
            return result
        time.sleep(.02)
    raise TimeoutError
"""
    module.write_text(source, encoding="utf8")


async def answer(app):
    for _ in range(100):
        if gate(app).with_suffix(".waiting").exists():
            gate(app).touch()
            return
        await asyncio.sleep(.05)
    raise AssertionError("没有收到后台查名请求")


async def personal(guest):
    await click(guest, "[data-act=list-personal]")
    result = await call(guest, "queue.add", items=[dict(input=URL)], select=False)
    item = result["ids"][0]
    row = f'#yqk-landing [data-drag-scope=personal][data-row-id="{item}"]'
    await guest.until(f"!!q('{row} .yqk-row-title')", 5)
    await click(guest, row + " [data-act=drawer-share-item]")
    info = "q('#yqk-drawer .yqk-info-card strong')?.textContent"
    await guest.until(info + "==='www.bilibili.com'", 5)
    await guest.js("window.shareButton=q('[data-act=share-queue]');shareButton.focus()")
    await answer(guest)
    title = await guest.until(f"personal.find(it=>it.id==={json.dumps(item)} && it.title!=='www.bilibili.com')?.title", 10)
    assert title != "www.bilibili.com" and (ONLINE or title == "镜头背后"), title
    assert await guest.js(info) == title
    assert await guest.js("shareButton===document.activeElement")
    await click(guest, "[data-act=share-cancel]")
    assert await guest.js(f"q('{row} .yqk-row-title').textContent") == title
    assert (await call(guest, "queue.list"))["items"][-1]["title"] == title
    await click(guest, "[data-act=list-room]")
    print("通过  个人片单与分享确认卡同时更新，确认按钮保持焦点", title)


async def verify(host, player, guest, viewer):
    pages = (host, player, guest, viewer)
    current = "[room.current.id,last.entry]"
    before = [await p.js(current) for p in (player, viewer)]
    await personal(guest)
    for p in pages:
        await p.js("""window.titles=[];
            chrome.webview.addEventListener('message', ({data:m})=>{
                if(m.type==='plugin.event' && m.payload.name==='playlist_updated')
                    titles=m.payload.data.items;
            })""")
    # 一人加一部，岔口上就是两条线
    for page, args in [(guest, dict(input="https://example.invalid/left", title="左边的片子")), (host, dict(input=ROOM_URL))]:
        await page.js("hallCall('add',%s)" % json.dumps(dict(args, play=False)))
        await host.until("titles.length===%d" % (2 if page is guest else 3), 6)
    target = await host.js("titles.find(it=>it.uri===%s)" % json.dumps(ROOM_URL))
    assert target and target["id"] > 0, target
    item = target["id"]
    row = f'#yqk-landing [data-row-id="{item}"] .yqk-row-title'
    await host.until(f"q('{row}')?.title==={json.dumps(target['label'])}", 5)
    await click(host, '[data-act="metro-open"]')
    await says(player, text="今晚专线")
    await press(player, "start")
    await guest.until("room.coop.phase==='watching'", 6)
    assert [await p.js(current) for p in (player, viewer)] == before
    assert not await player.js("last.paused")
    await call(player, "control.seek", pos=await player.js("last.dur") - 1.2, mode="absolute")
    await says(player, viewer, text="下一站去哪", seconds=15)
    n = await viewer.js(f"room.coop.layers[1].ids.indexOf({item})") + 1
    assert n and await viewer.js("room.coop.layers[1].ids.length") == 2
    await stand(viewer, n)
    await host.until(f"room.coop.votes[{n - 1}]===1", 6)
    state = "[room.coop.round,room.coop.level,room.coop.votes,room.coop.picked]"
    vote = await viewer.js(state)
    assert vote[1] == 2 and vote[3] == n, vote
    card = f"q('.mt-read button:nth-child({n})')"
    await viewer.js(card + ".focus()")
    await answer(host)
    title = await host.until(f"titles.find(it=>it.id==={item} && it.label!=={json.dumps(target['label'])})?.label", 10)
    assert ONLINE or title == "P2 · 长镜头 · 镜头背后", title
    for p in (host, guest):
        await p.until(f"q('{row}')?.title==={json.dumps(title)}", 6)
    for p in (player, viewer):
        await p.until(f"{title_of(n)}==={json.dumps(title)}", 6)
    assert not [e for p in pages for e in await p.js("problems")]
    assert await viewer.js(card + "===document.activeElement && " + card + ".ariaPressed==='true'")
    assert await viewer.js(state) == vote
    assert [await p.js(current) for p in (player, viewer)] == before
    assert await guest.js(f"room.coop.phase==='choosing' && room.coop.picked==={n}")
    await shot(guest, "补名后房间片单")
    await shot(viewer, "补名后的站台")
    print("通过  房间两份片单与两边画面上的站台都补了片名，站位、轮次与当前影片保持不变", title)


async def run(tmp):
    boot = peers.boot

    async def prepare(app):
        delay_response(app, tmp)
        return await boot(app)

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", verify):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-title-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
