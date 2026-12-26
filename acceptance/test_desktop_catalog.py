"""An unpublished static feed in the dual WebView2 app, over real local HTTPS.

Only the temporary copy of catalog.py is pointed at the loopback site, with an
isolated TLS context restricted to its certificate. Nothing is put in the system
certificate store and the packaged product has no test URL or extra CA setting.
"""
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

from test_desktop_market import (ROOT, BREAK, STYLE, action, button, change, open_market,
                                 pages, ready, released, rig, tap, turn)
from test_desktop_browse import drag

sys.path.insert(0, str(ROOT / "tests"))
from test_market_transport import ENDPOINT, serve_tls, schema

EXAMPLE = '[data-market-id="example.break"]'


def target_fixture(panel, url, cert, tmp):
    module = Path(panel.config).parent / "app/portable_config/scripts/yiqikan/yqk/market/catalog.py"
    assert url.startswith("https://127.0.0.1:") and module.resolve().is_relative_to(Path(tmp).resolve())
    old = module.read_text(encoding="utf8")
    endpoint = "https://raw.githubusercontent.com" + ENDPOINT
    assert old.count(endpoint) == 1 and old.count("build_opener(FixedOrigin())") == 1
    source = old.replace(endpoint, url).replace(
        "build_opener(FixedOrigin())",
        "build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=%r)), FixedOrigin())" % cert)
    module.write_text(source + "\nimport ssl\nfrom urllib.request import HTTPSHandler, ProxyHandler\n", encoding="utf8")


def serve(server, releases):
    raw = schema.build_index(releases)
    server.response = 200, raw, (("Content-Length", len(raw)),)


async def fetch(panel):
    await button(panel, "refresh")
    await panel.until("!q('[data-mk=refresh]').disabled", 9)
    msg = await panel.js("q('.mk-status')?.textContent")
    assert msg and "索引已刷新" in msg, msg


async def online(panel, server):
    player = await pages(panel)
    # Do not visit any public platform or share the filename with the feed.
    movie = Path(panel.config).parent / "media/SyncCheck.mkv"
    await drag(panel, {"items": [], "files": [str(movie)]}, "play")
    await player.until("last.ready && last.pos>0 && !last.paused", 12)
    await open_market(panel, "appearance")
    await ready(panel, STYLE)
    await turn(panel, "features")
    assert await panel.js("!q('" + EXAMPLE + "')")
    assert not server.requests, "Opening the catalog must be offline"
    first = json.loads((ROOT / "market/templates/break.yqk.json").read_bytes())
    second = dict(first, version="1.1.0", changes="支持每 45 分钟提醒", defaults={"minutes": 45})
    serve(server, [first])
    server.gate = threading.Event()
    await button(panel, "refresh")
    deadline = time.monotonic() + 4
    while not server.requests and time.monotonic() < deadline:
        await asyncio.sleep(.02)
    assert server.requests, await panel.js("q('.mk-status')?.textContent")
    try:
        started = time.monotonic()
        startpos = await player.js("last.pos")
        await tap(panel, BREAK + " [data-mk=quick]")
        await tap(panel, BREAK + " .mk-view")
        await change(panel, "[name=minutes]", 37, "input")
        elapsed = time.monotonic() - started
        await player.until("last.pos>%s && !last.paused" % startpos, 1.5)
        assert await panel.js("q('[data-mk=refresh]').disabled"), "local requests waited for network"
    finally:
        server.gate.set()
    await panel.until("!q('[data-mk=refresh]').disabled", 6)
    assert await panel.js("!q('.mk-error') && q('[name=minutes]').value==='37' && !q('[data-mk=save]').disabled")
    await button(panel, "save")
    await button(panel, "back")
    await ready(panel, EXAMPLE)
    print("通过  目录传输等待期间播放继续，本地安装、打开和修改共 %.0fms，目录更新后草稿仍可保存" % (1000 * elapsed))
    await tap(panel, EXAMPLE + " .mk-view")
    await button(panel, "install")
    await change(panel, "[name=minutes]", 41, "input")
    await button(panel, "save")
    await button(panel, "back")
    serve(server, [first, second])
    await fetch(panel)
    await tap(panel, EXAMPLE + " .mk-view")
    await button(panel, "latest")
    await button(panel, "update")
    await ready(panel, "[data-mk=rollback]")
    assert await panel.js("q('.mk-release').value==='1.1.0' && q('[name=minutes]').value==='41'")
    await button(panel, "rollback")
    await button(panel, "confirm-rollback")
    assert await panel.js("q('.mk-release').value==='1.0.0' && q('[name=minutes]').value==='41'")
    print("通过  新插件来自本机 HTTPS 索引，更新、回退都保存了自定义时长")
    await button(panel, "back")
    server.response = 503, b"", (("Content-Length", 0),)
    await button(panel, "refresh")
    await panel.until("q('.mk-error')?.innerText.includes('仍可使用本机市场')", 6)
    await action(panel, "drawer-close")
    await open_market(panel)
    await ready(panel, EXAMPLE)
    await tap(panel, EXAMPLE + " .mk-view")
    await ready(panel, "[data-mk=latest]")
    assert len(server.requests) == 3, server.requests
    for path, headers in server.requests:
        assert path == ENDPOINT and not {"cookie", "authorization", "referer", "content-length"} & {k.lower() for k in headers}
        assert "SyncCheck" not in str(headers) and "127.0.0.1" in headers["Host"]
    print("通过  503 时保留缓存，重开目录不联网，三次请求都只含固定索引路径和通用头")


async def run(panel, tmp):
    rig.HOST = panel.host_dir
    panel.settings["windows"] = "dual"
    panel.args = []
    with ExitStack() as stack:
        server, url, cert = serve_tls(stack.callback)
        target_fixture(panel, url, cert, tmp)
        await panel.start()
        try:
            await online(panel, server)
        finally:
            await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-market-feed-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1], tmp))
