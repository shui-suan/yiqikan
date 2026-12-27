"""Opt-in WebView2 smoke check using public videos, temporary configuration and no account."""
import asyncio
import sys
import tempfile

from test_desktop_url import BILI, click, fit, launch, open_url, released, wake_controls


async def check(panel, url, platform):
    panel.args = []
    try:
        app = await launch(panel)
        assert await open_url(panel, app, url, trusted=(url == BILI))
        await wake_controls(app)
        await app.until("!!document.querySelector('#yqk-btn-comments')?.offsetWidth", 5)
        assert await app.js("last.comments.platform") == platform
        assert await app.js("document.querySelector('#yqk-comments').hidden")
        before = await fit(app)
        await click(app, "#yqk-btn-comments")
        await app.until("!document.querySelector('#yqk-comments button').disabled", 15)
        length = await app.js("document.querySelectorAll('#yqk-comments li').length")
        assert length, await app.js("document.querySelector('#yqk-comments [role=status]').innerText")
        if await app.js("!!document.querySelector('#yqk-comments summary')"):
            await click(app, "#yqk-comments summary")
            await app.until("!!document.querySelector('#yqk-comments details[open] div p')?.innerText")
            print("通过", platform, "展开原站公开回复")
        if await app.js("!!document.querySelector('#yqk-comments [data-more]')?.offsetWidth"):
            await click(app, "#yqk-comments [data-more]")
            await app.until("document.querySelectorAll('#yqk-comments li').length > %d" % length, 15)
            print("通过", platform, "追加更多评论")
        assert await app.js("!document.querySelector('#yqk-comments ol img, #yqk-comments ol a')")
        assert before == await fit(app)
        await click(app, "#yqk-comments button[aria-label=关闭评论]")
        assert await app.js("document.querySelector('#yqk-comments').hidden")
        print("通过", platform, "读取公开评论", length, "条，画面位置保持不变", before)
    finally:
        if hasattr(panel, "hwnd"):
            await panel.close()


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-comments-", ignore_cleanup_errors=True) as tmp:
        a, b = released(tmp)
        await check(a, BILI, "B 站")
        await check(b, "https://www.acfun.cn/v/ac35457073", "AcFun")


if __name__ == "__main__":
    if "--online" not in sys.argv:
        raise SystemExit("加 --online 测试公开的 B 站和 AcFun 样例，会访问原站。")
    asyncio.run(main())
