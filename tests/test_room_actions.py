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
        # FakeMpv reports a file-size of 1000. Replay checks the size as well as the name.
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
        await a.call("room.add_files", files=[a.path("a.mkv"), a.path("b.mkv")])
        assert await until(lambda: len(b.comp.items) == 2)
        assert not room.current and not a.comp.current and not a.mpv.loads and not b.mpv.loads
        assert not a.bridge.store.page()["items"]
        assert tmp not in str(room.items) and "a.mkv" not in str(room.items)
        assert not any(it["played"] for it in (await b.call("playlist"))["items"])
        print("通过  批量入房间片单，不自动选片，不写个人片单，不泄露路径")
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
        assert await until(lambda: room.rev == rev + 4 and all(abs((c.pos() or 0) - 20) < 0.1 for c in (a, b)))
        await asyncio.sleep(1.2)
        assert room.rev == rev + 4 and room.pos == 20
        print("通过  双方连续快进四次，准确累加到 20 秒，缓冲回执不反向改进度")
        a.mpv.user_pause(False)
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
        b.mpv.user_pause(True)
        assert await until(lambda: a.comp._review and a.comp._review["paused"])
        assert await until(lambda: not a.comp.private and a.paused() and abs(a.pos() - b.pos()) < .31, 15)
        assert a.mpv.props["speed"] == 1 and abs(b.pos() - room.pos) < .31
        print("通过  追赶时对方快进再暂停，重新计算、恢复 1× 并对齐")
        await a.entry.ask("control.rate", rate=1.5)
        assert await until(lambda: a.comp.private and a.mpv.props["speed"] == 1.5)
        await a.call("room.back")
        assert await until(lambda: not a.comp.private and a.mpv.props["speed"] == 1)
        await a.call("room.select", id=2)
        assert await until(lambda: all(c.comp.loaded_item == 2 for c in (a, b)))
        b.comp.net.send({"t": "ctl", "item": 1, "op": "seek", "pos": 75})
        await asyncio.sleep(.6)
        assert room.current == 2 and room.pos == 0 and late.comp.waiting and not late.mpv.loads
        print("通过  个人变速再回房，换片后忽略旧片指令，等候者保持空闲")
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
