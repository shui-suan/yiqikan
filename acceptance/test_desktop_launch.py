"""Double-click and quick close on the real dual package, in an isolated directory."""
import asyncio
import ctypes
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

from test_desktop_dual import docked, pages, released, rig


async def from_shell(panel):
    """The CLI arguments and the initial WebView handshake can arrive in either order."""
    rig.HOST = panel.host_dir
    assert panel.settings.get("windows") == "dual" and panel.args
    try:
        await panel.start()
        player = await pages(panel)
        ids = []
        for view in (panel, player):
            await view.until("last.ready && !last.paused && last.pos>0 && last.item_id", 8)
            await view.js("""(() => {
                const handler = ({data:m}) => {
                    if (m.id !== 'startup-probe') return;
                    chrome.webview.removeEventListener('message', handler);
                    window.launchSnapshot=m.data?.snapshot || m.data;
                };
                chrome.webview.addEventListener('message', handler);
                chrome.webview.postMessage({id:'startup-probe',type:'hello',payload:{}});
            })()""")
            ids.append(await view.until("""window.launchSnapshot?.queue?.items?.length===1 &&
              launchSnapshot.queue.items[0].id===last.item_id &&
              launchSnapshot.current_id===last.item_id && last.item_id""", 5))
            assert await view.js("launchSnapshot.playback.ready && launchSnapshot.playback.has_video")
        assert ids[0] == ids[1] and panel.log().count("bridge connected") == 1
        await docked(panel, player, "right")
        print("通过 双击启动后两个窗口显示同一部影片，片单只有一项，共用一条连接")
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=10)


def early_close(template, tmp, delay):
    # Use a fresh profile for each timing. Touch only the panel belonging to our process.
    folder = Path(template.config).parent
    data = Path(tmp) / ("early-%s" % delay)
    app = folder / "Yiqikan.exe"
    config = folder / ("startup-%s.json" % delay)
    config.write_text(json.dumps(dict(template.settings, data=str(data))), encoding="utf-8")
    native = ctypes.WinDLL("kernel32", use_last_error=True)
    native.OpenProcess.restype = ctypes.c_void_p
    with subprocess.Popen([str(app), "--config", str(config)]) as proc:
        try:
            start = time.monotonic()
            log = data / "desktop.log"
            while time.monotonic() - start < 5:
                forms = [h for h in rig.windows() if rig.pid_of(h) == proc.pid
                         and rig.class_of(h).startswith("WindowsForms")]
                owners = {rig.u.GetWindow(h, 4) for h in forms}
                panel = next((h for h in forms if h in owners and rig.u.IsWindowVisible(h)), None)
                if panel and log.exists() and "mpv started" in log.read_text(encoding="utf-8-sig"):
                    break
                time.sleep(.01)
            else:
                raise AssertionError("面板或 mpv 未进入启动流程")
            time.sleep(delay / 1000)
            assert rig.u.PostMessageW(panel, 0x10, 0, 0)
            assert proc.wait(timeout=7) == 0
            text = log.read_text(encoding="utf-8-sig")
            assert "stop: " not in text and "mpv did not quit" not in text and "webview: " not in text, text
            pids = re.findall(r"mpv started, pid (\d+)", text)
            assert len(pids) == 1
            handle = native.OpenProcess(0x100000, False, int(pids[0]))
            if handle:
                handle = ctypes.c_void_p(handle)
                try:
                    assert native.WaitForSingleObject(handle, 1500) == 0, "mpv 未退出"
                finally:
                    native.CloseHandle(handle)
            print("通过 启动后约 %d ms 关闭面板，宿主和 mpv 正常退出" % delay)
        finally:
            if proc.poll() is None:
                proc.terminate()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yiqikan-launch-", ignore_cleanup_errors=True) as tmp:
        first, other = released(tmp)
        asyncio.run(from_shell(first))
        for delay in (0, 60, 250, 550):
            early_close(other, tmp, delay)
