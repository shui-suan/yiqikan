"""在正式包的 WebView2 中重放网页封面拖放，所有片单、媒体和域名授权均在临时目录。"""
import asyncio
import json
import tempfile
from pathlib import Path

from test_desktop_browse import action, drag, fit, launch, released, rig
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


async def check(app, tmp):
    await launch(app)
    await app.js("""window.queueItems = [];
        chrome.webview.addEventListener("message", ({data:m}) => {
            if (m.type === "queue.updated") queueItems = m.payload.items;
        })""")
    cover = Path(tmp) / "封面.jpg"
    cover.write_bytes(b"unused thumbnail")
    img = "https://i0.hdslb.com/bfs/archive/example.jpg@672w_378h_1c_!web-home-common-cover"
    markup = '<img src="%s" onload="window.ran=true">' % img
    # 首页推荐卡在 Edge 中的 HTML 只有 img。视频页在 URI 列表里，且同时有 Files。
    await drag(app, card(cover, "# comment\r\n" + BILI + "?p=2&spm_id_from=test", markup), "queue")
    await app.until("queueItems.length===1")
    await saved(app, 0, BILI + "?p=2")
    assert await app.js("innerWidth===360 && q('#video-slot').hidden")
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

    media = Path(app.config).parent / "media/SyncCheck.mkv"
    with service(tmp, media, None) as (base, hits):
        await drag(app, card(cover, plain=base + SIGNED), "play")
        await app.until("!!q('[data-act=trust-confirm]')", 5)
        assert not hits
        await action(app, "trust-confirm")
        await app.until("last.ready && last.pos>0.3 && last.dur>20 && !last.paused", 10)
        await fit(app)
        assert hits and set(hits) == {SIGNED}
        await app.until("queueItems.length===5")
        await saved(app, 4, base + SIGNED)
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
