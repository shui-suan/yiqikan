"""Panel restoration with the real WinForms/WebView2 host, without sending system input."""
import asyncio
import tempfile

from rig import App, client, u


async def check(app):
    await app.start()
    await app.until("window.demo && demo.state && demo.state.bridge", 30)

    async def mode(name, on, height=416):
        result = await app.js("demo.client.request('window.%s',{on:%s,height:%d})" %
                              (name, "true" if on else "false", height))
        await asyncio.sleep(.15)
        return result

    u.SetWindowPos(app.hwnd, None, 0, 0, 903, 619, 0x16)
    await asyncio.sleep(.3)
    normal = client(app.hwnd)[2:]
    await mode("wide", True)
    for height in (416, 700, 416):
        panel = await mode("compact", True, height)
        assert panel["compact"] and not panel["wide"]
        size = client(app.hwnd)[2:]
        for name in ("fullscreen", "wide", "pip"):
            result = await mode(name, True)
            assert result["compact"] and not result[name] and client(app.hwnd)[2:] == size, (name, result)
        state = await mode("compact", False)
        assert state["wide"] and client(app.hwnd)[2:] == normal, (state, normal, client(app.hwnd))
    print("通过  面板保持小窗，三次收放还原宽屏和用户尺寸", normal)

    await mode("wide", False)
    u.PostMessageW(app.hwnd, 0x0112, 0xF030, 0)  # maximize this test window only
    await app.until("demo.state.maximized", 5)
    maximized = client(app.hwnd)[2:]
    await mode("compact", True)
    assert not u.IsZoomed(app.hwnd)
    state = await mode("compact", False)
    assert state["maximized"] and u.IsZoomed(app.hwnd) and client(app.hwnd)[2:] == maximized
    u.PostMessageW(app.hwnd, 0x0112, 0xF120, 0)
    await app.until("!demo.state.maximized", 5)
    assert client(app.hwnd)[2:] == normal, (normal, client(app.hwnd))
    print("通过  从面板回到最大化，随后仍可还原原尺寸", maximized, normal)


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-compact-", ignore_cleanup_errors=True) as tmp:
        app = App(tmp)
        try:
            await check(app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
