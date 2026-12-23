"""正式桌面页面 + WebView2 + 真实 mpv。仅在临时目录读写测试配置和片单。"""
import asyncio
import ctypes
import ctypes.wintypes as w
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "host" / "tests"))
if os.getenv("YQK_SOURCE"):
    os.environ.setdefault("YQK_SRC", os.environ["YQK_SOURCE"])
import rig  # noqa: E402


async def click(app, selector):
    """点页面上的按钮。上下栏自动收起时先动一下鼠标，跟真人操作一样。"""
    ok = await app.js("""(() => {
        if (document.querySelector('#yqk-shell.cinema:is(.idle,.tucking)'))
            chrome.webview.dispatchEvent(new MessageEvent('message',
                {data: {event: true, type: 'window.pointer', payload: {active: true}}}));
        const e = [...document.querySelectorAll('%s')].find(n => n.offsetWidth && !n.disabled);
        if (!e) return false;
        e.click();
        return true;
    })()""" % selector)
    assert ok, selector


async def pick(app, selector, file=None):
    """只向本次启动进程的文件对话框发送消息，不占用系统鼠标、键盘或剪贴板。"""
    await click(app, selector)
    for _ in range(50):
        await asyncio.sleep(.08)
        dialog = next((h for h in rig.windows() if rig.pid_of(h) == app.proc.pid
                       and rig.class_of(h) == "#32770" and rig.u.IsWindowVisible(h)), None)
        if not dialog:
            continue
        edit = next((h for h in rig.windows(dialog) if rig.class_of(h) == "Edit"
                     and rig.u.GetDlgCtrlID(w.HWND(h)) == 1148), None)
        if not edit:
            continue
        if file:
            # WM_SETTEXT takes a pointer-sized LPARAM. Keep the UTF-16 buffer
            # alive until the synchronous send to this test process returns.
            text = ctypes.create_unicode_buffer(str(file))
            assert rig.u.SendMessageW(w.HWND(edit), 0x000C, 0, ctypes.addressof(text))
        rig.u.PostMessageW(dialog, 0x111, 1 if file else 2, 0)
        for _ in range(30):
            await asyncio.sleep(.08)
            if not rig.u.IsWindowVisible(dialog):
                return
        break
    raise AssertionError("没有完成本进程的文件选择")


async def fit(app):
    """比较宿主客户区内的真实 mpv 窗口和网页占位区域，按设备像素计算。"""
    real = rect = None
    for _ in range(40):
        await asyncio.sleep(.08)
        if await app.js("document.querySelector('#yqk-side').getAnimations().some(a => a.playState==='running')"):
            continue
        rect = await app.js("""(() => {
          const r = document.getElementById('video-slot').getBoundingClientRect();
          return [r.left,r.top,r.right,r.bottom].map(x => Math.round(x*devicePixelRatio))
        })()""")
        surface = app.mpv_window()
        if surface and rig.u.IsWindowVisible(surface):
            ox, oy, *_ = rig.client(app.hwnd)
            x, y, w, h = rig.client(surface)
            real = [x - ox, y - oy, x - ox + w, y - oy + h]
            if w > 1 and h > 1 and max(abs(a - b) for a, b in zip(real, rect)) <= 1:
                return real
    raise AssertionError("播放器位置和视频区域不一致：播放器 %s，网页 %s" % (real, rect))


async def run(app, scale):
    await app.start()
    await app.until("document.querySelector('#yqk-seek')?.max > 30")
    await app.until("Number(document.querySelector('#yqk-seek').value) >= 1")
    assert not await app.js("Boolean(window.YqkMockClient)")
    assert not await app.js(r"/SyncCheck\.mkv|[A-Za-z]:\\/.test(document.body.innerText)")
    assert float(await app.js("devicePixelRatio")) == scale
    initial = await fit(app)
    l, t, r, b = initial
    assert app.shot().colors(l + 5, t + 5, r - l - 10, b - t - 10) > 6
    print("通过  正式页启动、隐藏文件名、真实画面位置和内容", scale, initial)
    if scale != 1:
        return

    async def act(name):
        await click(app, "[data-act=" + name + "]")

    await act("ctrl-toggle")
    # 用真实本机桥的播放推送判断暂停，测试页不伪造响应。
    await app.js("""window.observed = [];
      chrome.webview.addEventListener('message', ({data:m}) => {
        if(m.event && m.type === 'playback.updated') observed.push(m.payload);
      })""")
    await app.until("observed.at(-1)?.paused", 5)
    await app.js("""(() => {
      const el = document.querySelector('#yqk-seek');
      el.value=24; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change'));
    })()""")
    await app.until("Math.abs(observed.at(-1)?.pos - 24) < 0.25", 5)
    await app.until("Math.abs(Number(document.querySelector('#yqk-seek').value) - 24) <= 1")
    print("通过  点击暂停，进度条跳到 24 秒", await app.js("observed.at(-1).pos"))

    local = Path(app.config).parent / "私人字幕测试.srt"
    local.write_text("1\n00:00:01,000 --> 00:00:55,000\nSubtitle picker\n", encoding="utf-8-sig")
    await app.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'j'}))")
    choose = "#subtitle-list [data-action=subtitle-open]"
    await app.until("!!document.querySelector('%s')" % choose)
    await pick(app, choose)
    await app.until("!document.querySelector('#subtitle-list').hasAttribute('aria-busy')")
    await pick(app, choose, local)
    await app.until("!!document.querySelector('#subtitle-list [data-track]')")
    assert await app.js("!document.body.innerText.includes('私人字幕测试')")
    for value in (False, True):
        await app.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'v'}))")
        await app.until("document.querySelector('#subtitle-list [data-action=subtitle-toggle]')" +
                        "?.getAttribute('aria-pressed')==='%s'" % str(value).lower())
    await click(app, "#yqk-tools [data-action=close]")
    assert await app.js("observed.at(-1).paused && Math.abs(observed.at(-1).pos - 24)<0.25")
    print("通过  J 选字幕、取消、系统文件框加载本地字幕、V 显隐，播放位置不变")

    await act("toggle-fold")
    expanded = await fit(app)
    assert expanded[2] > initial[2]
    await act("toggle-fold")
    assert await fit(app) == initial
    await act("ctrl-fullscreen")
    await app.until("document.querySelector('[data-act=ctrl-fullscreen]').title.includes('退出')")
    await fit(app)
    await act("ctrl-fullscreen")
    assert await fit(app) == initial
    print("通过  收放侧栏、进出全屏、还原画面")

    await act("drawer-open")
    await act("drawer-url")
    await app.js("""document.querySelector('#yqk-drawer input').value = 'https://test.example.invalid/movie';
        document.querySelector('#yqk-drawer [data-act=url-queue]').click()""")
    await app.until("document.querySelectorAll('#yqk-side [data-act=pick-personal]').length===2")
    await app.js("document.querySelectorAll('#yqk-side [data-act=pick-personal]')[1].click()")
    await app.until("!!document.querySelector('#yqk-drawer [data-act=trust-cancel]')")
    assert await app.js("document.querySelector('#yqk-drawer').innerText.includes('test.example.invalid')")
    await act("trust-cancel")
    await app.until("document.querySelector('#yqk-drawer').hidden")
    await fit(app)
    assert await app.js("observed.at(-1).paused && Math.abs(observed.at(-1).pos - 24)<0.25")
    print("通过  静默入队、陌生网站提示、取消后原片仍暂停在 24 秒")

    await act("go-home")
    await app.until("!!document.querySelector('.has-mini-video') && !document.querySelector('.yqk-flip-ghost') && innerWidth===360")
    mini = await fit(app)
    assert mini[2] - mini[0] == 176 and mini[3] - mini[1] == 99, mini
    assert await app.js("observed.at(-1).paused && Math.abs(observed.at(-1).pos - 24)<0.25")
    await act("go-player")
    await app.until("!document.querySelector('.has-mini-video')")
    await fit(app)
    if await app.js("document.getElementById('yqk-shell').classList.contains('folded')"):
        await act("toggle-fold")
    await act("drawer-plugins")
    await click(app, '[data-tab="builtin"]')
    await click(app, '[data-act=toggle-plugin][data-id=sync]')
    await app.until("document.querySelector('[data-act=toggle-plugin][data-id=sync]')?.getAttribute('aria-pressed')==='false'")
    await act("drawer-close")
    await act("pick-personal")
    await app.until("observed.at(-1).paused === false && observed.at(-1).pos < 10 && !observed.at(-1).loading")
    await fit(app)
    print("通过  选片小窗保留进度、恢复播放器、关闭同步后从个人片单重播")

    local = Path(app.dir) / "本地测试 副片.mkv"
    shutil.copyfile(rig.CHECK_VIDEO, local)
    await act("drawer-open")
    queue_button = "#yqk-drawer [data-act=pick-file-queue]"
    count = "document.querySelectorAll('#yqk-side [data-act=pick-personal]').length"
    await pick(app, queue_button)
    assert await app.js(count) == 2
    await pick(app, queue_button, local)
    await app.until(count + "===3")
    # Once playback starts the played/unplayed groups can reorder. Follow the
    # exact queue ID rather than the third rendered child of a group.
    await app.js("""window.newItem = document.querySelector('#yqk-side [data-orig-idx="2"]').dataset.rowId;
      window.pickedItem = () => Array.from(document.querySelectorAll('#yqk-side .yqk-row'))
        .find(r => r.dataset.rowId === newItem);""")
    assert await app.js("newItem && !!pickedItem() && !pickedItem().classList.contains('chosen')")
    await act("drawer-open")
    await pick(app, "#yqk-drawer [data-act=pick-file-play]", local)
    await app.until("pickedItem()?.classList.contains('chosen')")
    await fit(app)
    assert not await app.js("document.body.innerText.includes('本地测试')")
    print("通过  系统文件选择框取消、只加入、立即播放、隐藏副片文件名")


async def main():
    with tempfile.TemporaryDirectory(prefix="yiqikan-ui-", ignore_cleanup_errors=True) as tmp:
        # 用副本运行，避免占用窗口开发者的构建输出。
        shutil.copytree(rig.host_bin(), Path(tmp) / "bin")
        rig.HOST = tmp
        for n, scale in enumerate((1, 1.25, 1.5)):
            app = rig.App(tmp, name="独立验收" + str(n), ui=str(ROOT / "desktop" / "app"),
                          conf="auto_connect = no\nfilename_privacy = hash\n", args=[rig.CHECK_VIDEO], scale=scale)
            try:
                await run(app, scale)
            finally:
                if hasattr(app, "hwnd"):
                    await app.close()
                elif hasattr(app, "proc") and app.proc.poll() is None:
                    app.proc.terminate()
            assert app.proc.returncode == 0, app.proc.returncode


if __name__ == "__main__":
    asyncio.run(main())
