"""A different window changing playback must never change what a dialog shares.

Exercise the packaged UI, host, native player, Python bridge and a real local
TLS room. This test has its own data, videos and ephemeral loopback ports.
"""
import asyncio
import json
from pathlib import Path
import tempfile

from test_desktop_dual import action
from test_desktop_metro import trust_local
from test_desktop_upgrade import call, click, pages, released, rig
from test_room_stall import Stream


async def sync(page, method, **args):
    return await call(page, "plugin.call", plugin_id="sync", action="room." + method, args=args)


async def rejected(page, code, **args):
    try:
        await sync(page, "share", play_now=False, **args)
    except AssertionError as exc:
        assert "plugin.call:" + code in str(exc), exc
    else:
        raise AssertionError("unexpected share")


async def run(work):
    app = released(work)[0]
    assert app.settings.get("windows") == "dual"
    rig.HOST = app.host_dir
    # 网页不能用路径打开本机视频。没有片单编号的片子从本机起的小服务打开
    trust_local(app)
    stream = Stream(Path(app.args[0]).read_bytes())
    stream.resume.set()
    server = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    first, second = ("http://127.0.0.1:%d/%s.mkv" % (server.sockets[0].getsockname()[1], n) for n in "ab")
    try:
        await app.start()
        player = await pages(app)
        await app.until("last.ready && !last.paused && last.pos>0 && last.item_id", 10)
        original = await app.js("last.entry")
        await app.js("""window.errors=[];
            chrome.webview.addEventListener('message',({data:r})=>{
                if(r.error?.code)errors.push(r.error.code)
            })""")
        await action(app, "drawer-create")
        await click(app, "#yqk-drawer [name=network][value=map] + span")
        await app.until("!!q('#yqk-create-share') && !!q('[name=local_port]')")
        await click(app, "#yqk-create-share")
        assert await app.js("!!q('#yqk-create-share').checked")
        # A different video opens between the checkbox and the submit,
        # including the case where the video has no personal queue ID.
        await call(player, "open", input=second, add_to_queue=False)
        await app.until("last.ready && !last.item_id && last.entry && last.entry!==%d" % original)
        assert await app.js("!!q('#yqk-create-share')?.checked")
        await player.until("last.ready && last.entry===%d" % await app.js("last.entry"))
        rect = "JSON.stringify(q('#video-slot').getBoundingClientRect())"
        previous = await player.js(rect)
        await app.js("""{const f=q('#yqk-form-create');
            f.elements.local_port.value='%d'; f.elements.address.value='127.0.0.1';
            q('#yqk-create-nick').value='测试';q('#yqk-create-room').value='私密切片测试';
            f.requestSubmit()}""" % rig.free_port())
        await app.until("room.connected && room.room_session", 10)
        await app.until("errors.includes('STALE_MEDIA')", 5)
        await player.until("room.connected && !!q('.yqk-shell.in-room')", 5)
        current = await player.js(rect)
        assert current == previous, (previous, current)
        print("通过  双窗建房不改变视频矩形", current)
        old = await app.js("room.room_session")
        assert not (await sync(player, "playlist"))["items"]
        print("通过  勾选创建后分享，另一窗口换片，不发片、房间仍可用")
        await action(app, "drawer-close")
        await action(app, "drawer-share-current")
        before = await app.js("last.entry")
        await call(player, "open", input=first, add_to_queue=False)
        await app.until("last.ready && !last.item_id && last.entry && last.entry!==%d" % before, 6)
        await action(app, "share-queue")
        await app.until("errors.filter(c=>c==='STALE_MEDIA').length===2", 5)
        await action(app, "share-cancel")
        assert not (await sync(app, "playlist"))["items"]
        print("通过  确认框打开后另一个窗口换片，两次均无个人片单编号，拒绝分享")
        await sync(player, "leave")
        await app.until("!room.connected")
        await sync(player, "create", name="测试", room="私密切片测试", mode="map",
                   address="127.0.0.1", local_port=rig.free_port())
        await app.until("room.connected && room.room_session && room.room_session!==%s" % json.dumps(old))
        await rejected(app, "STALE_ROOM", room_session=old, entry=await app.js("last.entry"))
        await rejected(player, "BAD_REQUEST", item_id="")
        await rejected(player, "BAD_REQUEST")
        assert not (await sync(player, "playlist"))["items"]
        print("通过  退房后新建同名房间，旧会话、空编号、无选择均被拒绝")
        await action(app, "drawer-share-current")
        await action(app, "share-queue")
        await app.until("room.count===1 && !room.current", 5)
        items = (await sync(app, "playlist"))["items"]
        payload = json.dumps(items, ensure_ascii=False)
        assert len(items) == 1 and items[0].get("uri") == first and "size" not in items[0], items
        assert "SyncCheck" not in payload, items
        assert "另一个窗口" not in payload and "local_path" not in payload and "room_session" not in payload
        assert str(work).replace("\\", "\\\\") not in payload
        print("通过  重新确认后只发选中的影片，不切片、不含本地路径")
    finally:
        await app.close()
        server.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yiqikan-share-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(Path(tmp)))
