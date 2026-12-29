"""Check the smallest supported panel, keyboard editing and safe offline previews."""
import asyncio
import json
from pathlib import Path
import tempfile

from test_desktop_market import (AVATARS, BREAK, PUT, ROOT, action, button, change, drop_package,
                                 key, open_market, pages, ready, released, rig, snap, tap, turn)
from test_desktop_upgrade import call


async def inspect(page, name):
    # The drawer clips the 10px entry slide. Measure the settled layout,
    # including when optional screenshots are disabled. A stuck slide fails.
    await page.until("q('.mk-content')?.getAnimations().every(a => !a.pending && a.playState !== 'running')", 2)
    await snap(page, "small-" + name)
    bad = await page.js("""Array.from(document.querySelectorAll(
        '.yqk-market,.mk-intro,.mk-nav,.mk-filters,.mk-content,.mk-row,.mk-clock,.mk-detail,.mk-version,' +
        '.mk-actions,.mk-buttons,.mk-confirm,.mk-grants,label.mk-slider,.mk-bar,.mk-chips,.mk-shelf,.mk-section-head,' +
        '.mk-cards,.mk-card,.mk-tiles,.mk-tile,.mk-offer'
        )).filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.clientWidth,e.scrollWidth])""")
    assert not bad, (name, bad)


async def in_view(page, selector):
    assert await page.js("""(()=>{const e=q(%s), b=e?.getBoundingClientRect();
      return b && b.height>0 && b.y>=0 && b.bottom<=innerHeight && b.width>0 &&
        b.x>=0 && b.right<=innerWidth && e.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
    })()""" % json.dumps(selector)), selector


async def small(panel):
    player = await pages(panel)
    k = rig.u.GetDpiForWindow(panel.hwnd) / 96
    rig.user_resize(panel.hwnd, round(k * 360), round(k * 360))
    await panel.until("innerHeight<=362")
    await open_market(panel)
    await inspect(panel, "home")
    await turn(panel, "avatars")
    await panel.until("document.querySelectorAll('.mk-tile img').length===%d" % AVATARS, 5)
    await inspect(panel, "avatars")
    await turn(panel, "features")
    await inspect(panel, "features")
    nav = await panel.js("""(()=>{const n=q('.mk-nav').getBoundingClientRect();
                             return [n.left,innerWidth-n.right,q('#yqk-dock-ear').offsetWidth]})()""")
    assert nav[2] == 16 and min(nav[:2]) >= nav[2] and abs(nav[0] - nav[1]) <= 1, nav
    print("通过  插件市场左右留白相同，收放按钮保留", nav)
    # Stress the documented maximum field lengths with an installable local
    # template. The author and name contain quotes but must stay literal.
    sample = json.loads((ROOT / "market/templates/break.yqk.json").read_bytes())
    sample.update(version="9999.9999.9999", name='特别版 "休息"' + "影" * 30,
                  author="A" * 48, description="文" * 240, changes="x" * 240)
    package = Path(panel.config).parent / "long.yqk.json"
    package.write_text(json.dumps(sample), encoding="utf-8")
    await drop_package(panel, package)
    await ready(panel, PUT)
    await inspect(panel, "preview")
    assert await panel.js("q('.mk-intro strong').innerText") == sample["name"]
    await panel.js("q('%s').scrollIntoView({block:'center'})" % PUT)
    await inspect(panel, "permissions")
    await button(panel, "install")
    await ready(panel, "[data-mk=toggle]")
    await inspect(panel, "detail")
    await button(panel, "back")
    await inspect(panel, "installed")
    await tap(panel, '[data-market-id="example.break"] .mk-view')
    await button(panel, "uninstall")
    await inspect(panel, "uninstall")
    await in_view(panel, "[data-mk=confirm-uninstall]")
    await key(panel, "Escape", 27)
    assert await panel.js("!q('.mk-confirm') && !!q('.mk-detail')")
    await button(panel, "uninstall")
    await button(panel, "confirm-uninstall")
    await tap(panel, BREAK + " [data-mk=quick]")
    await tap(panel, BREAK + " .mk-view")
    await ready(panel, "[name=minutes]")
    await panel.js("q('[name=minutes]').scrollIntoView({block:'center'})")
    await change(panel, "[name=minutes]", 29, "input")
    await inspect(panel, "edit")
    await key(panel, "Escape", 27)
    await inspect(panel, "escape")
    assert await panel.js("q('[name=minutes]')?.value==='29'"), "Escape discarded unsaved settings"
    for action_name in ("save-leave", "keep-edit", "discard"):
        await in_view(panel, "[data-mk=" + action_name + "]")
    await key(panel, "Escape", 27)
    assert await panel.js("q('.mk-leave').hidden && !q('.mk-content').inert && q('[name=minutes]').value==='29'")
    await key(panel, "s", 83, 2)
    await panel.until("q('[data-mk=save]')?.disabled && !q('.yqk-market[aria-busy]')")
    await change(panel, "[name=minutes]", 39, "input")
    await button(panel, "back")
    await button(panel, "discard")
    await tap(panel, BREAK + " .mk-view")
    assert await panel.js("q('[name=minutes]').value==='29'")
    await change(panel, "[name=minutes]", 17, "input")
    await action(panel, "drawer-close")
    await button(panel, "keep-edit")
    assert await panel.js("q('[name=minutes]').value==='17'")
    await action(panel, "drawer-close")
    await button(panel, "save-leave")
    await panel.until("!q('.yqk-market')")
    await open_market(panel)
    await tap(panel, BREAK + " .mk-view")
    assert await panel.js("q('[name=minutes]').value==='17'")
    print("通过  紧凑窗口内长标题、权限预览、卸载确认、Ctrl+S、放弃或保留草稿、保存并离开")
    return player


async def presets(panel, player):
    """Select in the panel, verify the actual saved state from the other window."""
    await button(panel, "back")
    await tap(panel, BREAK + " [data-mk=settings]")
    await panel.until("document.activeElement===q('[name=minutes]')", 2)
    await inspect(panel, "reminder-settings")
    await in_view(panel, "[name=minutes]")
    await tap(panel, '[data-mk=interval][data-minutes="60"]')
    assert await panel.js("q('[name=minutes]').value==='60' && !q('[data-mk=save]').disabled")
    assert (await call(player, "market.detail", id="yiqikan.break"))["settings"]["minutes"] == 17
    await button(panel, "save")
    await button(panel, "back")
    await inspect(panel, "reminder")
    await in_view(panel, BREAK + " [data-mk=settings]")
    assert await panel.js("q('.mk-row [data-mk=settings]').ariaLabel==='观影休息提醒设置'")
    assert await panel.js("""(() => {
        const clock = q('.mk-row .mk-clock');
        return clock.innerText.includes('每 60 分钟') && clock.innerText.includes('等待播放') &&
            clock.querySelector('progress').hidden;
    })()""")
    print("通过  休息提醒直达设置，快捷间隔只改草稿，保存后更新列表，等待播放时隐藏空进度条")

    night, matcha = ('.mk-card[data-market-id="yiqikan.%s"]' % name for name in ("night", "matcha"))
    await turn(panel, "appearance")
    ids = await panel.js("Array.from(q('.mk-shelf').querySelectorAll('.mk-card[data-market-id]'), e=>e.dataset.marketId)")
    assert ids == ["yiqikan." + name for name in ("night", "matcha", "sakura", "ink", "velvet", "amber-lounge", "midnight-jazz")], ids
    # Every card wears its own colours before anything is installed.
    inks = await panel.js("Array.from(q('.mk-shelf').querySelectorAll('.mk-card'), e=>getComputedStyle(e).getPropertyValue('--yqk-accent'))")
    assert len(set(inks)) == len(ids) + 1, inks
    await tap(panel, matcha + " .mk-pick")
    await inspect(panel, "themes")
    await ready(panel, '.mk-offer[data-market-id="yiqikan.matcha"]')
    assert (await call(player, "market.list", category="theme", filter="installed"))["total"] == 0
    await tap(panel, night + " .mk-pick")
    await button(panel, "quick")
    await ready(panel, night + '[data-state="on"]')
    assert (await call(player, "market.detail", id="yiqikan.night"))["enabled"]
    await tap(panel, matcha + " [data-mk=detail]")
    assert await panel.js("q('.mk-warning').innerText.includes('夜航')")
    await button(panel, "install")
    assert (await call(player, "market.detail", id="yiqikan.matcha"))["enabled"]
    await button(panel, "back")
    await ready(panel, matcha + '[data-state="on"]')
    await ready(panel, night + '[data-state="off"]')
    await inspect(panel, "installed-themes")
    await button(panel, "settings")
    await panel.until("document.activeElement===q('.mk-values input[name=hue]')", 2)
    await inspect(panel, "theme-settings")
    await in_view(panel, "[name=hue]")
    assert await panel.js("q('[name=hue]').value==='145'")
    await button(panel, "back")
    await tap(panel, night + " [data-mk=detail]")
    await change(panel, "[name=hue]", 210, "input")
    await button(panel, "save")
    custom = await call(player, "market.detail", id="yiqikan.night")
    assert not custom["enabled"] and custom["settings"]["hue"] == 210
    await button(panel, "back")
    # One click switches. The card repaints with the saved colour.
    await tap(panel, night + " .mk-pick")
    await ready(panel, night + '[data-state="on"]')
    await panel.until("q('" + night + "').style.getPropertyValue('--tint-hue')==='210'", 3)
    assert (await call(player, "market.detail", id="yiqikan.night"))["enabled"]
    other = await call(player, "market.detail", id="yiqikan.matcha")
    assert not other["enabled"] and other["settings"]["hue"] == 145
    await tap(panel, '.mk-card.is-theme [data-mk=plain]')
    await ready(panel, '.mk-card.is-theme.is-plain[data-state="on"]')
    assert not (await call(player, "market.detail", id="yiqikan.night"))["enabled"]
    print("通过  主题按真实配色排开，点选不自动安装，装过的一点就换，参数各自保留，「默认」换回来")

    quiet, voice, caption = ('.mk-card[data-market-id="yiqikan.%s"]' % name for name in ("quiet", "dialogue", "captions"))
    for card in (quiet, caption, voice):
        await tap(panel, card + " .mk-pick")
        await button(panel, "quick")
        await ready(panel, card + '[data-state="on"]')
    await ready(panel, quiet + '[data-state="off"]')
    slots = (await call(player, "market.list"))["slots"]
    assert slots["audio"]["id"] == "yiqikan.dialogue" and slots["subtitle"]["id"] == "yiqikan.captions", slots
    await inspect(panel, "sound-and-captions")
    await tap(panel, caption + " [data-mk=detail]")
    await change(panel, "[name=position]", 88, "input")
    await change(panel, "[name=background]", 45, "input")
    await inspect(panel, "caption-settings")
    await button(panel, "save")
    saved = (await call(player, "market.detail", id="yiqikan.captions"))["settings"]
    assert saved == {"size": 42, "outline": 2.6, "position": 88, "background": .45}, saved
    await button(panel, "back")
    await tap(panel, quiet + " .mk-pick")
    await ready(panel, quiet + '[data-state="on"]')
    await tap(panel, ".mk-card.is-audio [data-mk=plain]")
    await ready(panel, '.mk-card.is-audio.is-plain[data-state="on"]')
    slots = (await call(player, "market.list"))["slots"]
    assert "audio" not in slots and slots["subtitle"]["id"] == "yiqikan.captions", slots
    print("通过  音效和字幕互不影响，同组一点就换，滑条按各自的单位保存，可换回原声")


async def slow_catalog(panel, player):
    """Hold only the network reply. All plugin operations use the actual local bridge."""
    await action(panel, "drawer-close")
    await panel.until("!q('.yqk-market')")
    await panel.js("""(()=>{
        const mount=YqkMarket.mount;
        YqkMarket.mount=(root,options)=>{
            const real=options.client, client=Object.create(real);
            client.request=(type,...args)=>{
                if(type==='market.refresh')return new Promise((_,reject)=>{
                    window.dropNetwork=()=>reject(new Error('索引暂时不可用'));
                });
                if(type==='market.detail' && window.holdDetail) {
                    window.holdDetail=false;
                    return real.request(type,...args).then(value=>new Promise(resolve=>{
                        window.releaseDetail=()=>resolve(value);
                    }));
                }
                return real.request(type,...args);
            };
            const view=mount(root,{...options,client});
            window.catalogChanged=()=>view.changed({reason:'catalog'});
            const changed=view.changed;
            view.changed=update=>{window.lastUpdate=update;changed(update)};
            return view;
        };
    })()""")
    await open_market(panel)
    await panel.js("q('[data-mk=refresh]').click()")
    assert await panel.js("!!window.dropNetwork && !q('.yqk-market[aria-busy]')"), "refresh locked local operations"
    assert await panel.js("q('[data-mk=refresh]').disabled")
    await button(panel, "find")
    await change(panel, ".mk-search input", "休息", "input")
    await panel.until("document.querySelectorAll('.mk-row').length===1")
    await tap(panel, BREAK + " .mk-view")
    await change(panel, "[name=minutes]", 37, "input")
    await panel.js("window.catalogChanged();window.dropNetwork()")
    await panel.until("!q('[data-mk=refresh]').disabled")
    assert await panel.js("q('[name=minutes]').value==='37' && !q('[data-mk=save]').disabled && !q('.mk-error')")
    await key(panel, "s", 83, 2)
    await panel.until("q('[data-mk=save]')?.disabled && !q('.yqk-market[aria-busy]')")
    await button(panel, "back")
    await tap(panel, BREAK + " .mk-view")
    assert await panel.js("q('[name=minutes]').value==='37'")
    await button(panel, "back")
    await button(panel, "refresh")
    await drop_package(panel, ROOT / "market/templates/break.yqk.json")
    await ready(panel, PUT)
    await button(panel, "install")
    await ready(panel, "[data-mk=toggle]")
    await panel.js("window.dropNetwork()")
    await panel.until("!q('[data-mk=refresh]').disabled")
    assert await panel.js("!q('.mk-error') && !!q('[data-mk=toggle]')")
    await button(panel, "back")
    await button(panel, "refresh")
    await panel.js("window.dropNetwork()")
    await panel.until("q('.mk-error')?.innerText.includes('索引暂时不可用')")
    print("通过  刷新慢时可搜索和离线安装，刷新失败保留详情草稿，留在目录时提示失败")
    await panel.js("window.before=q('.mk-view');before.focus();window.catalogChanged()")
    await panel.until("!window.before.isConnected")
    assert await panel.js("document.activeElement===q('.mk-view')")
    await panel.js("window.holdDetail=true;window.lastUpdate=null;q('"+BREAK+" .mk-view').click()")
    await panel.until("!!window.releaseDetail")
    data = await call(player, "market.detail", id="yiqikan.break")
    res = await call(player, "market.permissions", id="yiqikan.break", revision=data["revision"], grants=[])
    await panel.until("window.lastUpdate?.revision===" + str(res["revision"]))
    await panel.js("window.releaseDetail()")
    await panel.until("!q('.yqk-market[aria-busy]') && !!q('.mk-grants input') && !q('.mk-grants input').checked")
    assert await panel.js("!q('[data-mk=toggle]')")
    print("通过  目录更新保留键盘焦点，迟到的详情响应不会遮掉另一个窗口的权限撤销")


async def run(panel):
    rig.HOST = panel.host_dir
    panel.settings["windows"] = "dual"
    panel.args = []
    await panel.start()
    try:
        player = await small(panel)
        await presets(panel, player)
        await slow_catalog(panel, player)
    finally:
        await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-market-ux-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1]))
