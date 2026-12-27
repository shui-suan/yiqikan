"""Control queue behavior during a delayed room media lookup.

The real file finder searches in isolated test directories. The delay models
waiting for a disk. The room, chat, control channel and stores are real. The
two local mpv peers are simulated. --measure also works on the previous build.
"""
import asyncio
from contextlib import contextmanager
import statistics
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from test_bridge import code, entry_for
from test_integration import Client, Server, until

DELAY = .8


@contextmanager
def waiting_for_disk(client):
    find = client.comp.finder.find
    entered = threading.Event()
    gate = threading.Event()
    finished = threading.Event()

    def slow(name, size=None):
        if not entered.is_set():
            entered.set()
            gate.wait(DELAY)
        try:
            return find(name, size)
        finally:
            finished.set()

    with patch.object(client.comp.finder, "find", slow):
        try:
            yield entered, gate, finished
        finally:
            gate.set()


async def test(tmp):
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    clients, pipes = [], []

    async def join(name):
        c = Client(name, tmp, server.port, None, {"a.mkv": 120, "b.mkv": 140}, control=True,
                   auto_connect="no", filename_privacy="hash")
        await c.start()
        clients.append(c)
        # Client.start() sees the Lua handshake before the sync plugin is registered.
        assert await until(lambda: c.comp is not None), "room plugin did not start"
        c.comp._desktop = True
        e = await entry_for(c)
        pipes.append(e)

        def call(action, **kw):
            return e.start("plugin.call", plugin_id="sync", action="room." + action, args=kw)
        c.call, c.e = call, e
        assert (await call("connect"))["ok"] and await until(lambda: c.comp.entered)
        return c

    async def selected(uid):
        return await until(lambda: b.comp.current == uid and b.comp._on_current() and not b.comp.after_load)

    try:
        a, b = await join("Owner"), await join("Guest")
        assert (await a.call("add_files", files=[a.path("a.mkv"), a.path("b.mkv")]))["ok"]
        assert await until(lambda: len(b.comp.items) == len(a.comp.items) == 2)
        assert (await a.call("select", id=1))["ok"]
        assert await until(lambda: b.comp.current == 1 and a.comp._on_current())
        assert b.comp.waiting
        samples = []
        for n in range(3):
            with waiting_for_disk(b) as (entered, gate, finished):
                if not n:
                    request = b.call("back")
                else:
                    request = a.call("select", id=n % 2 + 1)
                assert await until(entered.is_set)
                label = "scan-%d" % n
                start = time.monotonic()
                answer = await b.call("chat", text=label)
                samples.append(round((time.monotonic() - start) * 1000, 1))
                assert answer["ok"]
                assert await until(lambda: any(x.get("text") == label for x in a.comp._chat_log))
                if "--measure" not in sys.argv:
                    assert not finished.is_set(), "chat waited for the disk"
                    assert b.comp.get_ui_state()["loading"]
                    with patch.object(b.comp.net, "send") as send:
                        b.comp._report(80)
                        report = send.call_args.args[0]
                        assert report["loading"] == n % 2 + 1
                        assert report["file"] is None and report["pos"] is None
                assert (await request)["ok"]
                assert await selected(n % 2 + 1)
                assert not b.comp.get_ui_state()["loading"]
        print("file lookup, chat ack ms", samples, "median", statistics.median(samples))
        if "--measure" in sys.argv:
            return

        before = len(b.mpv.loads)
        with waiting_for_disk(b) as (entered, gate, finished):
            assert (await a.call("select", id=2))["ok"] and await until(entered.is_set)
            assert (await b.call("private"))["ok"] and not finished.is_set()
            gate.set()
            assert await until(finished.is_set)
            await asyncio.sleep(.1)
            assert b.comp.private and not b.comp.get_ui_state()["loading"]
            assert len(b.mpv.loads) == before and b.mpv.props["path"] == b.path("a.mkv")
        print("通过  慢查找期间选择自己看，不会被迟到的结果拉回房间")

        with waiting_for_disk(b) as (entered, gate, finished):
            assert (await b.call("back"))["ok"] and await until(entered.is_set)
            assert (await a.call("select", id=1))["ok"]
            assert await selected(1) and not finished.is_set()
            gate.set()
            assert await until(finished.is_set)
            await asyncio.sleep(.1)
            assert len(b.mpv.loads) == before
        print("通过  慢查找期间房间改回原片，不再闪播旧的查找结果")

        with patch("yqk.plugins.room_lookup.TIMEOUT", .24), waiting_for_disk(b) as (entered, gate, finished):
            assert (await a.call("select", id=2))["ok"] and await until(entered.is_set)
            first, second = b.call("rescan"), b.call("rescan")
            for request in [first, second]:
                assert (await request)["data"] == {"found": False}
            assert b.comp.missing == 2 and not finished.is_set()
            assert not b.comp.get_ui_state()["loading"]
            gate.set()
            assert await until(finished.is_set)
            await asyncio.sleep(.1)
            assert len(b.mpv.loads) == before
        assert (await b.call("rescan"))["data"]["found"] and await selected(2)
        print("通过  重扫合并等待，超时后忽略旧结果，用户重试只加载一次")
        assert len(b.mpv.loads) == before + 1

        with patch("yqk.plugins.room_lookup.TIMEOUT", .24), waiting_for_disk(b) as (entered, gate, finished):
            group = [b.call("collect", id=1) for _ in range(5)]
            assert await until(entered.is_set)
            assert code(await group[-1]) == "BUSY"
            for request in group[:-1]:
                assert code(await request) == "LOAD_TIMEOUT"
            assert not finished.is_set()
            gate.set()
            assert await until(finished.is_set)
            await asyncio.sleep(.1)
            assert not b.bridge.store.load()["items"]
        print("通过  限制等待的收藏数量，超时不会写入本机片单")

        with waiting_for_disk(b) as (entered, gate, finished):
            request = b.call("collect", id=1)
            assert await until(entered.is_set)
            assert (await b.call("leave"))["ok"]
            assert not finished.is_set()
            gate.set()
            assert code(await request) == "STALE_ROOM"
            assert not b.bridge.store.load()["items"]
        print("通过  收藏期间退出房间，个人片单保持原样")
    finally:
        for e in pipes:
            e.close()
        for c in clients:
            await c.stop()
        await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-scan-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(test(tmp))
