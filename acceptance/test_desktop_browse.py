"""Test10 首页及小窗，正式 WebView2 + mpv，测试数据和剪贴板事件均局限于临时窗口。"""
import asyncio
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from test_desktop_room import ROOT, rig, action, fit, playhead, released


async def launch(app):
    await app.start()
    await app.until("!!document.querySelector('#yqk-header [data-act=drawer-create]')")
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


async def drag(app, data, side):
    """在测试用 WebView2 内投放，不接管桌面鼠标。"""
    async def dispatch(kind, x, y):
        await app.cdp.send("Input.dispatchDragEvent",
                           {"type": kind, "x": x, "y": y, "data": {**data, "dragOperationsMask": 1}},
                           session=app.session)
    await dispatch("dragEnter", 100, 160)
    await dispatch("dragOver", 100, 160)
    await app.until("!!q('#yqk-drop-zone.is-open')", 4)
    x, y = await app.js("""(() => {
        const b=q('#yqk-drop-zone').getBoundingClientRect();
        return [b.x+b.width*%s,b.y+b.height/2]
    })()""" % (0.85 if side == "queue" else 0.15))
    # 目标变化后的第一条消息只触发 dragenter，下一条才是 dragover。
    await dispatch("dragOver", x, y)
    await dispatch("dragOver", x, y)
    await app.until("!!q('.is-hot[data-drop-mode=%s]')" % side, 3)
    await dispatch("drop", x, y)
    await app.until("q('#yqk-drop-zone').hidden", 3)


async def check(app, clip):
    await launch(app)
    await app.until("last.pos>1", 6)
    assert await app.js("last.ready && last.has_video && last.dur>=60")
    await playhead(app, 24)
    await action(app, "ctrl-toggle")
    await app.until("last.paused && last.pos>=23")
    await app.close()
    app.args = []
    await launch(app)
    await app.until("!!q('#yqk-resume')", 6)
    assert await app.js("q('#video-slot').hidden && q('#yqk-deck').hidden && !document.body.innerText.includes('\\\\')")
    assert await app.js("!pasteInto(document.body,'YQK4-lan local test') && q('#yqk-join-invite').value==='YQK4-lan local test'")
    assert await app.js("pasteInto(q('#yqk-join-nick'),'https://local.invalid/') && !q('#yqk-url-input')")
    await action(app, "drawer-close")
    assert await app.js("!pasteInto(document.body,'https://local.invalid/demo') && q('#yqk-url-input').value.endsWith('/demo')")
    await action(app, "drawer-close")
    await action(app, "history-resume")
    await app.until("last.ready && !last.paused && last.pos>20 && last.pos<28", 6)
    await action(app, "ctrl-toggle")
    await app.until("last.paused")
    print("通过  重启后显示续播，粘贴邀请和网址，输入框保留原生粘贴，从上次位置前约 2 秒继续")
    await action(app, "go-home")
    await app.until("!!q('.has-mini-video') && !q('.yqk-flip-ghost')")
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
    await fit(app)
    print("通过  网址与本地文件入队不打断个人播放，收到有效转场截图", await app.js("snapshots"))
    await action(app, "go-home")
    await app.until("!!q('[data-act=toggle-history]')?.offsetWidth && !q('.yqk-flip-ghost')")
    await action(app, "toggle-history")
    await action(app, "history-clear")
    await app.until("!q('[data-act=toggle-history]')")
    await app.close()
    await launch(app)
    assert await app.js("!q('#yqk-resume') && !q('[data-act=toggle-history]')")
    await drag(app, {"items": [], "files": [str(other)]}, "play")
    await app.until("last.ready && last.pos>0 && !q('#yqk-deck').hidden", 6)
    print("通过  播放中清除历史后重启不回写，拖入本地文件直接播放")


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
