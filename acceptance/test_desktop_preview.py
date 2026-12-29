"""解压 YQK_RELEASES 的双窗口包，在随包测试片上验证悬停预览。仅向测试 WebView 发送输入。"""
import asyncio
from ctypes import wintypes
from pathlib import Path
import re
import shutil
import tempfile
import time

from test_desktop_dual import WAKE, action, drag, fit, pages, released, rig
from test_desktop_upgrade import call


async def move(player, x, y):
    await player.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y},
                          session=player.session)


async def check_region(player, point, *, cut):
    # 只查测试进程的原生视频区域。WebView 有图但上面盖着 mpv 时，DOM 检查也会通过。
    view = rig.u.GetParent(player.mpv_window())
    assert view and rig.pid_of(view) == player.proc.pid
    region = rig.g.CreateRectRgn(0, 0, 0, 0)
    assert region
    try:
        for _ in range(40):
            kind = rig.u.GetWindowRgn(view, region)
            hole = bool(kind) and not rig.g.PtInRegion(wintypes.HANDLE(region), *point)
            if hole == cut:
                return
            await asyncio.sleep(.04)
        raise AssertionError(("mpv 未给缩略图让位" if cut else "预览关闭后仍有空洞", point))
    finally:
        rig.g.DeleteObject(region)


async def hover(player, fraction):
    await player.js(WAKE)
    await player.until("!q('#yqk-shell').matches('.idle,.tucking') && !q('#yqk-seek').disabled", 3)
    await asyncio.sleep(.2)  # 等底栏滑到位
    x, y, target = await player.js("""(() => {
        const e = q('#yqk-seek'), r = e.getBoundingClientRect(), f = %s;
        return [r.left + 5.5 + (r.width - 11) * f, r.top + r.height / 2, Math.round(f * e.max)];
    })()""" % fraction)
    await move(player, x, y)
    await player.until("""(() => {
        const t = q('.yqk-seek-tip'), i = t?.querySelector('img');
        return t?.hasAttribute('data-video-hole') && i?.offsetWidth && i.complete && i.naturalWidth > 0;
    })()""", 7)
    # 只读解码后的缩略图像素，不截取屏幕或保存画面。
    label, contrast, fingerprint, point = await player.js("""(() => {
        const i = q('.yqk-seek-tip img'), r = i.getBoundingClientRect();
        const slot = q('#video-slot').getBoundingClientRect(), c = document.createElement('canvas');
        if (r.left < -1 || r.right > innerWidth + 1 || r.top < 0 || r.bottom > q('#yqk-seek').getBoundingClientRect().top)
            throw Error('缩略图越界或挡住进度条');
        c.width = i.naturalWidth; c.height = i.naturalHeight;
        const ctx = c.getContext('2d');
        ctx.drawImage(i, 0, 0);
        const data = ctx.getImageData(0, 0, c.width, c.height).data;
        let min = 255, max = 0, hash = 2166136261;
        for (let j = 0; j < data.length; j += 4) {
            const v = data[j] + data[j+1] + data[j+2];
            min = Math.min(min, v); max = Math.max(max, v);
            hash = Math.imul(hash ^ v, 16777619);
        }
        const p = [r.left + r.width / 2 - slot.left, r.top + r.height / 3 - slot.top];
        return [q('.yqk-seek-tip').innerText, max - min, hash, p.map(n => Math.round(n * devicePixelRatio))];
    })()""")
    match = re.search(r"(\d+):(\d\d)", label)
    assert match and abs(int(match[1]) * 60 + int(match[2]) - target) <= 1, (label, target)
    assert contrast > 80, ("测试片预览为空白", contrast)
    # 后排的胶片通常在银幕外，只有相交点才由原生视频窗口开孔。
    if not await player.js("q('#yqk-shell').classList.contains('hall-room')") or await inside_video(player, point):
        await check_region(player, point, cut=True)
    return fingerprint, point


async def inside_video(player, point):
    return await player.js("""(() => {
        const [x,y] = [%d,%d], r = q('#video-slot').getBoundingClientRect();
        return x >= 0 && y >= 0 && x < r.width*devicePixelRatio && y < r.height*devicePixelRatio;
    })()""" % tuple(point))


async def cleared(player, point):
    hidden = "!q('.yqk-seek-tip')?.offsetWidth"
    await player.until(hidden, 2)
    if not await player.js("q('#yqk-shell').classList.contains('hall-room')") or await inside_video(player, point):
        await check_region(player, point, cut=False)
    await asyncio.sleep(.4)
    assert await player.js(hidden), "迟到的缩略图重新出现"


async def exercise(panel):
    player = await pages(panel)
    await player.until("last.ready && !last.paused && last.pos > 0 && last.item_id", 9)
    await fit(player)
    start = time.monotonic()
    pos = await player.js("last.pos")
    first, point = await hover(player, .75)
    await player.until("!last.paused && last.pos > %s" % (pos + .3), 4)
    delta = await player.js("last.pos") - pos
    assert delta <= time.monotonic() - start + 1.25, ("预览改变了播放位置", delta)
    await move(player, 10, 100)
    await cleared(player, point)
    print("通过  播放时悬停显示测试片画面，正常走时，移出后恢复视频区域")

    await call(panel, "control.pause")
    await player.until("last.paused && last.ready", 4)
    await asyncio.sleep(.2)
    pos = await player.js("last.pos")
    await action(player, "ctrl-fullscreen")
    await player.until("hostState.fullscreen", 4)
    await fit(player)
    second, point = await hover(player, .21)
    assert first != second, "不同时间的缩略图相同"
    await move(player, 10, 100)
    await cleared(player, point)
    await action(player, "ctrl-fullscreen")
    await player.until("hostState.fullscreen === false", 4)
    await fit(player)
    _, point = await hover(player, .52)
    assert await player.js("last.ready && last.paused && Math.abs(last.pos - %s) < .15" % pos)
    print("通过  全屏预览不同位置的实际画面，暂停状态和进度保持不变")

    other = Path(panel.args[0]).with_name("另一部 测试片.mkv")
    shutil.copyfile(panel.args[0], other)
    await player.js("window.previousItem = last.item_id")
    await drag(panel, {"items": [], "files": [str(other)]}, "play")      # 网页不能用路径打开本机视频，照真人那样拖进来
    await player.until("last.ready && last.item_id && last.item_id !== previousItem", 8)
    await cleared(player, point)
    print("通过  悬停中切片后清除旧预览")


async def run(panel):
    rig.HOST = panel.host_dir
    assert panel.settings.get("windows") == "dual" and panel.args
    try:
        await panel.start()
        await exercise(panel)
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-preview-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[0]))
