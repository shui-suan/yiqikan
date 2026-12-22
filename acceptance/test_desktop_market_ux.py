"""Check the smallest supported panel, keyboard editing and safe offline previews."""
import asyncio
import json
from pathlib import Path
import tempfile

from test_desktop_market import (BREAK, ROOT, action, button, change, drop_package,
                                 key, open_market, pages, ready, released, rig, snap, tap)
from test_desktop_upgrade import call


async def inspect(page, name):
    # The drawer clips the 10px entry slide. Measure the settled layout,
    # including when optional screenshots are disabled. A stuck slide fails.
    await page.until("q('.mk-content')?.getAnimations().every(a => !a.pending && a.playState !== 'running')", 2)
    await snap(page, "small-" + name)
    bad = await page.js("""Array.from(document.querySelectorAll(
        '.yqk-market,.mk-intro,.mk-nav,.mk-filters,.mk-content,.mk-detail,.mk-version,.mk-buttons,.mk-confirm,.mk-grants,label.mk-slider'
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
    # Stress the documented maximum field lengths with an installable local
    # template. The author and name contain quotes but must stay literal.
    sample = json.loads((ROOT / "market/templates/break.yqk.json").read_bytes())
    sample.update(version="9999.9999.9999", name='特别版 "休息"' + "影" * 30,
                  author="A" * 48, description="文" * 240, changes="x" * 240)
    package = Path(panel.config).parent / "long.yqk.json"
    package.write_text(json.dumps(sample), encoding="utf-8")
    await drop_package(panel, package)
    await ready(panel, "[data-mk=install]")
    await inspect(panel, "preview")
    assert await panel.js("q('.mk-intro strong').innerText") == sample["name"]
    await panel.js("q('[data-mk=install]').scrollIntoView({block:'center'})")
    await inspect(panel, "permissions")
    await button(panel, "install")
    await ready(panel, "[data-mk=toggle]")
    await inspect(panel, "detail")
    await button(panel, "back")
    await tap(panel, '[data-tab="installed"]')
    await inspect(panel, "installed")
    await tap(panel, '.mk-view')
    await button(panel, "uninstall")
    await inspect(panel, "uninstall")
    await in_view(panel, "[data-mk=confirm-uninstall]")
    await key(panel, "Escape", 27)
    assert await panel.js("!q('.mk-confirm') && !!q('.mk-detail')")
    await button(panel, "uninstall")
    await button(panel, "confirm-uninstall")
    await tap(panel, '[data-tab="all"]')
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
    await ready(panel, "[data-mk=install]")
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
        await slow_catalog(panel, player)
    finally:
        await panel.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-market-ux-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1]))
