# -*- coding: utf-8 -*-
"""End-to-end test: real server + real companions + fake mpv instances.

Run:  python3 tests/test_integration.py
"""
import shutil
import asyncio
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from fake_mpv import FakeMpv  # noqa: E402
from yqk.bridge import Bridge, parse_time  # noqa: E402
from yqk.config import Config  # noqa: E402
from yqk.media import normalize_url  # noqa: E402
from yqk.server import Server  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
PASSED = []


def check(cond, what):
    if not cond:
        raise AssertionError("FAIL: " + what)
    PASSED.append(what)
    print("ok  " + what)


async def until(cond, timeout=5.0, step=0.05):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        await asyncio.sleep(step)
    return cond()


class Client:
    def __init__(self, name, tmp, port, media, files, control=False, **cfg):
        self.name = name
        self.dir = os.path.join(tmp, name)
        os.makedirs(self.dir, exist_ok=True)
        self.files = {}
        for fn, dur in files.items():
            p = os.path.join(self.dir, fn)
            with open(p, "wb") as f:
                f.write(b"x" * 10)
            self.files[p] = dur
        self.mpv = FakeMpv(os.path.join(tmp, name + ".sock"), self.files)
        values = {"server": "127.0.0.1:%d" % port, "name": name, "room": "r1",
                  "media_dirs": self.dir, "auto_connect": "yes", "password": "pw", "plugins": "sync"}
        values.update(cfg)
        # run-time files (personal list, instance list) stay inside the test folder
        self.bridge = Bridge(self.mpv.sock_path, Config(values), lua_name="yiqikan",
                             data_dir=os.path.join(self.dir, "state"), control=control)
        self.task = None

    @property
    def comp(self):
        """The room plugin."""
        return self.bridge.plugins.get("sync")

    @property
    def panel(self):
        return self.bridge.plugins.get("panel")

    async def start(self):
        await self.mpv.start()
        self.task = asyncio.ensure_future(self.bridge.run())
        await until(lambda: self.mpv.lua_msgs)          # connected

    async def stop(self):
        """Closing the fake mpv makes the companion shut down by itself."""
        await self.mpv.stop()
        self.bridge.mpv.close()
        done, _ = await asyncio.wait([self.task], timeout=5)
        if not done:
            self.task.cancel()

    def path(self, fn):
        return os.path.join(self.dir, fn)

    def pos(self):
        return self.mpv.time_pos()

    def paused(self):
        return bool(self.mpv.props["pause"])

    def chat(self, text):
        self.mpv.lua_message({"cmd": "chat", "text": text})


async def start_lag_proxy(target_port, delay, jitter):
    """TCP proxy that delays every chunk by delay+random jitter, in order."""
    import random

    async def pump(reader, writer):
        q = asyncio.Queue()

        async def sender():
            while True:
                due, data = await q.get()
                if data is None:
                    break
                wait = due - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                writer.write(data)
                await writer.drain()
            writer.close()

        task = asyncio.ensure_future(sender())
        last_due = 0.0
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                last_due = max(last_due, time.monotonic() + delay + random.uniform(0, jitter))
                q.put_nowait((last_due, data))
        finally:
            q.put_nowait((0, None))
            await task

    async def handle(cr, cw):
        sr, sw = await asyncio.open_connection("127.0.0.1", target_port)
        await asyncio.gather(pump(cr, sw), pump(sr, cw), return_exceptions=True)

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    return srv, srv.sockets[0].getsockname()[1]


def spread(clients):
    ps = [c.pos() for c in clients]
    if any(p is None for p in ps):
        return 999
    return max(ps) - min(ps)


async def main():
    # ---------------------------------------------------------- unit checks
    check(normalize_url("https://www.bilibili.com/video/BV17Ky6zqETA/?spm_id_from=333.788&vd_source=abc&p=10")
          == "https://www.bilibili.com/video/BV17Ky6zqETA/?p=10", "bilibili url keeps p, drops tracking")
    check(normalize_url("https://m.bilibili.com/video/bv17Ky6zqETA?p=1")
          == "https://www.bilibili.com/video/BV17Ky6zqETA/", "bilibili mobile url, p=1 dropped")
    check(normalize_url("https://youtu.be/dQw4w9WgXcQ?si=xyz") == "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
          "youtu.be normalised")
    check(normalize_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=30&feature=share")
          == "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube watch normalised")
    check(parse_time("1:02:03", 0) == 3723 and parse_time("+30", 100) == 130 and parse_time("x", 0) is None,
          "time parsing")

    tmp = tempfile.mkdtemp(prefix="yqk")
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    port = server.port
    lag = float(os.environ.get("YQK_LATENCY", "0"))
    if lag:
        _proxy, port = await start_lag_proxy(server.port, lag, lag / 4)
        print("(network latency %.0f ms each way + jitter)" % (lag * 1000))

    common = {"movie.mkv": 1000.0, "ep2.mkv": 1000.0, "short.mkv": 2.5, "after.mkv": 1000.0}
    A = Client("A", tmp, port, None, common, share_opened_files="yes")
    B = Client("B", tmp, port, None, common)
    C = Client("C", tmp, port, None, {"movie.mkv": 1000.0, "short.mkv": 2.5, "after.mkv": 1000.0})
    allc = [A, B, C]
    for c in allc:
        await c.start()
    check(await until(lambda: all(c.comp and c.comp._in_room() for c in allc)), "three clients joined")
    check(await until(lambda: len(A.comp.members) == 3), "member list has 3 people")

    # ------------------------------------------------- local file + readiness
    A.mpv.user_load(A.path("movie.mkv"))
    check(await until(lambda: B.mpv.props["path"] == B.path("movie.mkv")
                      and C.mpv.props["path"] == C.path("movie.mkv")), "local file found in friends' media folders")
    check(await until(lambda: all(c.paused() for c in allc) and A.comp.loaded_item == A.comp.current),
          "new item starts paused for everyone")
    check(A.comp.items and A.comp.items[0]["name"] == "movie.mkv" and A.comp.items[0].get("size") == 10,
          "shared item carries name and size, not a path")
    check(await until(lambda: all(A.comp.members.get(n, {}).get("item") == A.comp.current for n in "ABC"), 3),
          "everyone reports having the current item")

    A.mpv.user_pause(False)
    check(await until(lambda: any("还在等" in t for t in A.mpv.lua_texts())), "A unpauses -> told to wait for others")
    check(await until(lambda: A.paused()), "A re-paused while others not ready")
    check(await until(lambda: B.comp.members.get("A", {}).get("ready") and
                      C.comp.members.get("A", {}).get("ready")), "A's ready state visible before B plays")
    B.mpv.user_pause(False)
    check(await until(lambda: any("还在等：C" in t for t in B.mpv.lua_texts())), "B waits only for C")
    check(await until(lambda: C.comp.members.get("B", {}).get("ready")),
          "B's ready state visible before C plays")
    C.mpv.user_pause(False)
    check(await until(lambda: not any(c.paused() for c in allc), 3), "last person ready -> everyone plays")
    if lag:
        print("   first positions (seconds)", [round(c.pos(), 3) for c in allc])
    await asyncio.sleep(2.0)
    if lag:
        print("   after 2s (seconds)", [round(c.pos(), 3) for c in allc])
    check(spread(allc) < 0.3, "positions agree while playing (spread %.3f s)" % spread(allc))

    # --------------------------------------------------------------- seeking
    B.mpv.user_seek(100.0)
    check(await until(lambda: spread(allc) < 0.4 and abs(A.pos() - 100) < 1.5, 3), "B's seek followed by everyone")
    check(await until(lambda: any("B 跳转到" in t for t in A.mpv.lua_texts())), "seek notice shown")
    check(not any(c.paused() for c in allc), "still playing after seek")

    # ------------------------------------------------------------- desync
    await asyncio.sleep(1.5)
    C.mpv.drift(+2.5)
    check(await until(lambda: abs(C.mpv.props["speed"] - 0.95) < 1e-6, 4), "C ahead by 2.5 s -> slowed to 0.95x")
    check(A.mpv.props["speed"] == 1.0 and B.mpv.props["speed"] == 1.0, "others keep normal speed")
    C.mpv.drift(+4.0)
    check(await until(lambda: any("已回退" in t for t in C.mpv.lua_texts()), 4), "C ahead by 6+ s -> rewound")
    check(await until(lambda: spread(allc) < 0.6, 3), "back in sync after rewind (spread %.2f)" % spread(allc))
    check(await until(lambda: C.mpv.props["speed"] == 1.0, 3), "speed restored after rewind")

    # -------------------------------------------------------------- pausing
    C.mpv.user_pause(True)
    check(await until(lambda: all(c.paused() for c in allc), 3), "C pauses -> everyone pauses")
    await asyncio.sleep(0.5)
    check(spread(allc) < 0.35, "paused at the same position (spread %.3f)" % spread(allc))
    check(not C.comp.ready, "pausing sets you not ready (Syncplay behaviour)")

    # ----------------------------------------------------------------- chat
    B.chat("你好 {\\b1}")
    check(await until(lambda: any(p.get("from") == "B" and p.get("text") == "你好 {\\b1}"
                                  for n, p in A.mpv.lua_msgs if n == "chat")), "chat delivered")
    A.chat("/nosuchcmd")
    check(await until(lambda: any("没有这个命令" in t for t in A.mpv.lua_texts())), "unknown command reported")

    # ------------------------------------------- playlist, missing file
    A.chat("/add " + A.path("ep2.mkv"))
    check(await until(lambda: len(B.comp.items) == 2), "item added to shared playlist")
    A.chat("/next")
    check(await until(lambda: B.mpv.props["path"] == B.path("ep2.mkv")), "next item loaded for B")
    check(await until(lambda: any("找不到文件：ep2.mkv" in t for t in C.mpv.lua_texts())), "C told the file is missing")
    check(C.comp.missing == C.comp.current, "C marked as missing current item")
    A.chat("/pl")
    check(await until(lambda: any(n == "panel" and any("ep2.mkv" in l for l in p["lines"]) for n, p in A.mpv.lua_msgs)),
          "playlist panel shows items")
    A.mpv.lua_message({"cmd": "key", "name": "status"})
    check(await until(lambda: any(n == "panel" and p["title"] == "房间状态" for n, p in A.mpv.lua_msgs)), "status panel")

    # ------------------------------------------------------- online videos
    A.chat("/addplay https://evil.example.com/video/1")
    check(await until(lambda: any("不在信任列表" in t for t in B.mpv.lua_texts())), "untrusted site not auto-loaded")
    check("https://evil.example.com/video/1" not in B.mpv.loads, "B did not load untrusted url")
    B.chat("/trust")
    check(await until(lambda: "https://evil.example.com/video/1" in B.mpv.loads), "/trust loads it")
    A.chat("/addplay https://www.bilibili.com/video/BV17Ky6zqETA/?spm_id_from=333.788&p=3")
    url = "https://www.bilibili.com/video/BV17Ky6zqETA/?p=3"
    check(await until(lambda: all(c.mpv.props["path"] == url for c in allc), 4), "trusted bilibili url loaded by all")
    check(await until(lambda: any(it.get("title", "").startswith("Title of") for it in B.comp.items)),
          "title filled in from mpv media-title")

    # -------------------------------------------------- end of file -> next
    A.chat("/add " + A.path("short.mkv"))
    A.chat("/add " + A.path("after.mkv"))
    await until(lambda: len(A.comp.items) == 5)
    short = next(it for it in A.comp.items if it.get("name") == "short.mkv")
    A.chat("/sel %d" % (A.comp.items.index(short) + 1))
    check(await until(lambda: all(c.mpv.props["path"] == c.path("short.mkv") for c in allc), 4), "short file selected")
    await until(lambda: all(c.comp.synced for c in allc), 3)
    for c in allc:
        c.mpv.user_pause(False)
        await asyncio.sleep(0.25)
    check(await until(lambda: all(c.mpv.props["path"] == c.path("after.mkv") for c in allc), 8),
          "end of file moves the room to the next item")

    # ---------------------------------------------------------- reconnect
    old_members = set(B.comp.members)
    A.comp.net.writer.transport.abort()
    check(await until(lambda: not A.comp._in_room(), 3), "A lost connection")
    check(await until(lambda: A.comp._in_room(), 8), "A reconnected by itself")
    await asyncio.sleep(0.5)
    check(set(B.comp.members) == old_members, "no duplicate member after reconnect")
    check(A.comp.loaded_item == A.comp.current, "A kept its file after reconnect")

    # ---------------------------------------------------------- bad password
    D = Client("D", tmp, port, None, {}, password="wrong")
    await D.start()
    check(await until(lambda: any("密码错误" in t for t in D.mpv.lua_texts()), 4), "wrong password rejected")
    check(D.comp.net is None, "no retry loop after bad password")

    # ------------------------------------------------- built-in server (host)
    E = Client("E", tmp, port, None, {}, auto_connect="no", host_password="pw2")
    await E.start()
    await asyncio.sleep(0.3)
    E.chat("/server start 0")
    check(await until(lambda: E.comp and E.comp.local_server is not None and E.comp._in_room(), 5),
          "/server start hosts a server and joins it")
    check(any(n == "panel" and "本机服务器" in p["title"] for n, p in E.mpv.lua_msgs), "address panel shown")
    F = Client("F", tmp, E.comp.local_server.port, None, {}, password="pw2", room="r1")
    await F.start()
    check(await until(lambda: len(E.comp.members) == 2), "a friend can join the hosted server")

    print("\nALL %d CHECKS PASSED" % len(PASSED))
    for c in allc + [D, E, F]:
        await c.stop()
    await server.stop()
    await asyncio.sleep(0.2)        # let Windows finish closing the pipes
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
