"""在正式包的 WebView2 中重放网页拖放，所有数据均在临时目录。

--parts 只检查入队与房间分 P。默认再测立即播放，兼容单、双窗口包。
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from test_desktop_browse import action, drag, fit, launch, released, rig
from test_desktop_dual import pages
from test_desktop_share import sync
from test_desktop_url import BILI, SIGNED, service


def card(cover, url="", html="", plain=""):
    parts = [("text/uri-list", url), ("text/html", html), ("text/plain", plain)]
    data = {"items": [{"mimeType": mime, "data": text} for mime, text in parts if text]}
    if cover:
        data["files"] = [str(cover)]
    return data


async def saved(app, index, expected):
    """Assert the exact target on disk, and the ID-only projection in WebView."""
    row = await app.js("queueItems[%d]" % index)
    assert row["kind"] == "url" and "uri" not in row and "client_item_id" not in row, row.keys()
    items = json.loads((Path(app.data) / "queue.json").read_bytes())["items"]
    assert items[index]["id"] == row["id"] and items[index]["uri"] == expected


async def parts(app, cover, markup):
    # A moving cover may put the clip in text/uri-list and the unnumbered page
    # in text/plain. Only the anchor in the HTML fragment identifies the part.
    clip = "https://upos-sz-mirrorcos.bilivideo.com/upgcxcode/12/34/3456/3456_1-1-16_preview.mp4?token=private"
    link = '<a href="%s?from=home&amp;p=3">%s</a>' % (BILI.removeprefix("https:"), markup)
    p2, p3 = BILI + "?p=2", BILI + "?p=3"
    await drag(app, card(cover, clip, link, BILI), "queue")
    await app.until("queueItems.length===5", 5)
    await saved(app, 0, p2)
    await saved(app, 4, p3)
    assert await app.js("queueItems[4].title.startsWith('P3 · ')")
    assert await app.js("queueItems[0].id!==queueItems[4].id && !window.ran && !last.dur")
    print("通过  预览短片、普通链接和带分 P 的标题一起拖入，只保存目标 P3，P2 独立保留")

    # Real temporary TLS room on loopback. No media is selected or fetched.
    await sync(app, "create", name="观众", room="拖放测试", mode="map",
               address="127.0.0.1", local_port=rig.free_port())
    await app.until("dropRoom.connected && dropRoom.room_session && !dropRoom.count", 10)
    await drag(app, card(cover, p2, link), "room")
    await app.until("dropRoom.count===1", 5)
    await drag(app, card(cover, BILI, link), "room")
    await app.until("dropRoom.count===2", 5)
    await drag(app, card(None, clip), "room")
    await app.until("q('#yqk-toast').innerText.includes('预览')", 4)
    playlist = await sync(app, "playlist")
    assert [item["uri"] for item in playlist["items"]] == [p2, p3]
    assert [item["label"].split(" · ")[0] for item in playlist["items"]] == ["P2", "P3"]
    assert not playlist["current_id"] and await app.js("queueItems.length===5 && !last.dur")
    await sync(app, "leave")
    await app.until("!dropRoom.connected")
    print("通过  房间保留明确的 P2，普通链接从标题补全 P3，仅预览时提示且不入队、不播放")


async def check(app, tmp):
    dual = app.settings.get("windows") == "dual"
    if dual:
        await app.start()
        player = await pages(app)
    else:
        await launch(app)
        player = app
    await app.js("""window.queueItems = []; window.dropRoom = {};
        chrome.webview.addEventListener("message", ({data:m}) => {
            if (m.type === "queue.updated") queueItems = m.payload.items;
            if (m.type === "plugin.event" && m.payload.name === "room_updated") dropRoom = m.payload.data;
        })""")
    cover = Path(tmp) / "封面.jpg"
    cover.write_bytes(b"unused thumbnail")
    img = "https://i0.hdslb.com/bfs/archive/example.jpg@672w_378h_1c_!web-home-common-cover"
    markup = '<img src="%s" onload="window.ran=true">' % img
    # 首页推荐卡在 Edge 中的 HTML 只有 img。视频页在 URI 列表里，且同时有 Files。
    await drag(app, card(cover, "# comment\r\n" + BILI + "?p=2&spm_id_from=test", markup), "queue")
    await app.until("queueItems.length===1")
    await saved(app, 0, BILI + "?p=2")
    assert await app.js("q('#video-slot').hidden && (innerWidth===360 || !!q('.role-panel'))")
    print("通过  封面与链接一起拖入，只加入视频页并保留分 P，不展开播放窗口")

    html = '<a href="//www.bilibili.com/video/av123?p=3&amp;from=demo">%s</a>' % markup
    await drag(app, card(cover, img, html), "queue")
    await app.until("queueItems.length===2")
    await saved(app, 1, "https://www.bilibili.com/video/av123/?p=3")
    await drag(app, card(None, html='<a href="/video/av456/">视频</a>'), "queue", mask=2)
    await app.until("queueItems.length===3")
    await saved(app, 2, "https://www.bilibili.com/video/av456/")
    await drag(app, card(cover, img, '<a href="javascript:void(0)">%s</a>' % markup), "queue")
    await app.until("q('#yqk-toast').innerText.includes('只收到封面')")
    assert await app.js("!window.ran && queueItems.length===3 && q('#video-slot').hidden")
    print("通过  识别 HTML 里的视频地址，兼容只允许链接的拖放，单独图片给出提示")

    await drag(app, card(cover, plain="【影片标题】 https://b23.tv/abcd"), "queue")
    await app.until("queueItems.length===4")
    await saved(app, 3, "https://b23.tv/abcd")
    print("通过  从分享文字中取出 B 站短链接")

    await parts(app, cover, markup)
    if "--parts" in sys.argv:
        return

    media = Path(app.config).parent / "media/SyncCheck.mkv"
    with service(tmp, media, None) as (base, hits):
        await drag(app, card(cover, plain=base + SIGNED), "play")
        await app.until("!!q('[data-act=trust-confirm]')", 5)
        assert not hits
        await action(app, "trust-confirm")
        await app.until("last.ready && last.pos>0.3 && last.dur>20 && !last.paused", 10)
        await fit(player)
        assert hits and set(hits) == {SIGNED}
        await app.until("queueItems.length===6")
        await saved(app, 5, base + SIGNED)
        assert "timestamp=123" not in await app.js("JSON.stringify(queueItems)")
        assert await app.js("!queueItems.some(i=>i.kind==='file')")
        print("通过  立即播放沿用陌生域名确认，授权后原样读取签名链接并出画面")


async def main():
    with tempfile.TemporaryDirectory(prefix="yiqikan-drop-", ignore_cleanup_errors=True) as tmp:
        app = released(tmp)[0]
        rig.HOST = app.host_dir
        app.args = []
        with (Path(app.config).parent / "app/portable_config/mpv.conf").open("a", encoding="utf8") as f:
            f.write("\nao=null\n")
        try:
            await check(app, tmp)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
