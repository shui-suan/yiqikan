"""Exercise three desktop clients, the real bridge and server, and delayed mpv events."""
import asyncio
import os
import tempfile
from pathlib import Path

from test_bridge import entry_for
from test_integration import Client, Server, start_lag_proxy, until


async def main(tmp):
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    delay = float(os.environ.get("YQK_LATENCY", "0.1"))
    proxy, port = await start_lag_proxy(server.port, delay, delay / 4)
    clients, entries = [], []

    async def join(name):
        c = Client(name, tmp, port, None, {"a.mkv": 200, "b.mkv": 200}, control=True,
                   auto_connect="no", filename_privacy="hash", unpause_action="always")
        # Use a consistent reference copy for replay and later add a second edition.
        for file in c.files:
            Path(file).write_bytes(b"x" * 1000)
        await c.start()
        clients.append(c)
        e = await entry_for(c)
        entries.append(e)
        c.comp._desktop = True

        async def call(action, **args):
            r = await e.ask("plugin.call", plugin_id="sync", action=action, args=args)
            assert r["ok"], r
            return r["data"]

        c.call, c.entry = call, e
        await call("room.connect")
        assert await until(lambda: c.comp.entered)
        return c

    try:
        a, b = await join("Alice"), await join("Bob")
        room = server.rooms["r1"]

        async def synced_list(ids, trash=()):
            # The two TCP links have independent jitter. Seeing a new item on
            # Bob's screen is not enough for Alice to act on that same ID.
            def matches(c):
                return ([it["id"] for it in c.comp.items] == ids
                        and sorted(it["id"] for it in c.comp._room_trash) == sorted(trash))
            assert await until(lambda: all(matches(c) for c in (a, b))), (ids, trash)

        await a.call("room.add_files", files=[a.path("a.mkv"), a.path("b.mkv")])
        await synced_list([1, 2])
        assert not room.current and not a.comp.current and not a.mpv.loads and not b.mpv.loads
        assert not a.bridge.store.page()["items"]
        assert tmp not in str(room.items) and "a.mkv" not in str(room.items)
        assert not any(it["played"] for it in (await b.call("playlist"))["items"])
        print("通过  批量入房间片单，不自动选片，不写个人片单，不泄露路径")
        await a.call("room.remove", id=2)
        await synced_list([1], [2])
        trash = await b.call("room.trash_list")
        assert trash["items"][0]["id"] == 2 and tmp not in str(trash)
        await b.call("room.trash_restore", id=2)
        await synced_list([1, 2])
        assert not room.current and not b.mpv.loads
        await a.call("room.add", input="https://example.org/view/52", to=1)
        await synced_list([1, 3, 2])
        await b.call("room.collect", id=3)
        assert b.bridge.store.page()["items"][0]["uri"] == "https://example.org/view/52"
        saved = b.bridge.store.page()["items"][0]["id"]
        result = await b.entry.ask("queue.remove", id=saved)
        assert result["data"]["trash_id"] == saved
        assert not (await b.entry.ask("queue.trash.list"))["ok"]
        trash = await b.bridge.command("queue.trash.list", {}, "entry:desktop")
        assert [it["id"] for it in trash["items"]] == [saved]
        assert not a.bridge.store.page()["items"] and not room.trash
        await b.bridge.command("queue.trash.restore", {"id": saved}, "entry:desktop")
        await a.call("room.remove", id=1)
        await a.call("room.remove", id=3)
        await synced_list([2], [1, 3])
        await b.call("room.trash_restore", id=1)
        await b.call("room.trash_restore", id=3)
        await synced_list([1, 3, 2])
        assert not room.current and not a.mpv.loads and not b.mpv.loads
        await a.call("room.remove", id=3)
        await synced_list([1, 2], [3])
        await a.call("room.trash_clear")
        await synced_list([1, 2])
        assert b.bridge.store.page()["items"] and not a.bridge.store.page()["items"]
        print("通过  房间精确插入、收藏、按原位恢复、清空回收站不影响个人片单")
        await a.call("room.select", id=1)
        assert await until(lambda: a.comp._on_current() and b.comp.get_ui_state()["waiting"])
        assert not b.mpv.loads and not b.comp.loading
        assert not (await b.call("playlist"))["items"][0]["played"]
        await b.call("room.back")
        assert await until(lambda: b.comp._on_current() and not b.comp.after_load)
        await asyncio.sleep(0.15)
        rev = room.rev
        # Two users press Right twice before any reply can arrive.
        replies = await asyncio.gather(*(c.entry.start("control.seek", pos=5, mode="relative")
                                         for c in (a, b, a, b)))
        assert all(r["ok"] for r in replies), replies
        assert await until(lambda: room.rev == rev + 2 and all(abs((c.pos() or 0) - 10) < 0.1 for c in (a, b)))
        await asyncio.sleep(1.2)
        assert room.rev == rev + 2 and room.pos == 10
        print("通过  双方根据相同进度各快进两次，共前进 10 秒")
        await asyncio.gather(*(a.entry.start("control.seek", pos=5, mode="relative") for _ in range(3)))
        assert await until(lambda: room.pos == 25 and abs(b.pos() - 25) < .1)
        print("通过  同一人连按三次快进累计 15 秒")
        await a.entry.ask("control.play")
        assert await until(lambda: not room.paused and not b.paused())
        late = await join("Late")
        assert late.comp.get_ui_state()["waiting"] and not late.mpv.loads
        assert [it["played"] for it in (await late.call("playlist"))["items"]] == [True, False]
        print("通过  实际开播才标记已播，新入房成员能看到标记，不加载影片")
        await a.call("room.private")
        await a.entry.ask("control.seek", pos=16)
        assert await until(lambda: a.comp._review and a.comp._review["gap"] > 3)
        await a.call("room.catchup", id="1")
        await b.entry.ask("control.seek", pos=38)
        assert await until(lambda: a.comp._chase and a.comp._review["gap"] > 15)
        await b.entry.ask("control.pause")
        assert await until(lambda: a.comp._review and a.comp._review["paused"])
        assert await until(lambda: not a.comp.private and a.paused() and abs(a.pos() - b.pos()) < .31, 15)
        assert a.mpv.props["speed"] == 1 and abs(b.pos() - room.pos) < .31
        print("通过  追赶时对方快进再暂停，重新计算、恢复 1× 并对齐")
        await a.entry.ask("control.rate", rate=1.5)
        assert await until(lambda: a.comp.private and a.mpv.props["speed"] == 1.5)
        await a.call("room.back")
        assert await until(lambda: not a.comp.private and a.mpv.props["speed"] == 1)
        await a.entry.ask("control.rate", scope="room", rate=1.5)
        assert await until(lambda: room.rate == 1.5 and a.mpv.props["speed"] == b.mpv.props["speed"] == 1.5)
        await b.entry.ask("control.seek", pos=room.pos + 1.8, scope="personal")
        assert await until(lambda: b.comp._review and b.comp._review["direction"] == "ahead")
        await b.call("room.wait_sync", id="1")
        assert b.comp._review["waiting"] and b.paused()
        await a.entry.ask("control.play")
        assert await until(lambda: not b.comp.private and not b.paused() and abs(a.pos() - b.pos()) <= .31, 6)
        assert b.mpv.props["speed"] == 1.5
        print("通过  个人领先，暂停等待 1.5× 房间追上，按房间速度回归")
        await a.entry.ask("control.pause")
        assert await until(lambda: a.paused() and b.paused())
        await a.call("room.control_mode", mode="host")
        assert await until(lambda: not b.comp.get_ui_state()["can_control"])
        rev = room.rev
        result = await b.entry.ask("control.seek", scope="room", pos=1)
        assert not result["ok"]
        b.comp.net.send({"t": "ctl", "op": "play", "pos": 100})
        b.comp.net.send({"t": "pl_select", "id": 2})
        await asyncio.sleep(.6)
        assert room.rev == rev and room.paused and room.current == 1
        await a.call("room.control_mode", mode="free")
        assert await until(lambda: b.comp.get_ui_state()["can_control"])
        print("通过  禁止未授权的房间跳转、播放和换片，解锁后恢复")
        await a.call("room.select", id=2)
        assert await until(lambda: all(c.comp.loaded_item == 2 for c in (a, b)))
        b.comp.net.send({"t": "ctl", "item": 1, "op": "seek", "pos": 75})
        await asyncio.sleep(.6)
        assert room.current == 2 and room.pos == 0 and late.comp.waiting and not late.mpv.loads
        for client in (a, b, late):
            page = await client.call("playlist")
            assert [(i["id"], i["played"]) for i in page["items"]] == [(1, True), (2, False)], page
        assert not any(i["played"] for i in b.bridge.store.page()["items"])
        print("通过  换片后同看和等候成员都能看到前一部已播、当前未播，个人片单不受影响")
        print("通过  个人变速再回房，换片后忽略旧片指令，等候者保持空闲")
        await late.call("room.ready", ready=True)
        assert await until(lambda: late.comp._on_current())
        assert late.comp.loaded_item == 2
        print("通过  等候者主动准备后加载当前影片")
        await a.bridge.command("desktop.preferences", {"end": "stay", "follow": "manual"}, "entry:desktop")
        assert a.comp.follow_pref == "manual" and a.bridge.end_pref == "stay"
        await a.entry.ask("control.seek", pos=198)
        assert await until(lambda: (b.pos() or 0) > 197 and (late.pos() or 0) > 197)
        await a.call("room.private")
        await b.entry.ask("control.play")
        assert await until(lambda: room.ended and room.paused, 6)
        assert room.current == 2 and room.pos == 200 and a.comp.private
        def finished(client):
            return client.comp.get_ui_state()["playback"].get("ended")
        assert await until(lambda: finished(b) and finished(late))
        assert not finished(a), "a personal replay must not receive a shared end card"
        await b.entry.ask("control.play")
        assert await until(lambda: not room.ended and not b.paused() and not late.paused() and b.pos() < 3)
        assert a.comp.private and a.paused()
        assert not any(finished(c) for c in (a, b, late))
        print("通过  房主个人回看期间，其他人正常停在片尾，重播从头开始")
        await a.call("room.control_mode", mode="host")
        assert await until(lambda: not b.comp.get_ui_state()["can_control"])
        await a.call("room.disconnect")
        assert await until(lambda: b.comp.get_ui_state()["is_host"] and late.comp.owner == "Bob")
        assert not late.comp.get_ui_state()["can_control"]
        await b.bridge.command("desktop.preferences", {"end": "next", "follow": "always"}, "entry:desktop")
        assert b.comp.follow_pref == "always" and b.bridge.end_pref == "next"
        await b.call("room.select", id=1)
        assert await until(lambda: all(c.comp.current == 1 and c.comp._on_current()
                                      and not c.comp.after_load and c.pos() is not None
                                      for c in (b, late)))
        await b.entry.ask("control.seek", pos=198)
        assert await until(lambda: (b.pos() or 0) > 197 and (late.pos() or 0) > 197)
        await b.entry.ask("control.play")
        assert await until(lambda: room.current == 2 and not b.paused() and not late.paused()
                           and b.comp._on_current() and late.comp._on_current()
                           and late.pos() is not None and late.pos() < 3, 6)
        assert not room.ended and not room.paused and room.owner.name == "Bob"
        print("通过  独立服务器转交房主权限，片尾自动连播只换一部")
        # Two clips have the same hidden name. The guest only has the older one.
        def edition(client):
            path = Path(client.dir) / "新版本" / "a.mkv"
            path.parent.mkdir()
            path.write_bytes(b"v" * 2345)
            client.mpv.files[str(path)] = 215.0
            return str(path)

        newer = edition(b)
        before = len(late.mpv.loads)
        await b.call("room.add_files", files=[newer])
        assert await until(lambda: any(it.get("size") == 2345 for it in b.comp.items))
        new_id = next(it["id"] for it in b.comp.items if it.get("size") == 2345)
        await b.call("room.select", id=new_id)
        assert await until(lambda: late.comp.missing == new_id and b.comp._on_current()
                           and b.mpv.props["path"] == newer), (
                               new_id, room.current, late.comp.missing, b.comp.missing,
                               b.comp._on_current(), b.mpv.props["path"] == newer)
        assert len(late.mpv.loads) == before
        assert "a.mkv" not in str(room.items) and "新版本" not in str(room.items)
        failure = await late.entry.ask("plugin.call", plugin_id="sync", action="room.collect", args={"id": new_id})
        assert not failure["ok"] and failure["error"]["code"] == "INVALID_MEDIA"
        matching = edition(late)
        assert (await late.call("room.rescan"))["found"]
        assert await until(lambda: late.comp._on_current() and late.mpv.props["path"] == matching)
        result = await late.call("room.collect", id=new_id)
        exported = late.bridge.store.page()["items"]
        assert all("local_path" not in it for it in exported) and "新版本" not in str(result)
        assert any(late.bridge.store.get(it["id"]).get("local_path") == matching for it in exported)
        print("通过  同名不同版本仅匹配字节数相同的本地文件，缺片不误播，补齐后可重扫和收藏")
    finally:
        for e in entries:
            e.close()
        for c in clients:
            await c.stop()
        proxy.close()
        await proxy.wait_closed()
        await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-room-actions-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(main(tmp))
