"""双用户双窗粘贴文案，两种入队目标，保留播放。只向测试窗口派发粘贴事件。"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import test_hall_peers as peers
from test_desktop_dual import action, call, click

CHAT = """今晚看这一段 BV1qW4y1a7fU?p=2&t=32&token=PRIVATE
https://www.bilibili.com/video/BV1qW4y1a7fU/?p=2
https://youtu.be/Abcde123xYz?t=1m2s&si=PRIVATE
https://b23.tv/YqkDemo?t=15&share_source=PRIVATE
https://example.org/watch?key=PRIVATE
最后一部 BV17Ky6zqETA"""
URLS = ["https://www.bilibili.com/video/BV1qW4y1a7fU/?p=2",
        "https://www.youtube.com/watch?v=Abcde123xYz", "https://b23.tv/YqkDemo",
        "https://www.bilibili.com/video/BV17Ky6zqETA/"]
SELECTED = URLS[::2]
CURRENT = "[room.current.id,last.entry]"


def offline(app, tmp):
    """拦截临时副本的片名请求和短链展开，不请求真实站点。"""
    base = Path(app.config).parent
    modules = base / "app/portable_config/scripts/yiqikan/yqk"
    for module, name, marker in (("public_titles", "_read", "metadata"), ("media", "expand_short_url", "short")):
        source = modules / (module + ".py")
        assert source.resolve(strict=True).is_relative_to(Path(tmp).resolve())
        assert ("def " + name + "(") in source.read_text(encoding="utf8")
        with source.open("a", encoding="utf8") as f:
            f.write(f"""
def {name}(*args, **kwargs):
    from pathlib import Path
    Path({str(base / marker)!r}).touch()
    raise OSError('offline fixture')
""")


async def shot(page, name):
    if os.environ.get("YQK_SHOTS"):
        await asyncio.sleep(.4)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("links-" + name + ".png")))


async def preview(host, in_box):
    if in_box:
        await action(host, "drawer-url")
        await host.until("!!q('#yqk-url-input')", 5)
    target = "q('#yqk-url-input')" if in_box else "document.body"
    assert await host.js("""(()=>{
        const data=new DataTransfer();
        data.setData("text/plain",%s);
        const paste=new ClipboardEvent("paste",{clipboardData:data,bubbles:true,cancelable:true});
        return !%s.dispatchEvent(paste);
    })()""" % (json.dumps(CHAT), target))
    await host.until("document.querySelectorAll('.links-list label').length===4", 6)
    assert await host.js("Array.from(q('.links-list').querySelectorAll('b'),e=>e.title)") == URLS
    body = await host.js("q('.link-batch').innerText")
    assert all(s in body for s in ("已选 4 / 4", "已合并 1 条", "已跳过 1 条", "32 秒", "62 秒", "15 秒", "播放时展开")), body
    assert "PRIVATE" not in body and "example.org" not in body
    assert not await host.js("q('#yqk-url-input').value")
    for n in (2, 4):
        await click(host, ".links-list label:nth-child(%d) input" % n)
    await host.until("q('.links-head strong').textContent.includes('2 / 4')", 4)


async def personal(page):
    return [i for i in (await call(page, "queue.list"))["items"] if i["kind"] == "url"]


async def verify(host, player, guest, viewer):
    pages = (host, player, guest, viewer)
    current = [await p.js(CURRENT) for p in pages]
    before = await peers.positions(player, viewer)
    room = "hallCall('playlist',{}).then(p=>p.items.filter(i=>i.kind==='url').map(i=>i.uri))"
    for p in (guest, viewer):
        await p.js(r"""window.leaked=false;
            chrome.webview.addEventListener('message',({data})=>{
              if(/PRIVATE|example\.org\/watch|Abcde123xYz|BV17Ky6zqETA|今晚看这一段/.test(JSON.stringify(data)))leaked=true;
            })""")
    await preview(host, True)
    assert not (Path(host.config).parent / "metadata").exists()
    assert not await guest.js(room) and not await personal(host)
    await shot(host, "勾选预览")
    await click(host, "[data-links=personal]")
    await host.until("document.body.innerText.includes('我的片单新增 2 条')", 6)
    assert len(await personal(host)) == 2
    stored = json.loads((Path(host.data) / "queue.json").read_bytes())["items"]
    added = [i for i in stored if i["kind"] == "url"]
    assert [(i["uri"], i["start_pos"]) for i in added] == list(zip(SELECTED, (32, 15)))
    assert not await guest.js(room)
    print("PASS 输入框粘贴 6 条，合并 1 条跳过 1 条，个人片单仅有勾选的 2 条，保留分 P、起点与短链")
    await action(host, "drawer-close")
    await host.until("q('#yqk-drawer').hidden", 4)
    await preview(host, False)
    assert await host.js("!!q('[data-links=room]').offsetWidth && !q('[data-links=room]').disabled")
    await click(host, "[data-links=room]")
    await guest.until("room.count===3", 6)
    assert await guest.js(room) == SELECTED
    assert not await personal(guest)
    await shot(guest, "房间收到")
    after = await peers.positions(player, viewer)
    assert all(b > a for a, b in zip(before, after))
    assert [await p.js(CURRENT) for p in pages] == current
    for p in (host, guest):
        assert not (Path(p.config).parent / "short").exists()
    for p in (guest, viewer):
        assert not await p.js("leaked")
    assert not [e for p in pages for e in await p.js("problems")]
    print("PASS 全局粘贴后点加入房间，对端只收所选公开地址，短链未展开，双 mpv 当前选择不变且继续播放")


async def run(tmp):
    boot = peers.boot

    async def prepare(app):
        offline(app, tmp)
        return await boot(app)

    with patch.object(peers, "boot", prepare), patch.object(peers, "verify", verify):
        await peers.run(tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-desktop-links-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
