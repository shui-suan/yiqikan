"""用 YQK_RELEASES 下的双窗口包、随包测试片和临时档案验证进度条与配色插件。"""
import asyncio
import tempfile

from test_desktop_dual import WAKE
from test_desktop_market import (action, button, change, open_market, pages, released,
                                 rig, snap, tap)
from test_desktop_upgrade import call


HUNTER = "yiqikan.hunter"
SLANT = "yiqikan.slant"
WILDS = "yiqikan.wilds"
TIDE = "yiqikan.tide"
MARQUEE = "yiqikan.marquee"
WAVE = dict(hue=146, mine=48, tint=1, sway=.95, speed=1, tangle=.6, trail=1)
NIGHT = "yiqikan.night"
MATCHA = "yiqikan.matcha"
THEMES = {
    NIGHT: dict(hue=250, vivid=.75, base=255, wash=.55),
    MATCHA: dict(hue=145, vivid=.6, base=130, wash=.55),
}


async def install(panel, pid):
    info = await call(panel, "market.detail", id=pid, version="1.0.0")
    obj = info["manifest"]
    kind = "theme" if pid in THEMES else "seekbar"
    grants = ["ui." + kind]
    assert obj["kind"] == kind and obj["permissions"] == grants
    if kind == "theme":
        assert obj["defaults"] == THEMES[pid], obj
    await call(panel, "market.install", id=pid, version=obj["version"], grants=grants,
               sha256=info["sha256"], revision=info["revision"])
    return obj["defaults"]


async def check_theme(view, theme, initial):
    # 自动深浅色下两个窗口的底色不同，各自与开始播放时的配色对照。
    tinted, values, colors = await view.js("""(() => {
        const el = document.documentElement, css = getComputedStyle(el);
        const values = ['hue', 'vivid', 'base', 'wash'].map(k => {
            const raw = el.style.getPropertyValue('--tint-' + k);
            if (k === 'wash' && raw.endsWith('%')) return parseFloat(raw) / 100;
            return raw ? Number(raw) : null;
        });
        const colors = ['accent', 'bg'].map(k => css.getPropertyValue('--yqk-' + k).trim());
        if (!colors.every(c => CSS.supports('color', c))) throw Error('主题色无效');
        return [el.classList.contains('yqk-tinted'), values, colors];
    })()""")
    if initial:
        view.original_colors = colors
    assert tinted == bool(theme), (tinted, theme)
    expected = [theme[k] for k in ("hue", "vivid", "base", "wash")] if theme else [None] * 4
    assert values == expected, (values, expected)
    if theme:
        assert all(a != b for a, b in zip(colors, view.original_colors)), (colors, view.original_colors)
    else:
        assert colors == view.original_colors, (colors, view.original_colors)


async def wave_drawn(view, parent, *, tide=False):
    # 区分冰蓝双弦和绿色荒野，空画布或只画了灰色背景轨道都不能通过。
    await view.until("""(() => {
        const c = q('%s canvas.yqk-wave');
        if (!c?.offsetWidth || !c.width || !c.height || getComputedStyle(c).pointerEvents!=='none') return false;
        const pixels = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        for (let i=0; i<pixels.length; i+=4) {
            const r=pixels[i], g=pixels[i+1], b=pixels[i+2];
            if (pixels[i+3]>110 && g>r+25 && (%s ? b>g : g>b)) return true;
        }
        return false;
    })()""" % (parent, "true" if tide else "false"), 5)


async def check(panel, player, expected, theme=None, *, wave=None, initial=False, snapshot=False):
    appearance = {"seekbar": expected, "wavebar": wave, "theme": theme}
    for view in (panel, player):
        if not initial:
            queue = "skinSnapshots" if snapshot else "skinEvents"
            await view.until(queue + ".length > 0", 5)
            events = await view.js(queue + ".splice(0)")
            assert events == [appearance], (events, appearance)
        hello = await call(view, "hello")
        snap = hello.get("snapshot", hello)
        assert snap["appearance"] == appearance, (snap["appearance"], appearance)
        assert snap["playback"]["ready"] and not snap["playback"]["paused"]
        pb = snap["playback"]
        end = pb["buffered_until"]
        assert end is None or (type(end) in (int, float) and 0 <= end <= pb["dur"])
        await check_theme(view, theme, initial)

    # 检查实际应用到放映窗的样式，停用后同时清除自定义属性和类名。
    painted = await player.js("""(() => {
        const el = q('#yqk-shell');
        return [el.classList.contains('bar-skin'), ...['hue','mine','tint','h','slant']
            .map(name => el.style.getPropertyValue('--bar-' + name))];
    })()""")
    wanted = [False, "", "", "", "", ""]
    if expected:
        wanted = [True, str(expected["hue"]), str(expected["mine"]), f"{expected['tint'] * 100:g}%",
                  f"{expected['height']}px", f"{-expected['slant']}deg"]
    assert painted == wanted, (painted, wanted)
    painted = await player.js("""(() => {
        const el = q('#yqk-shell');
        return [el.classList.contains('bar-wave'), el.querySelectorAll('#yqk-deck canvas.yqk-wave').length,
            ...['hue','mine','tint'].map(name => el.style.getPropertyValue('--wave-' + name))];
    })()""")
    wanted = [False, 0, "", "", ""]
    if wave:
        wanted = [True, 1, str(wave["hue"]), str(wave["mine"]), f"{wave['tint'] * 100:g}%"]
        # 操作面板时放映窗会自动收起播控栏，先在放映页唤回它，再等真实波形画出来。
        await player.js(WAKE)
        await wave_drawn(player, "#yqk-deck")
    assert painted == wanted, (painted, wanted)


async def exercise_wavebar(panel, player, hunter, theme, height):
    await open_market(panel, "appearance")
    bars = ".mk-card.is-seekbar[data-market-id]"
    await panel.until("document.querySelectorAll('%s').length===5" % bars, 5)
    rows = await panel.js("Array.from(document.querySelectorAll('%s'), el=>el.dataset.marketId)" % bars)
    assert set(rows) == {HUNTER, SLANT, WILDS, TIDE, MARQUEE}, rows
    grid = await panel.js("""Array.from(document.querySelectorAll('.mk-card.is-seekbar'),
                             el=>[el.offsetLeft,el.offsetTop])""")
    assert len({tuple(p) for p in grid}) == 6 and len({p[0] for p in grid}) == 2 and len({p[1] for p in grid}) == 3, grid
    await panel.until("""q('[data-market-id="yiqikan.whisper"]')?.dataset.rows==='1' &&
        q('[data-market-id="yiqikan.whisper"]').style.getPropertyValue('--dm-opacity')==='0.56'""", 5)
    await wave_drawn(panel, '[data-market-id="yiqikan.tide"]', tide=True)
    row = '[data-market-id="yiqikan.wilds"]'
    assert await panel.js("q('" + row + "').dataset.state==='new'")
    await wave_drawn(panel, row)
    await tap(panel, row + " [data-mk=detail]")
    await wave_drawn(panel, ".mk-bars.bar-wave")
    assert await panel.js("q('.mk-warning').innerText.includes('猎人血条') && !q('.mk-values')")
    await button(panel, "try")
    assert await panel.js("q('.mk-bars .yqk-range').style.getPropertyValue('--v')==='30%'")
    assert await player.js("!!q('#yqk-shell.bar-skin') && !q('#yqk-deck .yqk-wave') && !skinEvents.length")
    await snap(panel, "wave-preview")

    await button(panel, "install")
    await check(panel, player, None, theme, wave=WAVE)
    assert await player.js("q('#video-slot').offsetHeight") == height
    assert not (await call(player, "market.detail", id=HUNTER))["enabled"]
    info = await call(player, "market.detail", id=WILDS)
    assert info["manifest"]["kind"] == "wavebar" and info["grants"] == ["ui.seekbar"]
    assert info["installed"] == "1.0.0" and info["enabled"]
    keys = await panel.js("Array.from(document.querySelectorAll('.mk-values input'), el=>el.name)")
    assert len(keys) == len(WAVE) and set(keys) == set(WAVE), keys
    await change(panel, "[name=hue]", 164, "input")
    await change(panel, "[name=sway]", 48, "input")
    await change(panel, "[name=speed]", 1.5, "input")
    await change(panel, "[name=tangle]", 80, "input")
    assert await panel.js("q('.mk-bars').style.getPropertyValue('--wave-hue')==='164'")
    assert (await call(player, "market.detail", id=WILDS))["settings"] == WAVE
    await button(panel, "save")
    custom = dict(WAVE, hue=164, sway=.48, speed=1.5, tangle=.8)
    await check(panel, player, None, theme, wave=custom)
    await button(panel, "back")
    await wave_drawn(panel, row)
    assert await panel.js("!q('.mk-bars') && document.querySelectorAll('.yqk-market .yqk-wave').length===2")
    assert await panel.js("q('" + row + "').style.getPropertyValue('--wave-hue')==='164'"), "the card shows the saved colour"
    await action(panel, "drawer-close")
    print("通过  默认与五款进度条分两列三行，后排轻语预览、荒野血条试跳转、确认替换、七项设置与双窗保存")

    await call(player, "market.toggle", id=HUNTER, enabled=True)
    await check(panel, player, hunter, theme)
    assert not (await call(panel, "market.detail", id=WILDS))["enabled"]
    await call(panel, "market.toggle", id=WILDS, enabled=True)
    await check(panel, player, None, theme, wave=custom)
    await call(player, "market.permissions", id=WILDS, grants=[])
    await check(panel, player, None, theme)
    assert (await call(panel, "market.detail", id=WILDS))["needs_grant"]
    await call(panel, "market.permissions", id=WILDS, grants=["ui.seekbar"])
    await call(panel, "market.toggle", id=WILDS, enabled=True)
    await check(panel, player, None, theme, wave=custom)
    await call(panel, "market.uninstall", id=WILDS)
    await check(panel, player, None, theme)
    await call(panel, "market.toggle", id=HUNTER, enabled=True)
    await check(panel, player, hunter, theme)
    assert await player.js("q('#video-slot').offsetHeight") == height
    print("通过  波浪与斜切外观互斥，撤权及卸载清除画布，主题保留，原斜切设置可恢复")


async def exercise(panel):
    player = await pages(panel)
    for view in (panel, player):
        await view.until("last.ready && !last.paused && last.pos>0 && last.item_id", 9)
        await view.js("""window.skinEvents=[];window.skinSnapshots=[];window.interrupted=false;
            const entryAtStart=last.entry;
            chrome.webview.addEventListener('message',({data:m})=>{
                if(m.type==='appearance.updated')skinEvents.push(m.payload);
                if(m.type==='state.snapshot')skinSnapshots.push(m.payload.appearance);
                if(m.type==='playback.updated' && (m.payload.paused || !m.payload.ready ||
                   m.payload.entry!==entryAtStart))window.interrupted=true;
            })""")
    await check(panel, player, None, initial=True)
    height = await player.js("q('#video-slot').offsetHeight")
    assert height > 0
    hunter = await install(panel, HUNTER)
    await check(panel, player, hunter)
    custom = dict(hunter, hue=222, height=6, trail=0)
    info = await call(player, "market.detail", id=HUNTER)
    await call(player, "market.configure", id=HUNTER, revision=info["revision"],
               grants=["ui.seekbar"], settings=custom)
    await check(panel, player, custom)
    night = await install(panel, NIGHT)
    await check(panel, player, custom, night)

    await exercise_wavebar(panel, player, custom, night, height)
    gold = await install(panel, MARQUEE)
    await check(panel, player, gold, night)
    await call(panel, "market.toggle", id=HUNTER, enabled=True)
    await check(panel, player, custom, night)
    await call(panel, "market.uninstall", id=MARQUEE)
    assert await player.js("q('#video-slot').offsetHeight") == height

    # 在本地测试片上切换内置弹幕，验证真实 state.snapshot。卸载后复原，再验三项均为空。
    plugins = (await call(panel, "plugin.list"))["plugins"]
    original = next(p["enabled"] for p in plugins if p["plugin_id"] == "danmaku")
    for view in (panel, player):
        await view.js("skinSnapshots.length=0")
    await call(panel, "plugin.toggle", plugin_id="danmaku", enabled=not original)
    await check(panel, player, custom, night, snapshot=True)
    assert await player.js("q('#video-slot').offsetHeight") == height
    slant = await install(panel, SLANT)
    await check(panel, player, slant, night)
    assert not (await call(panel, "market.detail", id=HUNTER))["enabled"]
    print("通过  双窗口外观事件、快照、实际样式、自定义参数和同类互斥")

    await call(panel, "market.permissions", id=SLANT, grants=[])
    await check(panel, player, None, night)
    await call(panel, "market.toggle", id=HUNTER, enabled=True)
    await check(panel, player, custom, night)

    matcha = await install(panel, MATCHA)
    await check(panel, player, custom, matcha)
    assert not (await call(panel, "market.detail", id=NIGHT))["enabled"]
    await call(player, "market.permissions", id=MATCHA, grants=[])
    await check(panel, player, custom)
    await call(panel, "market.toggle", id=NIGHT, enabled=True)
    await check(panel, player, custom, night)
    await call(panel, "market.uninstall", id=NIGHT)
    await check(panel, player, custom)
    await call(panel, "market.uninstall", id=MATCHA)
    assert (await call(panel, "market.list", category="theme", filter="installed"))["total"] == 0
    assert await player.js("q('#video-slot').offsetHeight") == height
    print("通过  夜航与抹茶切换，双窗主题与进度条可同时生效，撤销任一类都保留另一类")

    await call(panel, "market.uninstall", id=HUNTER)
    await check(panel, player, None)
    await call(panel, "market.uninstall", id=SLANT)
    assert (await call(panel, "market.list", category="seekbar", filter="installed"))["total"] == 0
    await call(panel, "plugin.toggle", plugin_id="danmaku", enabled=original)
    await check(panel, player, None, snapshot=True)
    start = await player.js("last.pos")
    await player.until("last.pos>%s" % (start + .4), 5)
    for view in (panel, player):
        assert await view.js("!window.interrupted && !skinEvents.length")
    print("通过  撤权与卸载恢复默认，重新启用保留自定义样式，播放不中断")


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
    with tempfile.TemporaryDirectory(prefix="yqk-seekbar-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[0]))
