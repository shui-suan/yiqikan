"""安装形象、按需换装、撤销权限、停用放映厅。两份临时桌面包和独立服。"""
import asyncio
import base64
import json
import os
from pathlib import Path
import tempfile

import test_hall_peers as peers
from test_desktop_market import open_market, tap


async def shot(page, name):
    out = os.environ.get("YQK_FIGURE_SHOTS")
    if out:
        await asyncio.sleep(.22)
        result = await page.cdp.send("Page.captureScreenshot", {"format": "png", "fromSurface": True},
                                     session=page.session, timeout=6)
        Path(out, name + ".png").write_bytes(base64.b64decode(result["data"]))


async def watch(player):
    # Read the messages actually replayed to a new transparent WebView.
    # Store identifiers only. Never save a peer's image or room invitation.
    await player.js("""window.pixels = new BroadcastChannel('yqk.hall');
      window.activeOutfits=[];window.rows=[];window.layoutEvents=[];
      pixels.onmessage=({data:m})=>{
        if(m.t==='wardrobe')activeOutfits=m.items.filter(i=>i.png.startsWith("iVBOR")).map(i=>i.art);
        if(m.t==='seats')rows=m.list;
        if(m.t==='live')layoutEvents.push(m.on);
      };
      pixels.postMessage({t:'hello'})""")
    await player.until("rows.length===2", 6)


async def tap_player(player, selector):
    if selector == "#yqk-btn-hall":
        await player.js("q('.yqk-shell').dispatchEvent(new PointerEvent('pointermove',{bubbles:true}))")
    await player.until("!!q(%s)?.offsetWidth" % json.dumps(selector), 5)
    await player.js("q(%s).click()" % json.dumps(selector))


async def verify(host, player, guest, viewer):
    for p in (player, viewer):
        await watch(p)
        assert await p.js("room.art && !activeOutfits.length")
    await open_market(host)
    await host.js("q('.mk-category').value='avatar'; q('.mk-category').dispatchEvent(new Event('change',{bubbles:true}))")
    await host.until("document.querySelectorAll('.mk-row').length===5 && !q('.mk-row:not(:has(.mk-avatar))')", 6)
    await tap(host, '[data-market-id="yiqikan.petal"] [data-mk="quick"]')
    await host.until("!!q('[data-market-id=\u0022yiqikan.petal\u0022] [data-mk=quick-toggle]')", 6)
    await shot(host, "装好形象")
    assert await viewer.js("!activeOutfits.length && !rows.some(m=>m.look?.art)")
    await tap_player(player, "#yqk-btn-hall")
    await tap_player(player, "[data-costume]")
    await shot(player, "试衣镜")
    assert await viewer.js("!activeOutfits.length && !rows.some(m=>m.look?.art)")
    # Close in the same task, before the local grant check can return.
    await player.js("q('[data-wear=apply]').click();q('#yqk-btn-hall').click()")
    await player.until("activeOutfits.length===1", 5)
    await viewer.until("activeOutfits.length===1", 7)
    mine = await player.js("activeOutfits[0]")
    assert mine and await viewer.js("activeOutfits[0]===rows.find(m=>!m.me).look.art") and (
        await viewer.js("activeOutfits[0]") == mine)
    assert await viewer.js("hallRequest('market.avatars',{}).then(s=>!s.items.length)")
    assert await viewer.js("!JSON.stringify(room).includes('iVBOR')")
    print("PASS installation and fitting were local, unmodified guest fetched the confirmed outfit")
    await tap_player(viewer, "#yqk-btn-hall")
    await tap_player(viewer, "[data-wear=create]")
    await viewer.js("""for(const [tab,pick] of [['头饰','top:fox'],['衣服','wear:yukata'],['头发','hair:twin']]){
       q('[data-doll-tab="'+tab+'"]').click();q('[data-pick="'+pick+'"]').click();
    }
    const dye=q('[data-recipe=hairColor]');dye.value='#463787';
    for(const type of ['input','change'])dye.dispatchEvent(new Event(type));""")
    await shot(viewer, "捏人")
    await tap_player(viewer, "[data-wear=make]")
    await tap_player(viewer, "[data-wear=apply]")
    await player.until("activeOutfits.length===2", 7)
    await viewer.until("activeOutfits.length===2", 7)
    assert sorted(await player.js("activeOutfits")) == sorted(await viewer.js("activeOutfits"))
    await tap_player(viewer, "#yqk-btn-hall")
    print("PASS native pixel editor, outfit reception in both directions")
    await player.js("gesture('heart',{to:room.members.find(m=>!m.me).name})")
    await viewer.until("hallEvents.some(m=>m.a==='heart'&&m.to===room.me)", 5)
    await viewer.js("gesture('pat',{to:room.members.find(m=>!m.me).name})")
    await player.until("hallEvents.some(m=>m.a==='pat'&&m.to===room.me)", 5)
    await asyncio.sleep(.65)
    await tap(host, '[data-market-id="yiqikan.petal"] [data-mk="quick-toggle"]')
    await viewer.until("activeOutfits.length===1 && !rows.find(m=>!m.me).look?.art", 7)
    await player.until("activeOutfits.length===1 && !rows.find(m=>m.me).look?.art", 7)
    print("PASS disabling the package removes it on both stages")
    await guest.js("hallRequest('plugin.toggle',{plugin_id:'hall',enabled:false})")
    await viewer.until("q('#yqk-btn-hall').hidden && !room.hall", 8)
    await player.until("!activeOutfits.length", 6)
    assert await viewer.js("room.connected && last.ready")
    await guest.js("hallCall('chat',{text:'继续看片'})")
    await host.until("q('#yqk-messages')?.textContent.includes('继续看片')", 6)
    print("PASS disabling the hall clears remote images while chat and video remain connected")
    await guest.js("hallRequest('plugin.toggle',{plugin_id:'hall',enabled:true})")
    await viewer.until("!q('#yqk-btn-hall').hidden && room.art", 7)
    await player.until("activeOutfits.length===1", 7)
    await viewer.js("hallCall('leave',{})")
    await player.until("!activeOutfits.length && !rows.some(m=>m.name==='阿蓝')", 7)
    print("PASS reactivation and peer departure")
    # Selection in the small panel must reach the player via local state.
    await tap(host, '[data-market-id="yiqikan.petal"] [data-mk="quick-toggle"]')
    await tap(host, '[data-market-id="yiqikan.petal"] [data-mk="settings"]')
    await tap(host, '[data-mk="wear"]')
    assert not await player.js("activeOutfits.length")
    await tap(host, '[data-mk="confirm-wear"]')
    await player.until("activeOutfits.length===1", 7)
    assert (await player.js("activeOutfits[0]")) == mine
    print("PASS explicit market selection in the panel reaches the player")
    for p in (host,player,guest,viewer):
        problems = await p.js("problems")
        assert not problems, problems


async def run(tmp):
    original = peers.verify
    try:
        peers.verify = verify
        await peers.run(tmp)
    finally:
        peers.verify = original


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-wardrobe-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
