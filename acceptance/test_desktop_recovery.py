"""Exercise recovery in a disposable package, without touching installed processes."""
import asyncio
import ctypes as c
import json
import sys
from pathlib import Path
import tempfile

from measure_desktop import counters
from test_desktop_dual import click, docked, pages, released, rig


def runtime(panel):
    instances = json.loads((Path(panel.data) / "runtime.json").read_text(encoding="utf-8"))["instances"]
    assert len(instances) == 1, "unexpected duplicate bridge registration"
    return instances[0]["pid"], instances[0]["mpv_pid"]


def simulate_failure(panel):
    """Only address a newly launched direct descendant in our own extracted package."""
    pid, mpv = runtime(panel)
    table = counters(panel.proc.pid)
    assert table[pid][0].lower() == "pythonw.exe" and table[mpv][0].lower() == "mpv.exe"
    expected = (Path(panel.config).resolve().parent / "app/python/pythonw.exe").resolve(strict=True)
    native = c.WinDLL("kernel32", use_last_error=True)
    native.OpenProcess.restype = c.c_void_p
    proc = c.c_void_p(native.OpenProcess(0x101001, False, pid))
    if not proc:
        raise c.WinError(c.get_last_error())
    try:
        path = c.create_unicode_buffer(32768)
        size = c.c_ulong(len(path))
        if (not native.QueryFullProcessImageNameW(proc, 0, path, c.byref(size))
                or Path(path.value).resolve(strict=True) != expected):
            raise RuntimeError("refusing to interrupt a non-test process")
        if not native.TerminateProcess(proc, 71) or native.WaitForSingleObject(proc, 2000) != 0:
            raise RuntimeError("test companion did not exit")
    finally:
        native.CloseHandle(proc)
    return pid, mpv


async def recover(panel):
    rig.HOST = panel.host_dir
    assert panel.settings.get("windows") == "dual" and panel.args
    try:
        await panel.start()
        player = await pages(panel)
        await docked(panel, player, "right")
        item = await player.until("last.ready && !last.paused && last.pos>.1 && last.item_id", 8)
        await player.js("""window.onlineChanges=[];
            chrome.webview.addEventListener('message', ({data:m})=>{
                if(m.type==='window.state' && onlineChanges.at(-1)!==m.payload.bridge)
                    onlineChanges.push(m.payload.bridge);
            })""")
        for paused in (False, True):
            if paused:
                await click(panel, "#yqk-mini-toggle")
                await player.until("last.ready && last.paused", 4)
            pos = await player.js("last.pos")
            await player.js("onlineChanges=[];last={}")
            before, mpv = simulate_failure(panel)
            await player.until("onlineChanges.includes(false)", 4)
            await player.until("onlineChanges.at(-1)===true", 10)
            after, current = runtime(panel)
            assert before != after and mpv == current
            await player.until("last.ready && last.item_id", 5)
            assert await player.js("last.item_id") == item
            assert await player.js("last.paused") == paused
            here = await player.js("last.pos")
            if paused:
                assert abs(here-pos) < .35, (pos, here)
            else:
                assert here > pos, (pos, here)
            assert await player.js("onlineChanges.filter(x=>!x).length") == 1
            await panel.until("q('#yqk-mini-toggle')?.offsetWidth", 5)
            await docked(panel, player, "right")
            print("通过 本机控制进程异常退出后自动重连，mpv、条目和%s状态保留" % ("暂停" if paused else "播放"))
        await click(panel, "#yqk-mini-toggle")
        await player.until("last.ready && !last.paused", 5)
        assert panel.log().count("bridge connected") == 3
        print("通过 重连后面板播控仍能操作放映窗，每次仅建立一条连接")
        if "--limit" in sys.argv:
            for back in (True, False):
                await player.js("onlineChanges=[]")
                simulate_failure(panel)
                await player.until("onlineChanges.includes(false)", 4)
                if back:
                    await player.until("onlineChanges.at(-1)===true", 10)
                    assert panel.log().count("bridge connected") == 4
                else:
                    await asyncio.sleep(5)
                    assert not await player.js("onlineChanges.at(-1)")
                    survivors = [v[0].lower() for v in counters(panel.proc.pid).values()]
                    assert "mpv.exe" in survivors and "pythonw.exe" not in survivors
                    print("通过 两分钟内只自动重启三次，第四次不循环启动")
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yiqikan-recovery-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(recover(released(tmp)[0]))
