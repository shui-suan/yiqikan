"""Smoke-test the packaged marketplace with real mpv, Python and both WebViews.
No network, desktop input injection, clipboard, personal profile or mutable source directory.
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile

from test_desktop_dual import pages
from test_desktop_room import released, action, click, rig
from test_desktop_browse import drag
from test_desktop_upgrade import call

ROOT = Path(__file__).resolve().parents[1]
BREAK = '[data-market-id="yiqikan.break"]'
STYLE = '[data-market-id="yiqikan.danmaku"]'
# 市场里有几位形象从仓库的索引里数，上新时不用来改这里。
AVATARS = len({r["manifest"]["id"] for r in json.loads((ROOT / "market/index.v3.json").read_text(encoding="utf-8"))["releases"]
               if r["manifest"]["kind"] == "avatar"})


async def snap(page, name):
    dest = os.environ.get("YQK_SHOTS")
    if dest:
        await asyncio.sleep(.3)
        # Capture this HWND only. CDP can return an unpainted transparent tile
        # when the WebView compositor is still committing the opening transition.
        page.shot().save(Path(dest) / ("market-" + name + ".png"))


async def ready(page, selector):
    await page.until("!!q(%s)?.offsetWidth && !q('.yqk-market[aria-busy]')" % json.dumps(selector), 6)


async def tap(page, selector):
    await ready(page, selector)
    await click(page, selector)
    await page.until("!q('.yqk-market[aria-busy]')", 8)


PUT = ":is([data-mk=install],[data-mk=activate])"        # 新后端看完说明点一次就用上，旧后端先装


async def button(page, name):
    await tap(page, PUT if name == "install" else "[data-mk=" + name + "]")


async def change(page, selector, value, event="change"):
    await page.js("""(()=>{const el=q(%s);el.value=%s;el.dispatchEvent(new Event('%s',{bubbles:true}))})()"""
                  % (json.dumps(selector), json.dumps(value), event))
    await page.until("!q('.yqk-market[aria-busy]')", 6)


async def file_input(page, path):
    dom = await page.cdp.send("DOM.getDocument", {}, session=page.session)
    item = await page.cdp.send("DOM.querySelector",
                               {"nodeId": dom["root"]["nodeId"], "selector": ".yqk-market input[type=file]"},
                               session=page.session)
    await page.cdp.send("DOM.setFileInputFiles", {"nodeId": item["nodeId"], "files": [str(path)]},
                        session=page.session)


async def drop_package(page, *paths):
    x, y = await page.js("""(()=>{const b=q('.mk-content').getBoundingClientRect();
                           return [b.x + b.width / 2, b.y + b.height / 2]})()""")
    for kind in ("dragEnter", "dragOver", "dragOver", "drop"):
        await page.cdp.send("Input.dispatchDragEvent",
                            {"type": kind, "x": x, "y": y,
                             "data": {"items": [], "files": [str(f) for f in paths], "dragOperationsMask": 1}},
                            session=page.session)
        if kind == "dragOver":
            await page.until("!!q('.yqk-market.is-importing') && !q('#yqk-drop-zone.is-open')", 3)
    await page.until("!q('.yqk-market.is-importing') && !q('.yqk-market[aria-busy]')", 6)


async def key(page, name, vk, modifiers=0):
    for kind in ("rawKeyDown", "keyUp"):
        await page.cdp.send("Input.dispatchKeyEvent", {"type": kind, "key": name,
                            "modifiers": modifiers, "windowsVirtualKeyCode": vk}, session=page.session)


async def turn(page, view):
    """外观 appearance、形象 avatars、功能 features 三页。"""
    await tap(page, '[data-tab="' + view + '"]')
    await ready(page, '[data-tab="' + view + '"][aria-pressed="true"]')
    await ready(page, ".mk-shelf")


async def open_market(page, view=None):
    await page.until("Array.from(document.querySelectorAll('[data-act=drawer-plugins]')).some(e=>e.offsetWidth)", 6)
    await action(page, "drawer-plugins")
    await ready(page, ".mk-content :is(.mk-card,.mk-tile,.mk-row)")
    if view:
        await turn(page, view)
    assert await page.js("!q('.mk-error') && q('.mk-content').clientWidth >= q('.mk-content').scrollWidth")
    assert await page.js("q('.mk-filters').scrollWidth <= q('.mk-filters').clientWidth")


async def first(panel):
    player = await pages(panel)
    await open_market(panel)
    await snap(panel, "home")
    await key(panel, "f", 70, 2)
    await panel.until("document.activeElement===q('.mk-search input')", 2)
    await panel.js("""(()=>{const t=q('.mk-search input');t.value='ＹＩＱＩＫＡＮ．　舒适';
        t.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
        t.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}));return true})()""")
    await panel.until("document.querySelectorAll('.mk-row').length===1")
    await ready(panel, STYLE)
    await key(panel, "Enter", 13)
    await ready(panel, ".mk-detail")
    await key(panel, "Escape", 27)
    await ready(panel, STYLE)
    await key(panel, "Escape", 27)
    await ready(panel, BREAK)
    await key(panel, "Escape", 27)
    await ready(panel, ".mk-card" + STYLE)
    assert not await panel.js("!!q('"+BREAK+"')")
    await turn(panel, "avatars")
    await panel.until("document.querySelectorAll('.mk-tile img').length===%d" % AVATARS, 5)
    await turn(panel, "features")
    await ready(panel, BREAK)
    assert not await panel.js("!!q('"+STYLE+"')")
    print("通过  搜索、按 Esc 逐层返回，外观、形象、功能三页各归各的")
    await tap(panel, BREAK + " .mk-view")
    await change(panel, ".mk-release", "1.0.0")
    await button(panel, "install")
    await ready(panel, '[name="minutes"]')
    assert await panel.js("q('[name=minutes]').value==='30'")
    await change(panel, "[name=minutes]", 53, "input")
    assert await panel.js("q('[name=minutes]').getAttribute('aria-valuetext')==='53分钟'")
    await button(panel, "save")
    await button(panel, "latest")
    assert await panel.js("q('.mk-params').innerText.includes('53分钟')")
    assert await panel.js("q('.mk-params small').innerText.includes('保持不变')")
    await button(panel, "update")
    await ready(panel, "[data-mk=rollback]")
    assert await panel.js("q('[name=minutes]').value==='53'")
    await button(panel, "rollback")
    await key(panel, "Escape", 27)
    await panel.until("!q('.mk-confirm')&&document.activeElement===q('[data-mk=rollback]')")
    await button(panel, "rollback")
    await button(panel, "confirm-rollback")
    assert await panel.js("q('.mk-release').value==='1.0.0' && q('[name=minutes]').value==='53'")
    await button(panel, "back")
    await tap(panel, BREAK + " [data-mk=quick-toggle]")
    assert await panel.js("q('"+BREAK+" [data-mk=quick-toggle]').getAttribute('aria-pressed')==='false'")
    await tap(panel, BREAK + " [data-mk=quick-toggle]")
    assert await panel.js("q('.mk-clock progress')?.max===53*60")
    await snap(panel, "installed")
    assert await panel.js("q('[data-tab=features]').dataset.update==='true'")
    await button(panel, "find")
    await tap(panel, '[data-filter="updates"]')
    await panel.until("document.querySelectorAll('.mk-row').length===1")
    await ready(panel, BREAK)
    await button(panel, "unfind")
    await turn(panel, "appearance")
    await tap(panel, STYLE + " .mk-pick")
    assert not await panel.js("q('"+STYLE+"').dataset.state==='on'"), "picking must not install"
    assert await panel.js("q('.mk-offer').innerText.includes('调整本机弹幕样式')")
    await button(panel, "quick")
    await ready(panel, STYLE + '[data-state="on"]')
    await snap(panel, "appearance")
    await tap(panel, STYLE + " [data-mk=detail]")
    await ready(panel, "[name=area]")
    await button(panel, "enable-danmaku")
    assert await panel.js("!q('.mk-dependency')")
    await snap(panel, "settings")
    await change(panel, "[name=area]", 33, "input")
    await tap(panel, ".mk-grants input")
    await button(panel, "save")
    assert await panel.js("!q('[data-mk=toggle]') && !q('.mk-grants input').checked")
    assert await panel.js("q('[name=area]').value==='33'")
    await tap(panel, ".mk-grants input")
    await button(panel, "grants")
    await button(panel, "toggle")
    assert await panel.js("q('[data-mk=toggle]').textContent==='停用'")
    print("通过  旧版安装、更新、回滚、保存设置、一键安装、撤权即停用、再授权和启用")
    await button(panel, "back")
    await turn(panel, "features")
    for name in ("sync", "hall", "danmaku", "panel"):
        await ready(panel, "[data-act=toggle-plugin][data-id=%s]" % name)
    await action(panel, "drawer-close")
    await action(panel, "cycle-theme")
    await action(panel, "cycle-theme")
    await panel.until("document.documentElement.dataset.theme==='dark'")
    await open_market(panel)
    await snap(panel, "theme")
    broken = Path(panel.config).parent / "broken.yqk.json"
    broken.write_text('{"schema":1,"script":"unsupported.js"}', encoding="utf-8")
    await file_input(panel, broken)
    await ready(panel, ".mk-error")
    package = ROOT / "market/templates/break.yqk.json"
    await drop_package(panel, broken, package)
    await panel.until("q('.mk-error')?.textContent.includes('一个')")
    await turn(panel, "appearance")
    await drop_package(panel, package)
    await ready(panel, PUT)
    assert await panel.js("q('.mk-detail').innerText.includes('每小时休息')")
    assert not await panel.js("!!last?.loaded")
    await button(panel, "back")
    await ready(panel, '[data-tab="appearance"][aria-pressed="true"]')
    assert not await panel.js("!!q('[data-market-id=\"example.break\"]')")
    await file_input(panel, package)
    await ready(panel, PUT)
    await button(panel, "install")
    await button(panel, "back")
    # An installed package takes you to the page where it lives.
    await ready(panel, '[data-tab="features"][aria-pressed="true"]')
    await ready(panel, '[data-market-id="example.break"]')
    offline = json.loads(package.read_bytes())
    offline.update(name="观影休息", defaults={"minutes": 90}, changes="改为 90 分钟提醒一次。",
                   description="每累计观看 90 分钟提醒一次。")
    candidate = broken.with_name("update.yqk.json")
    candidate.write_text(json.dumps(offline), encoding="utf8")
    await file_input(panel, candidate)
    await panel.until("q('.mk-error')?.textContent.includes('同版本内容')")
    assert not await panel.js("!!q('[data-mk=update]')")
    offline["version"] = "1.2.0"
    candidate.write_text(json.dumps(offline), encoding="utf8")
    await file_input(panel, candidate)
    await ready(panel, "[data-mk=update]")
    assert await panel.js("q('.mk-params').innerText.includes('90分钟')")
    assert await panel.js("q('.mk-diff').innerText.includes('60分钟')&&q('.mk-diff strong').innerText==='90分钟'")
    await snap(panel, "compare")
    await button(panel, "update")
    assert await panel.js("q('[name=minutes]').value==='90'")
    await change(panel, ".mk-release", "1.0.0")
    await panel.until("q('.mk-params')?.textContent.includes('回退后')")
    assert await panel.js("q('.mk-params').innerText.includes('60分钟')")
    await snap(panel, "offline")
    await button(panel, "rollback")
    assert await panel.js("q('.mk-confirm .mk-diff strong').innerText==='60分钟'")
    await snap(panel, "compare-return")
    await button(panel, "confirm-rollback")
    assert await panel.js("q('[name=minutes]').value==='60'")
    print("通过  离线包拒绝同版本改写，查看新旧版本实际参数、升级和回退")
    await button(panel, "uninstall")
    await button(panel, "confirm-uninstall")
    await ready(panel, BREAK)
    assert not await panel.js("!!q('[data-market-id=\"example.break\"]')")
    print("通过  内置插件仍在，非法离线包拒绝，合法离线包可装卸")
    await action(panel, "drawer-close")
    await drag(panel, {"items": [], "files": [str(Path(panel.config).parent / "media/SyncCheck.mkv")]}, "play")
    await player.until("last.ready && last.pos>0 && !last.paused", 12)
    # 普通窗口里功能页都开在面板。全屏看不到面板，才在画面上出一张浮卡。
    await click(player, "#yqk-btn-fs")
    await player.until("hostState.fullscreen", 4)
    await click(player, "#yqk-btn-sub")
    await ready(player, "#yqk-tools [data-action=market]")
    await click(player, "#yqk-tools [data-action=market]")
    await ready(player, ".mk-card")
    assert await player.js("!q('#yqk-side-body').offsetWidth && !q('#yqk-nav').offsetWidth && q('#yqk-side').offsetWidth<=360")
    await open_market(panel, "appearance")
    await tap(panel, STYLE + " [data-mk=detail]")
    await tap(player, STYLE + " [data-mk=detail]")
    await change(player, "[name=area]", 42, "input")
    await button(player, "back")
    await ready(player, "[data-mk=save-leave]")
    await tap(panel, ".mk-grants input")
    await button(panel, "grants")
    await ready(player, "[data-mk=reload]")
    assert await player.js("q('.mk-leave').hidden && !q('[data-mk=save-leave]').offsetWidth")
    assert await player.js("q('[name=area]').value==='42' && q('[data-mk=save]').disabled")
    await key(player, "Escape", 27)
    await ready(player, "[data-mk=keep-edit]")
    assert await player.js("!q('[data-mk=save-leave]').offsetWidth")
    await button(player, "keep-edit")
    await ready(player, "[data-mk=reload]")
    await button(player, "reload")
    assert await player.js("q('[name=area]').value==='33' && !q('.mk-grants input').checked")
    await button(player, "back")
    await player.until("q('"+STYLE+"').dataset.state==='grant'")
    await tap(panel, ".mk-grants input")
    await button(panel, "grants")
    await button(panel, "toggle")
    await player.until("q('"+STYLE+"').dataset.state==='on'")
    await action(player, "drawer-close")
    await click(player, "#yqk-btn-fs")
    await player.until("hostState.fullscreen===false", 4)
    start = await player.js("last.pos")
    await player.until("last.pos>%s" % (start + .4))
    print("通过  双窗旧草稿不能写回已撤权限，重新读取和启停时视频继续播放")
    await button(panel, "back")
    await turn(panel, "features")
    await tap(panel, BREAK + " .mk-view")
    await change(panel, "[name=minutes]", 75, "input")
    await panel.js("q('.panel-grip').dispatchEvent(new MouseEvent('auxclick',{button:1,bubbles:true,cancelable:true,clientX:90,clientY:200}))")
    await panel.until("!!q('.yqk-boom.ready')", 5)
    await panel.js("q('.boom-card[data-screen=settings]').click()")
    await panel.until("!q('.yqk-boom')", 4)
    await ready(panel, "[data-mk=keep-edit]")
    assert await panel.js("q('[name=minutes]').value==='75' && !q('[data-act=pref-dock]')")
    await button(panel, "discard")
    await panel.until("!!q('[data-act=pref-dock]')?.offsetWidth", 4)
    print("通过  插件设置没保存时，中键切界面会先问，确认放弃后再切过去")
    await open_market(panel, "features")
    await tap(panel, BREAK + " .mk-view")
    await button(panel, "toggle")
    await panel.until("q('.mk-clock progress')?.value>=1", 6)
    await button(panel, "back")
    await panel.until("q('.mk-row .mk-clock span')?.innerText==='计时中'", 6)
    await snap(panel, "countdown")
    await call(player, "control.pause")
    await panel.until("last.paused && q('.mk-row .mk-clock span')?.innerText==='已暂停'", 6)
    read_clock = "[q('.mk-clock progress').value, q('.mk-clock time').innerText]"
    elapsed, remaining = await panel.js(read_clock)
    mins, secs = divmod(53 * 60 - elapsed, 60)
    assert remaining == f"剩余 {mins}:{secs:02d}"
    await snap(panel, "paused")
    await asyncio.sleep(1.2)
    assert await panel.js(read_clock) == [elapsed, remaining]
    await call(player, "control.play")
    await panel.until("q('.mk-clock progress').value>%d && q('.mk-clock span').innerText==='计时中'" % elapsed, 6)
    await tap(panel, BREAK + " [data-mk=settings]")
    print("通过  列表显示实际剩余时间，暂停时停止倒计时，继续播放后恢复")
    await change(panel, "[name=minutes]", 24, "input")
    await panel.until("q('.mk-clock progress')?.value>=3", 5)
    assert await panel.js("q('[name=minutes]').value==='24' && q('.mk-clock progress').max===53*60")
    await snap(panel, "clock")
    await button(panel, "reset-clock")
    assert await panel.js("q('.mk-clock progress').value===0 && q('[name=minutes]').value==='24'")
    await change(panel, "[name=minutes]", 53, "input")
    await button(panel, "toggle")
    assert not await panel.js("!!q('.mk-clock')")
    print("通过  真实播放计时、手动重置、停用清除，计时刷新不覆盖设置草稿")


async def second(panel):
    await pages(panel)
    await open_market(panel, "appearance")
    await tap(panel, STYLE + " [data-mk=detail]")
    await ready(panel, "[name=area]")
    assert await panel.js("q('[name=area]').value==='33' && q('[data-mk=toggle]').textContent==='停用'")
    await button(panel, "back")
    await turn(panel, "features")
    await tap(panel, BREAK + " .mk-view")
    assert await panel.js("q('[name=minutes]').value==='53' && q('[data-mk=toggle]').textContent==='启用'")
    print("通过  重启后恢复两个插件的版本、设置和互斥状态")


async def run(panel):
    rig.HOST = panel.host_dir
    panel.settings["windows"] = "dual"
    panel.args = []
    for phase in (first, second):
        await panel.start()
        try:
            await phase(panel)
        except Exception:
            await snap(panel, "failure")
            print(await panel.js("document.querySelector('#yqk-drawer')?.innerText.slice(0,500)"))
            raise
        finally:
            await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-market-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1]))
