"""自建中继真双窗。只用回环、临时解包的测试片和进程内邀请，不碰剪贴板。"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import tempfile

import test_hall_peers as peers
from test_desktop_dual import action, click, released, rig
from test_room_relay import RelayService


class CountingRelay(RelayService):
    """数真实 TCP 拨号，连握手失败也计入，确保确认前没有建连。"""
    connections = 0

    async def _client(self, sock):
        self.connections += 1
        await super()._client(sock)


async def fill(page, selector, value):
    # 只在内存里填表。CDP 异常可能带求值表达式，不要让它进入报告。
    try:
        await page.js("""((selector, value) => {
            const field=q(selector);
            field.value=value;
            field.dispatchEvent(new Event("input",{bubbles:true}));
        })(%s,%s)""" % (json.dumps(selector), json.dumps(value)))
    except Exception:
        raise AssertionError("无法填写 " + selector) from None


async def shot(page, name, private):
    if os.environ.get("YQK_SHOTS"):
        await page.js("document.activeElement.blur()")
        await asyncio.sleep(.65)
        visible = await page.js("""[document.body.innerText,
          ...Array.from(document.querySelectorAll('input:not([type=password]),textarea'))
          .filter(e=>e.offsetWidth).map(e=>e.value)].join(' ')""")
        assert not any(x in visible for x in private)
        page.shot().save(str(Path(os.environ["YQK_SHOTS"]) / ("中继-" + name + ".png")))


async def create(host, player, node, relay, private):
    await player.until("last.ready && last.dur>10", 15)
    if not await player.js("last.paused"):
        await action(player, "ctrl-toggle")
    await player.until("last.paused", 5)
    await action(host, "drawer-create")
    await click(host, "#yqk-form-create [name=network][value=relay] + span")
    await fill(host, "#yqk-create-nick", "小橘")
    await fill(host, "#yqk-create-room", "周五放映室")
    await fill(host, "#yqk-form-create [name=external]", node)
    code = "#yqk-form-create [name=code]"
    assert await host.js("q('#yqk-form-create [name=code]').type==='password'")
    await shot(host, "建房", private)

    await host.js("""window.rejectedRelay=false;
        chrome.webview.addEventListener("message", ({data:m})=>{
            if(m.error?.code==='RELAY_FAILED')rejectedRelay=true;
        })""")
    await fill(host, code, private[1])
    await host.js("q('#yqk-form-create').requestSubmit()")
    await host.until("rejectedRelay && !q('#yqk-form-create [type=submit]').disabled", 20)
    assert relay.connections and not relay._routes and not await host.js("room.connected")
    assert await host.js("q('#yqk-form-create .yqk-form-alert').innerText.includes('中继')")
    print("PASS wrong operator key rejected by relay, no route")

    await fill(host, code, private[0])
    await host.js("q('#yqk-form-create').requestSubmit()")
    await host.until("room.connected && room.has_invitation && room.relay_status==='relayed'", 15)
    invite = await host.js("hallCall('invitation',{}).then(r=>r.invitation)")
    parts = invite.split()
    assert len(parts) == 6 and parts[:2] == ["YQK4-relay", node] and private[0] not in invite
    private.extend(parts[2:5])
    await host.until("!!q('#yqk-drawer .yqk-invite-box')?.offsetWidth", 6)
    await action(host, "drawer-close")
    assert len(relay._routes) == 1
    print("PASS new relay route, invitation contains no operator key")
    return invite


async def join(guest, node, relay, private, invite):
    count = relay.connections
    await action(guest, "drawer-join")
    await fill(guest, "#yqk-join-nick", "阿蓝")
    await fill(guest, "#yqk-join-invite", invite)
    await guest.until("q('#yqk-join-invite').type==='password' && q('.yqk-relay-check')?.offsetWidth", 5)
    assert node in await guest.js("q('.yqk-relay-check').innerText")
    assert not await guest.js("q('#yqk-relay-consent').checked")
    await shot(guest, "入房确认", private)
    submit = "q('#yqk-form-join').requestSubmit()"
    await guest.js(submit)
    await asyncio.sleep(.45)
    assert relay.connections == count
    await guest.js("q('#yqk-relay-consent').click()")
    assert await guest.js("q('#yqk-relay-consent').checked")
    await fill(guest, "#yqk-join-invite", invite.replace(node, "localhost:%d" % relay.port))
    assert not await guest.js("q('#yqk-relay-consent').checked")
    await fill(guest, "#yqk-join-invite", invite)
    assert not await guest.js("q('#yqk-relay-consent').checked")
    # A password manager can change the input without dispatching input.
    await guest.js("q('#yqk-relay-consent').click(); q('#yqk-join-invite').value+=' '")
    await guest.js(submit)
    await asyncio.sleep(.45)
    assert relay.connections == count and not await guest.js("q('#yqk-relay-consent').checked")
    print("PASS zero dials before consent, edit revokes consent")
    await guest.js("q('#yqk-relay-consent').click()")
    await guest.js(submit)
    await guest.until("room.connected && room.transport==='relay' && room.members.length===2", 15)
    assert relay.connections > count


async def watch(host, player, guest, viewer, private):
    for page in (host, player, guest, viewer):
        await page.until("room.connected && room.members.length===2 && room.relay_status==='relayed'", 10)
    await guest.until("!!q('.yqk-relay-status')?.offsetWidth", 5)
    await shot(guest, "已连接", private)
    await action(host, "drawer-share-current")
    await action(host, "share-now")
    await guest.until("room.waiting && !!q('#yqk-stage-banner.waiting [data-act=room-back]')?.offsetWidth", 8)
    await player.until("room.current && !room.private && !room.loading && last.ready && room.playback?.rev>0", 8)
    if await player.js("room.playback.paused"):
        await action(player, "ctrl-toggle")
    await player.until("!last.paused && last.pos>.5", 6)
    await action(guest, "room-back")
    await viewer.until("last.ready && !last.paused && last.dur>10 && last.pos>0", 10)
    await asyncio.sleep(1.2)
    before = await peers.positions(player, viewer)
    await asyncio.sleep(1.2)
    after = await peers.positions(player, viewer)
    assert all(b > a + .5 for a, b in zip(before, after))
    delta = abs(after[0] - after[1])
    assert delta < .5, delta
    print("PASS both mpv clocks advancing, relay PTS delta %.0f ms" % (delta * 1000))
    await action(player, "ctrl-toggle")
    for page in (player, viewer):
        await page.until("last.paused && room.playback.paused", 6)
    if os.environ.get("YQK_SHOTS"):
        for _ in range(4):
            if await guest.js("document.documentElement.dataset.theme==='dark'"):
                break
            await action(guest, "cycle-theme")
            await asyncio.sleep(.25)
        await guest.js("q('#yqk-toast [data-act]')?.click()")
        await shot(guest, "已连接-暮夜", private)
    await click(guest, ".yqk-room-title [data-tool=net]")
    await guest.until("q('.net-say b')?.innerText.includes('加密中继中')", 6)
    await shot(guest, "诊断", private)
    summary = await guest.js("hallCall('diagnostics',{export:true}).then(r=>r.text)")
    assert summary and not any(x in summary for x in [*private, "127.0.0.1", "阿蓝", "小橘", "周五放映室"])
    print("PASS encrypted relay status and private diagnostics, no clipboard use")
    for page in (host, player, guest, viewer):
        assert not await page.js("problems.length")
        snapshot = await page.js("JSON.stringify([room,localStorage,sessionStorage])")
        assert not any(x in snapshot for x in private)
    for page in (guest, host):
        await page.js("hallCall('leave',{})")
        await page.until("!room.connected", 5)
    print("PASS pause, leave, no WebView errors")


async def run(tmp):
    private = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
    relay = CountingRelay(private[0])
    old = rig.HOST
    host, guest = released(tmp)
    try:
        await relay.start("127.0.0.1", 0)
        node = "127.0.0.1:%d" % relay.port
        player, viewer = await peers.boot(host), await peers.boot(guest)
        invite = await create(host, player, node, relay, private)
        await join(guest, node, relay, private, invite)
        await watch(host, player, guest, viewer, private)
    except Exception as exc:
        line = exc.__traceback__
        while line.tb_next:
            line = line.tb_next
        message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        if any(x in message for x in private) or "YQK4-relay" in message:
            message = "中继操作未通过，详细信息已隐藏"
        raise AssertionError(f"{line.tb_frame.f_code.co_name}:{line.tb_lineno} {message}") from None
    finally:
        rig.HOST = old
        await relay.stop()
        for app in (guest, host):
            if getattr(app, "proc", None):
                await app.close()
    assert not (relay._workers or relay._routes or relay._tickets or relay._pending)
    for app in (host, guest):
        for path in Path(app.data).rglob("*"):
            if path.suffix.lower() in (".log", ".json", ".ini", ".txt") and path.is_file():
                data = path.read_bytes()
                assert not any(x.encode(enc) in data for enc in ("utf-8", "utf-16le") for x in private)
    print("PASS relay shutdown, no keys or invitations in app logs or JSON history")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-relay-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
