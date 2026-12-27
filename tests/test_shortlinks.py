"""A slow b23.tv lookup must not serialize the rest of the real local bridge.

The only artificial delay here is inside the blocking URL resolver. The mpv
peer is simulated, the control pipe, room server and chat transport are real.
Run with --measure to print measurements on an older checkout too.
"""
import asyncio
from contextlib import ExitStack
from statistics import median
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from test_bridge import entry_for, BV, YT, code
from test_integration import Client, Server, until
from yqk.media import normalize_url

SHORT = "https://b23.tv/offline-test"
DELAY = .8


class Lookup:
    def __init__(self):
        self.wait = threading.Event()
        self.called = threading.Event()
        self.finished = threading.Event()
        self.target = BV

    def __call__(self, url):
        self.called.set()
        self.wait.wait(DELAY)
        self.finished.set()
        return self.target


async def test(tmp):
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    clients, pipes = [], []
    measures = {}
    async def join(name):
        c = Client(name, tmp, server.port, None, {"clip.mkv": 180}, control=True, auto_connect="no")
        await c.start()
        clients.append(c)
        c.comp._desktop = True
        e = await entry_for(c)
        pipes.append(e)

        def request(action, **kw):
            return e.start("plugin.call", plugin_id="sync", action="room." + action, args=kw)
        c.call, c.e = request, e
        assert (await request("connect"))["ok"]
        assert await until(lambda: c.comp.entered)
        return c

    def stalled(stack):
        resolver = Lookup()
        for module in ("yqk.bridge", "yqk.plugins.sync"):
            stack.enter_context(patch(module + ".expand_short_url", resolver, create=True))
        stack.callback(resolver.wait.set)
        return resolver

    try:
        a, b = await join("Local"), await join("Peer")
        item = (await a.e.ask("queue.add", items=[{"input": SHORT}]))["data"]["ids"][0]
        assert a.comp._room_session and b.comp._room_session
        with ExitStack() as stack:
            hold = stalled(stack)
            stack.enter_context(patch("yqk.bridge.LINK_WORKERS", 1))
            first = a.e.start("open", input=SHORT)
            assert await until(hold.called.is_set)
            second = a.e.start("open", input=SHORT)
            assert code(await first) == "LOAD_FAILED"
            assert len(a.bridge._short_reads) == 1
            hold.wait.set()
            assert (await second)["ok"]
            assert a.mpv.loads[-1] == normalize_url(hold.target)
        print("通过  相同短链共用在途解析，取消旧播放不影响新请求")
        for kind in ("open", "add", "share"):
            samples = []
            for n in range(3):
                with ExitStack() as stack:
                    hold = stalled(stack)
                    hold.target = BV + "?p=" + str(1 + n + (3 if kind == "share" else 0))
                    if kind == "open":
                        result = a.e.start("open", input=SHORT)
                    elif kind == "add":
                        result = a.call("add", input=SHORT, play=False)
                    else:
                        result = a.call("share", item_id=item, play_now=False)
                    assert await until(hold.called.is_set)
                    token = "text-%s-%s" % (kind, n)
                    start = time.monotonic()
                    assert (await a.call("chat", text=token))["ok"]
                    samples.append(round(1000 * (time.monotonic() - start), 1))
                    assert await until(lambda: any(x.get("text") == token for x in b.comp._chat_log))
                    if "--measure" not in sys.argv:
                        assert not result.done() and not hold.finished.is_set(), "control pipe blocked by " + kind
                    assert (await result)["ok"]
            measures[kind] = median(samples)
            print(kind, "chat ack ms", samples, "median", measures[kind])
        assert await until(lambda: len(b.comp.items) == 6)
        assert [x.get("uri") for x in b.comp.items] == [normalize_url(BV + "?p=" + str(i)) for i in range(1, 7)]
        assert not b.mpv.loads
        if "--measure" in sys.argv:
            return

        with ExitStack() as stack:
            hold = stalled(stack)
            before = len(a.mpv.loads)
            pending = a.e.start("open", input=SHORT)
            assert await until(hold.called.is_set)
            assert (await a.e.ask("open", input=YT))["ok"]
            assert code(await pending) == "LOAD_FAILED"
            hold.wait.set()
            assert await until(hold.finished.is_set)
            await asyncio.sleep(.1)
            assert a.mpv.loads[before:] == [YT], "retired resolution changed the new video"
        print("通过  切片取消未完成的短链接，迟到结果不会再播")

        with ExitStack() as stack:
            hold = stalled(stack)
            pending = b.call("add", input=SHORT, play=True)
            assert await until(hold.called.is_set)
            assert (await a.call("control_mode", mode="host"))["ok"]
            assert await until(lambda: b.comp.control_mode == "host")
            hold.wait.set()
            assert code(await pending) == "FORBIDDEN"
            assert (await a.call("control_mode", mode="free"))["ok"]
            assert await until(lambda: b.comp.control_mode == "free")
            assert b.comp.current is None
        print("通过  解析期间房主锁定控制，已发起的短链接不能切换全房影片")

        with ExitStack() as stack:
            hold = stalled(stack)
            stack.enter_context(patch("yqk.bridge.LINK_TIMEOUT", .12))
            stack.enter_context(patch("yqk.bridge.LINK_WORKERS", 1))
            pending = a.e.start("open", input=SHORT)
            assert await until(hold.called.is_set)
            assert code(await pending) == "LOAD_TIMEOUT"
            assert code(await a.call("add", input=SHORT)) == "BUSY"
            assert (await a.e.ask("queue.list"))["ok"]
            hold.wait.set()
            assert await until(lambda: not a.bridge._short_reads)
            assert a.mpv.loads[-1] == YT
        print("通过  解析超时仍限制在途线程数，延迟结果不触发播放")

        with ExitStack() as stack:
            hold = stalled(stack)
            hold.target = "https://unknown.invalid/private"
            hold.wait.set()
            result = await a.e.ask("queue.add", items=[{"input": SHORT}], select=True)
            assert code(result) == "UNTRUSTED_DOMAIN" and result["error"]["host"] == "unknown.invalid"
            assert a.mpv.loads[-1] == YT
        print("通过  兼容旧版加入并点播请求，陌生跳转目标仍先请求确认")

        with ExitStack() as stack:
            hold = stalled(stack)
            pending = a.call("share", item_id=item, play_now=False)
            assert await until(hold.called.is_set)
            assert (await a.e.ask("queue.remove", id=item))["ok"]
            hold.wait.set()
            assert code(await pending) == "STALE_MEDIA"
        print("通过  等待解析时删除的个人条目不会再分享到房间")

        with ExitStack() as stack:
            hold = stalled(stack)
            pending = a.call("add", input=SHORT)
            assert await until(hold.called.is_set)
            assert (await a.call("leave"))["ok"]
            assert (await a.call("connect"))["ok"]
            assert await until(lambda: a.comp.entered)
            hold.wait.set()
            assert code(await pending) == "STALE_ROOM"
            await asyncio.sleep(.2)
            assert len(b.comp.items) == 6 and len(a.comp.items) == 6
        print("通过  断开再进同名房间，旧的短链接投放自动取消")
    finally:
        for e in pipes:
            e.close()
        for client in clients:
            await client.stop()
        await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-links-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(test(tmp))
