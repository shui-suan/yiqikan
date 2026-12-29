"""Test14 首页及小窗，正式 WebView2 + mpv，测试数据和剪贴板事件均局限于临时窗口。"""
import asyncio
import ctypes
import ctypes.wintypes as w
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from test_desktop_room import ROOT, rig, action, click, fit, playhead, released


def bounds(app):
    r = w.RECT()
    assert rig.u.GetWindowRect(app.hwnd, ctypes.byref(r))
    return r.right, r.top, r.right - r.left, r.bottom - r.top


async def launch(app):
    await app.start()
    await app.until("!!document.querySelector('#yqk-header [data-act=drawer-room]')")
    await app.js("""
      window.q = s => document.querySelector(s);
      window.last = {};
      window.snapshots = 0;
      window.pasteInto = (el,text) => {
        const clipboardData = new DataTransfer();
        clipboardData.setData("text/plain",text);
        return el.dispatchEvent(new ClipboardEvent("paste",{bubbles:true,cancelable:true,clipboardData}));
      };
      chrome.webview.addEventListener('message', ({data:m}) => {
        if(m.type === 'playback.updated') last=m.payload;
        if(m.data?.url?.startsWith('data:image/jpeg;base64,')) snapshots++;
      });
    """)


async def drag(app, data, side, mask=1):
    """在测试用 WebView2 内投放，不接管桌面鼠标。"""
    async def dispatch(kind, x, y):
        await app.cdp.send("Input.dispatchDragEvent",
                           {"type": kind, "x": x, "y": y, "data": {**data, "dragOperationsMask": mask}},
                           session=app.session)
    await dispatch("dragEnter", 100, 160)
    await dispatch("dragOver", 100, 160)
    await app.until("!!q('#yqk-drop-zone.is-open')", 4)
    await asyncio.sleep(.22)
    x, y = await app.js("""(() => {
        const b=q('#yqk-drop-zone [data-drop-mode=%s]').getBoundingClientRect();
        return [b.x+b.width/2,b.y+b.height/2]
    })()""" % side)
    # 目标变化后的第一条消息只触发 dragenter，下一条才是 dragover。
    await dispatch("dragOver", x, y)
    await dispatch("dragOver", x, y)
    await app.until("!!q('.is-hot[data-drop-mode=%s]')" % side, 3)
    await dispatch("drop", x, y)
    await app.until("q('#yqk-drop-zone').hidden", 3)


async def close_before_restart(app):
    # The next test launch uses the same profile with a different CDP port.
    # The browser process may still own that profile after the host has exited.
    info = await app.cdp.send("SystemInfo.getProcessInfo", {})
    pid = next(row["id"] for row in info["processInfo"] if row["type"] == "browser")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    handle = kernel.OpenProcess(0x100000, False, int(pid))  # SYNCHRONIZE only
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        await app.close()
        assert kernel.WaitForSingleObject(w.HANDLE(handle), 5000) == 0, "旧测试窗口的 WebView2 仍未退出"
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


async def check(app, clip):
    await launch(app)
    await app.until("last.pos>1", 6)
    assert await app.js("last.ready && last.has_video && last.dur>=60")
    await playhead(app, 24)
    await action(app, "ctrl-toggle")
    await app.until("last.paused && last.pos>=23")
    await close_before_restart(app)
    app.args = []
    await launch(app)
    await app.until("!!q('#yqk-resume')", 6)
    await app.until("innerWidth===360 && !!q('#yqk-quick [data-act=drawer-url]')?.offsetWidth")
    idle = bounds(app)
    dpi = rig.u.GetDpiForWindow(w.HWND(app.hwnd)) / 96
    assert abs(idle[2] - 360 * dpi) <= 1 and idle[3] <= 700 * dpi + 1, idle
    await action(app, "win-pin")
    await app.until("q('[data-act=win-pin]').getAttribute('aria-pressed')==='true'")
    assert rig.u.GetWindowLongW(w.HWND(app.hwnd), -20) & 8
    await action(app, "win-pin")
    await app.until("q('[data-act=win-pin]').getAttribute('aria-pressed')==='false'")
    assert await app.js("q('#video-slot').hidden && q('#yqk-deck').hidden && !document.body.innerText.includes('\\\\')")
    assert await app.js("!pasteInto(document.body,'YQK4-lan local test') && q('#yqk-join-invite').value==='YQK4-lan local test'")
    assert await app.js("pasteInto(q('#yqk-join-nick'),'https://local.invalid/') && !q('#yqk-url-input')")
    await action(app, "drawer-close")
    assert await app.js("!pasteInto(document.body,'https://local.invalid/demo') && q('#yqk-url-input').value.endsWith('/demo')")
    assert bounds(app)[2] == idle[2]
    await action(app, "drawer-close")
    await action(app, "history-resume")
    await app.until("last.ready && !last.paused && last.pos>20 && last.pos<28", 6)
    await action(app, "ctrl-toggle")
    await app.until("last.paused")
    await app.until("innerWidth>650 && !!q('#yqk-side').offsetWidth")
    expanded = bounds(app)
    assert expanded[2] > idle[2] and expanded[:2] == idle[:2], (idle, expanded)
    print("通过  窄窗置顶、表单、开播左展、暂停保持，右上角与宽高", idle, expanded)
    print("通过  重启后显示续播，粘贴邀请和网址，输入框保留原生粘贴，从上次位置前约 2 秒继续")
    await action(app, "go-home")
    # The DOM can switch before the host finishes resizing the native window.
    await app.until("innerWidth===360 && !!q('.has-mini-video') && !q('.yqk-flip-ghost')")
    assert bounds(app)[:3] == idle[:3], bounds(app)
    x, y, r, b = await fit(app)
    assert app.shot().colors(x+4, y+4, r-x-8, b-y-8) > 6
    before = await app.js("last.pos")
    count = "document.querySelectorAll('#yqk-landing [data-act=pick-personal]').length"
    n = await app.js(count)
    await drag(app, {"items": [{"mimeType": "text/uri-list", "data": "https://test.example.invalid/a"}]}, "queue")
    await app.until(count + "===%d" % (n + 1), 5)
    other = Path(app.dir) / "副片.mkv"
    shutil.copyfile(clip, other)
    await drag(app, {"items": [], "files": [str(other)]}, "queue")
    await app.until(count + "===%d" % (n + 2), 5)
    assert await app.js("last.paused && !!q('.has-mini-video')")
    assert abs(await app.js("last.pos") - before) < .2
    await action(app, "go-player")
    await app.until("!q('.has-mini-video') && !q('.yqk-flip-ghost')")
    assert bounds(app) == expanded, bounds(app)
    await fit(app)
    print("通过  网址与本地文件入队不打断个人播放，收到有效转场截图", await app.js("snapshots"))
    await action(app, "ctrl-toggle")
    await app.until("!last.paused")
    rig.u.PostMessageW(app.hwnd, 0x0112, 0xF060, 0)  # SC_CLOSE
    await app.until("last.paused && innerWidth===360 && !q('.yqk-flip-ghost')", 5)
    print("通过  单窗口播放时点关闭会暂停并返回面板")
    await app.until("!!q('[data-act=toggle-history]')?.offsetWidth && !q('.yqk-flip-ghost')")
    await action(app, "toggle-history")
    await action(app, "history-clear")
    await app.until("!q('[data-act=toggle-history]')")
    await close_before_restart(app)
    await launch(app)
    assert await app.js("!q('#yqk-resume') && !q('[data-act=toggle-history]')")
    await drag(app, {"items": [], "files": [str(other)]}, "play")
    await app.until("last.ready && last.pos>0 && !q('#yqk-deck').hidden", 6)
    print("通过  播放中清除历史后重启不回写，拖入本地文件直接播放")
    await click(app, "#yqk-btn-volume")
    await app.until("last.muted && q('#yqk-btn-volume').getAttribute('aria-pressed')==='true'")
    await click(app, "#yqk-btn-volume")
    await app.until("!last.muted")
    print("通过  点击主音量按钮直接静音和取消静音")
    await playhead(app, 88)
    await app.until("last.ended", 7)
    await asyncio.sleep(1.6)
    assert await app.js("innerWidth>650 && !q('#yqk-deck').hidden && last.ended")
    print("通过  默认片尾停留大画面")
    await action(app, "drawer-settings")
    await click(app, "[data-act=pref-end][data-value=compact]")
    await app.until("localStorage.getItem('yqk.end')==='compact'")
    await action(app, "drawer-close")
    await playhead(app, 88)
    await app.until("!last.ended")
    if await app.js("last.paused"):
        await action(app, "ctrl-toggle")
    await app.until("last.ended && innerWidth===360 && !!q('.has-mini-video') && !q('.yqk-flip-ghost')", 8)
    await action(app, "go-player")
    await app.until("innerWidth>650 && !q('.yqk-flip-ghost')")
    await asyncio.sleep(1.5)
    assert bounds(app)[2] == expanded[2]
    print("通过  片尾自动缩回，手动展开末帧不反复收起")
    await action(app, "go-home")
    await app.until("innerWidth===360 && !q('.yqk-flip-ghost')")
    # 只移动测试窗口。面板放在左侧时，大窗须留在工作区内，收回后须回原位。
    work = w.RECT()
    assert rig.u.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
    assert rig.u.SetWindowPos(app.hwnd, None, work.left + 12, work.top + 12, 0, 0, 0x15)
    corner = bounds(app)
    await action(app, "go-player")
    await app.until("innerWidth>650 && !q('.yqk-flip-ghost')")
    right, top, width, height = bounds(app)
    assert right - width == work.left and right <= work.right and top >= work.top and top + height <= work.bottom
    await action(app, "go-home")
    await app.until("innerWidth===360 && !q('.yqk-flip-ghost')")
    assert bounds(app) == corner, (bounds(app), corner)
    print("通过  贴左边展开未越界，收回到原位", corner)


async def main():
    with tempfile.TemporaryDirectory(prefix="yiqikan-browse-", ignore_cleanup_errors=True) as tmp:
        if "--zip" in sys.argv:
            app = released(tmp)[0]
            rig.HOST = app.host_dir
        else:
            app = rig.App(tmp, name="浏览", ui=str(ROOT / "desktop/app"))
        # 旧 SyncCheck 的实际时长只有 59.933 秒，低于观看历史的 60 秒门槛。
        mpv = Path(app.config).parent / app.settings["mpv"]
        clip = Path(tmp) / "历史测试.mkv"
        subprocess.run([str(mpv), "--no-config", "--load-scripts=no", "--no-audio",
                        "--ovc=libx264", "--ovcopts=preset=ultrafast", "--of=matroska", "--o=" + str(clip),
                        "av://lavfi:testsrc=size=320x180:rate=10:duration=90"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        app.args = [str(clip)]
        try:
            await check(app, app.args[0])
        finally:
            if hasattr(app, "hwnd"):
                await app.close()


if __name__ == "__main__":
    asyncio.run(main())
