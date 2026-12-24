# -*- coding: utf-8 -*-
"""Test14 多人场景：真服务器 + 真 bridge + 模拟 mpv，每人一条可设延迟、可断线的链路。

    python -B -X utf8 tests/test_multi.py              全部场景
    python -B -X utf8 tests/test_multi.py seek buffer  只跑名字含这些词的场景
    python -B -X utf8 tests/test_multi.py --strict     验收：「待实现」也算失败

场景分两类：
  现有  当前代码就该满足，失败即回归，退出码 1。
  新规  Test14 定下的多人规则（见 docs/TEST14_API.md）。没满足时记为「待实现」，
        只在 --strict 下算失败。同步核心实现后，这些就是验收标准。

每个场景单独起一个服务器和三个客户端，互不影响。默认延迟 A 30 ms、B 120 ms、
C 250 ms（单程，另加四分之一的抖动）。测试只用临时目录，不碰用户数据。
"""
import asyncio
import os
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_bridge import entry_for  # noqa: E402
from test_integration import Client, Server, until  # noqa: E402
from yqk.common import now  # noqa: E402

FILES = {"a.mkv": 600.0, "short.mkv": 4.0, "after.mkv": 600.0, "last.mkv": 600.0}
LAGS = {"A": 0.03, "B": 0.12, "C": 0.25, "D": 0.06}


class Fail(Exception):
    pass


def expect(cond, text):
    if not cond:
        raise Fail(text)


# ------------------------------------------------------------------ network
class Link:
    """One client's TCP path to the server: delay + jitter (order kept), and
    cut(seconds) drops the connection and refuses new ones for a while."""

    def __init__(self, target, delay=0.0, jitter=0.0):
        self.target, self.delay, self.jitter = target, delay, jitter
        self.down_until = 0.0
        self.writers = set()
        self.silent = set()
        self.srv = self.port = None

    async def start(self):
        self.srv = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.srv.sockets[0].getsockname()[1]
        return self

    async def _handle(self, cr, cw):
        if time.monotonic() < self.down_until:
            cw.transport.abort()
            return
        try:
            sr, sw = await asyncio.open_connection("127.0.0.1", self.target)
        except OSError:
            cw.transport.abort()
            return
        pair = (cw, sw)
        self.writers.update(pair)
        try:
            await asyncio.gather(self._pump(cr, sw), self._pump(sr, cw), return_exceptions=True)
        finally:
            self.writers.difference_update(pair)
            self.silent.difference_update(pair)

    async def _pump(self, reader, writer):
        q = asyncio.Queue()

        async def sender():
            while True:
                due, data = await q.get()
                if data is None:
                    break
                wait = due - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                if writer.is_closing():
                    break
                if writer in self.silent:
                    continue
                writer.write(data)
                await writer.drain()

        task = asyncio.ensure_future(sender())
        last = 0.0
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                last = max(last, time.monotonic() + self.delay + random.uniform(0, self.jitter))
                q.put_nowait((last, data))
        except (ConnectionError, OSError):
            pass
        finally:
            q.put_nowait((0, None))
            try:
                await task
            except (ConnectionError, OSError):
                pass
            writer.close()

    def cut(self, seconds):
        self.down_until = time.monotonic() + seconds
        for w in list(self.writers):
            w.transport.abort()

    def freeze_connection(self):
        """Leave the TCP socket open but stop forwarding either direction. New links still work."""
        self.silent.update(self.writers)

    async def close(self):
        self.srv.close()
        for w in list(self.writers):
            w.transport.abort()
        await self.srv.wait_closed()


# --------------------------------------------------------------- mpv events
async def buffering(c, seconds):
    """Network stall: mpv waits for its cache, the clock stops."""
    c.mpv._set("paused-for-cache", True)
    await asyncio.sleep(seconds)
    c.mpv._set("paused-for-cache", False)


async def switch_quality(c, stall=1.5):
    """What mpv does when vid changes on a stream: a refresh seek to the same
    position, waiting for data, then playback-restart. Nobody asked to seek."""
    m = c.mpv
    m._emit({"event": "seek"})
    m._set("paused-for-cache", True)
    await asyncio.sleep(stall)
    m._set("paused-for-cache", False)
    m._emit({"event": "playback-restart"})


class Sampler:
    """Watches clients every 50 ms: did they pause, change speed, jump back?"""

    def __init__(self, clients, speed=1.0):
        self.clients, self.speed = clients, speed
        self.seen = {c.name: {"paused": False, "speed": None, "back": 0.0} for c in clients}
        self.task = asyncio.ensure_future(self._run())

    async def _run(self):
        last = {}
        while True:
            for c in self.clients:
                d, p = self.seen[c.name], c.pos()
                d["paused"] = d["paused"] or c.paused()
                sp = c.mpv.props["speed"]
                if abs(sp - self.speed) > 1e-6:
                    d["speed"] = sp
                if p is not None and last.get(c.name) is not None:
                    d["back"] = max(d["back"], last[c.name] - p)
                last[c.name] = p
            await asyncio.sleep(0.05)

    def stop(self):
        self.task.cancel()
        return self.seen

    def untouched(self, who):
        self.stop()
        for c in self.clients:
            d = self.seen[c.name]
            expect(not d["paused"], "%s 被暂停了（%s）" % (c.name, who))
            expect(d["speed"] is None, "%s 被改了速度 %.2f×（%s）" % (c.name, d["speed"] or 0, who))
            expect(d["back"] < 0.15, "%s 进度被往回拉了 %.2f 秒（%s）" % (c.name, d["back"], who))


# --------------------------------------------------------------------- room
class Room:
    def __init__(self, names="ABC", lags=None, **cfg):
        self.names, self.lags, self.cfg = names, dict(LAGS, **(lags or {})), cfg
        self.clients = []
        self.by = {}

    async def __aenter__(self):
        self.tmp = tempfile.mkdtemp(prefix="yqk-multi-")
        self.server = Server(password="pw")
        await self.server.start(host="127.0.0.1", port=0)
        self.ctl = []           # every ctl message the server received: (name, msg)
        handler = self.server._handlers["ctl"]

        def spy(m, msg):
            self.ctl.append((m.name, dict(msg)))
            return handler(m, msg)
        self.server._handlers["ctl"] = spy
        for name in self.names:
            await self.join(name)
        return self

    async def __aexit__(self, *exc):
        for c in self.clients:
            c.entry.close()
        for c in self.clients:
            await c.stop()
        for c in self.clients:
            await c.link.close()
        await self.server.stop()
        await asyncio.sleep(0.2)
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def join(self, name):
        delay = self.lags.get(name, 0.05)
        link = await Link(self.server.port, delay, delay / 4).start()
        cfg = {"auto_connect": "no", "filename_privacy": "hash", "unpause_action": "always"}
        cfg.update(self.cfg)
        cfg = {k: v for k, v in cfg.items() if v is not None}
        c = Client(name, self.tmp, link.port, None, FILES, control=True, **cfg)
        for f in c.files:
            Path(f).write_bytes(b"x" * 1000)
        await c.start()
        c.link = link
        c.entry = await entry_for(c)
        c.comp._desktop = True

        async def call(action, **args):
            r = await c.entry.ask("plugin.call", plugin_id="sync", action=action, args=args)
            if not r["ok"]:
                raise Fail("%s 调 %s 失败：%s" % (name, action, r["error"].get("message") or r["error"]))
            return r["data"]

        async def ask(kind, **payload):
            return await c.entry.ask(kind, **payload)

        c.call, c.ask = call, ask
        await call("room.connect")
        expect(await until(lambda: c.comp.entered, 8), "%s 没能进房" % name)
        self.clients.append(c)
        self.by[name] = c
        return c

    def __getitem__(self, name):
        return self.by[name]

    @property
    def state(self):
        return self.server.rooms["r1"]

    def pos(self):
        return self.state.pos_now(now())

    def spread(self, clients=None):
        ps = [c.pos() for c in clients or self.clients]
        return 999 if any(p is None for p in ps) else max(ps) - min(ps)

    async def watch(self, start="a.mkv", order=("a.mkv", "short.mkv", "after.mkv", "last.mkv"), play=True):
        """Everybody in the room on the same file, in sync, optionally playing."""
        a = self.clients[0]
        await a.call("room.add_files", files=[a.path(f) for f in order])
        expect(await until(lambda: all(len(c.comp.items) == len(order) for c in self.clients)), "片单没同步")
        await a.call("room.select", id=a.comp.items[list(order).index(start)]["id"])
        expect(await until(lambda: a.comp._on_current() and all(c.comp.current == a.comp.current
                                                                 for c in self.clients), 5), "选片没同步")
        for c in self.clients[1:]:
            await c.call("room.back")
        expect(await until(lambda: all(c.comp._on_current() and c.comp.synced for c in self.clients), 8),
               "大家没能都进到同一部影片")
        # 等每个人都从服务器看到其他人也在这部影片上，否则「等谁准备」的判断取决于时机
        expect(await until(lambda: all(c.comp.members.get(x.name, {}).get("item") == a.comp.current
                                       for c in self.clients for x in self.clients), 5), "成员状态没同步")
        if play:
            await self.play()

    async def play(self, who=None, among=None):
        c = who or self.clients[0]
        among = among or self.clients
        await c.ask("control.play")
        expect(await until(lambda: not self.state.paused and not any(x.paused() for x in among), 5),
               "没能开播")
        await asyncio.sleep(1.5)
        # 现有逻辑开播时 1 秒内不修正；更严的要求在 latency 场景里
        expect(self.spread(among) < 1.0, "开播后进度不一致（差 %.2f 秒）" % self.spread(among))

    async def pause_at(self, pos):
        a = self.clients[0]
        await a.ask("control.seek", pos=pos, mode="absolute")
        expect(await until(lambda: abs(self.pos() - pos) < 1.0 and self.spread() < 0.4, 5), "没能跳到 %s" % pos)
        await a.ask("control.pause")
        expect(await until(lambda: self.state.paused and all(c.paused() for c in self.clients), 5), "没能暂停")
        await asyncio.sleep(0.6)

    def status(self, viewer, name):
        st = viewer.comp.get_ui_state()
        return next((m.get("status") for m in st.get("members", []) if m.get("name") == name), None)


# ---------------------------------------------------------------- scenarios
SCENARIOS = []


def scenario(title, new=False):
    def deco(fn):
        SCENARIOS.append((fn.__name__, title, new, fn))
        return fn
    return deco


@scenario("同时暂停：两人 30 ms 内都按暂停，全房停在同一位置")
async def pause_same_time():
    async with Room() as r:
        await r.watch()
        A, B = r["A"], r["B"]
        before = r.pos()
        await asyncio.gather(A.ask("control.pause"), B.ask("control.pause"))
        expect(await until(lambda: r.state.paused and all(c.paused() for c in r.clients), 4), "没有全部暂停")
        await asyncio.sleep(0.8)
        expect(r.spread() < 0.35, "暂停位置不一致（差 %.2f 秒）" % r.spread())
        expect(abs(r.pos() - before) < 1.0, "暂停位置偏离按下时 %.2f 秒" % (r.pos() - before))
        await r.play(r["C"])


@scenario("暂停和播放同时按：最后状态全房一致")
async def pause_play_race():
    async with Room() as r:
        await r.watch()
        A, B = r["A"], r["B"]
        for first, second in (("control.pause", "control.play"), ("control.play", "control.pause")):
            await asyncio.gather(A.ask(first), B.ask(second))
            await asyncio.sleep(2.0)
            paused = r.state.paused
            states = {c.name: c.paused() for c in r.clients}
            expect(all(v == paused for v in states.values()),
                   "%s / %s 同时按后状态不一致：房间%s，%s" % (first, second, "暂停" if paused else "播放", states))
            limit = 0.35 if paused else 1.0
            expect(r.spread() < limit, "同时按后进度不一致（差 %.2f 秒）" % r.spread())


@scenario("一人连按三次 +5 秒，准确前进 15 秒；再连按三次 -5 秒回到原处")
async def seek_repeat():
    async with Room() as r:
        await r.watch()
        await r.pause_at(100)
        A = r["A"]
        p0 = r.pos()
        await asyncio.gather(*(A.ask("control.seek", pos=5, mode="relative") for _ in range(3)))
        expect(await until(lambda: abs(r.pos() - (p0 + 15)) < 0.2 and r.spread() < 0.3, 4),
               "连按三次后房间在 %.2f，应为 %.2f" % (r.pos(), p0 + 15))
        await asyncio.gather(*(A.ask("control.seek", pos=-5, mode="relative") for _ in range(3)))
        expect(await until(lambda: abs(r.pos() - p0) < 0.2 and r.spread() < 0.3, 4),
               "再退三次后房间在 %.2f，应为 %.2f" % (r.pos(), p0))


@scenario("两人同时 +5 秒不叠加：都按自己看到的进度算，只前进 5 秒", new=True)
async def seek_same_time():
    async with Room() as r:
        await r.watch()
        await r.pause_at(100)
        A, B = r["A"], r["B"]
        p0 = r.pos()
        await asyncio.gather(A.ask("control.seek", pos=5, mode="relative"),
                             B.ask("control.seek", pos=5, mode="relative"))
        await asyncio.sleep(1.5)
        expect(abs(r.pos() - (p0 + 5)) < 0.3, "暂停中两人同按 +5：房间在 %.2f，应为 %.2f" % (r.pos(), p0 + 5))
        expect(r.spread() < 0.3, "进度不一致（差 %.2f 秒）" % r.spread())
        await r.play()
        t0, p1 = now(), r.pos()
        await asyncio.gather(A.ask("control.seek", pos=5, mode="relative"),
                             B.ask("control.seek", pos=5, mode="relative"))
        await asyncio.sleep(1.5)
        want = p1 + (now() - t0) + 5
        expect(abs(r.pos() - want) < 0.5, "播放中两人同按 +5：房间在 %.2f，应为 %.2f" % (r.pos(), want))


@scenario("网络延迟 80–300 ms 加抖动：开播 2 秒后各人进度差 < 0.3 秒", new=True)
async def latency():
    async with Room(lags={"A": 0.08, "B": 0.18, "C": 0.30}) as r:
        await r.watch()
        await asyncio.sleep(2.0)
        worst = 0.0
        for _ in range(40):
            worst = max(worst, r.spread())
            await asyncio.sleep(0.1)
        print("        最大进度差 %.3f 秒" % worst)
        expect(worst < 0.3, "稳定后最大进度差 %.2f 秒" % worst)
        expect(all(c.mpv.props["speed"] == 1.0 for c in r.clients), "稳定后还有人在变速")


async def _buffer(seconds):
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        await asyncio.sleep(1.0)
        rev, ctl = r.state.rev, len(r.ctl)
        watch = Sampler([A, B])
        task = asyncio.ensure_future(buffering(C, seconds))
        expect(await until(lambda: r.status(A, "C") == "buffering", 3), "A 看不到 C 在缓冲（%s）" % r.status(A, "C"))
        await task
        caught = await until(lambda: abs(C.pos() - A.pos()) < 0.5, 8)
        await asyncio.sleep(1.0)
        # 先查别人有没有被拖累，再查自己追没追上
        watch.untouched("C 缓冲 %g 秒" % seconds)
        expect(len(r.ctl) == ctl and r.state.rev == rev,
               "C 缓冲被当成了操作：%s" % [(n, m.get("op")) for n, m in r.ctl[ctl:]])
        expect(caught, "C 缓冲结束 8 秒后还差 %.2f 秒" % (A.pos() - C.pos()))
        expect(r.status(A, "C") == "watching", "C 追上后状态是 %s" % r.status(A, "C"))


@scenario("缓冲 2 秒：只影响自己，别人不停不慢不回退，结束后自己追上", new=True)
async def buffer_short():
    await _buffer(2.0)


@scenario("缓冲 10 秒：同上，房间进度不跟着卡顿的人走", new=True)
async def buffer_long():
    await _buffer(10.0)


@scenario("别人缓冲时点「等一下」：全房暂停，记在点的人名下", new=True)
async def wait_button():
    async with Room() as r:
        await r.watch()
        A, C = r["A"], r["C"]
        task = asyncio.ensure_future(buffering(C, 4.0))
        expect(await until(lambda: r.status(A, "C") == "buffering", 3), "A 看不到 C 在缓冲")
        await A.call("room.pause_wait")
        expect(await until(lambda: r.state.paused and A.paused() and r["B"].paused(), 3), "点「等一下」后没暂停")
        expect(r.state.by == "A", "暂停记在了 %s 名下" % r.state.by)
        expect(await until(C.paused, 1), "仍在缓冲的 C 没有接收房间暂停")
        await task
        expect(C.paused(), "缓存恢复后不应覆盖房间暂停")


@scenario("切换清晰度：mpv 的刷新跳转和缓冲不算操作，别人不受影响", new=True)
async def quality_switch():
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        await asyncio.sleep(1.0)
        rev, ctl = r.state.rev, len(r.ctl)
        watch = Sampler([A, C])
        behind = []
        for stall in (0.3, 1.5):
            await switch_quality(B, stall)
            if not await until(lambda: abs(B.pos() - A.pos()) < 0.5, 8):
                behind.append("卡 %g 秒后 8 秒还差 %.2f 秒" % (stall, A.pos() - B.pos()))
        await asyncio.sleep(1.0)
        watch.untouched("B 换清晰度")
        expect(len(r.ctl) == ctl and r.state.rev == rev,
               "换清晰度被当成了操作：%s" % [(n, m.get("op"), round(m.get("pos", 0), 2)) for n, m in r.ctl[ctl:]])
        expect(not behind, "B 换清晰度后没追上：" + "；".join(behind))


@scenario("断线 5 秒：别人照常播放，自己自动重连并对齐，成员不重复")
async def reconnect():
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        await asyncio.sleep(1.0)
        watch = Sampler([A, B])
        C.link.cut(5.0)
        expect(await until(lambda: not C.comp._in_room(), 4), "C 没发现断线")
        expect(await until(lambda: C.comp._in_room(), 15), "C 15 秒内没重连上")
        expect(await until(lambda: C.comp._on_current() and abs(C.pos() - A.pos()) < 0.5, 10),
               "C 重连后没对齐（差 %.2f 秒）" % (A.pos() - (C.pos() or 0)))
        watch.untouched("C 断线重连")
        expect(await until(lambda: sorted(A.comp.members) == ["A", "B", "C"], 3),
               "成员列表不对：%s" % sorted(A.comp.members))
        expect(len(r.state.members) == 3, "服务器上有 %d 个成员" % len(r.state.members))


@scenario("连接尚在但双向无消息，自动重连并应用房间最新进度")
async def silent_link():
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        await asyncio.sleep(.8)
        before = time.monotonic()
        C.link.freeze_connection()
        await A.ask("control.seek", pos=160, mode="absolute")
        expect(await until(lambda: A.pos() > 159 and B.pos() > 159, 3), "正常链路不能跳转")
        expect(C.pos() < 100, "测试链路未阻断")
        expect(await until(lambda: not C.comp._in_room(), 35), "无消息时始终未断开")
        notice = time.monotonic() - before
        expect(await until(lambda: C.comp._in_room() and C.comp._on_current()
                           and abs(C.pos() - A.pos()) < .5, 10), "重新接入后没有定位到新进度")
        elapsed = time.monotonic() - before
        print("        静默 %.2f 秒发现，%.2f 秒恢复，误差 %.3f 秒" %
              (notice, elapsed, abs(C.pos() - A.pos())))
        expect(len(r.state.members) == 3 and not r.state.paused and r.state.by == "A",
               "重连增添了成员或覆盖了正在放映的进度")
        expect(not A.paused() and not B.paused() and A.pos() > 159 + elapsed - 1, "正常成员被拖慢")
        expect(notice <= 14 and elapsed <= 20, "静默后等待过长")


@scenario("从个人播放返回房间，慢加载期间不发送上一条私人链接或进度")
async def return_privacy():
    async with Room(names="AB") as r:
        await r.watch()
        A, B = r["A"], r["B"]
        reports = []
        handle = r.server._handlers["report"]
        def receive(member, msg):
            if member.name == "B":
                reports.append(msg)
            return handle(member, msg)
        r.server._handlers["report"] = receive
        private = "https://media.example/personal/watch?id=private-video"
        response = await B.ask("open", input=private, trust_once=True)
        expect(response["ok"] and B.comp.private and B.mpv.props["path"] == private,
               "未能在本机播放个人链接")
        expect(await until(lambda: any(m.get("view") == "away" for m in reports), 3), "没有收到个人状态")
        B.mpv.load_delay = 2.3
        await B.call("room.back")
        expect(await until(lambda: B.comp._on_current() and abs(A.pos()-B.pos()) < .5, 8),
               "回房后未对齐")
        pending = [m for m in reports if m.get("loading") or m.get("view") == "away"]
        expect(any(m.get("loading") for m in pending), "没有捕捉到慢加载期间的报告")
        expect(not any("media.example" in str(m) or "private-video" in str(m) for m in reports),
               "个人链接进入房间状态报告")
        expect(all(m.get("file") is None and m.get("pos") is None for m in pending),
               "个人状态或换片还在上报文件或进度")
        expect(await until(lambda: reports[-1].get("item") == r.state.current and reports[-1].get("file"), 3),
               "回房后未恢复正常状态报告")


@scenario("片尾：同看的人一致地换片或停住，不连跳两部；等候者和自己看的人不被加载")
async def end_of_file():
    async with Room() as r:
        order = ("short.mkv", "after.mkv", "last.mkv", "a.mkv")
        await r.watch(start="short.mkv", order=order, play=False)
        D = await r.join("D")
        expect(await until(lambda: D.comp.get_ui_state().get("waiting"), 3), "后进房的 D 不是等候状态")
        A, B, C = r["A"], r["B"], r["C"]
        await B.call("room.private")
        await B.ask("control.pause")
        await r.play(among=[A, C])
        await asyncio.sleep(3.5)          # short.mkv is 4 s long
        # filename_privacy=hash: the room only knows hashes, so go by playlist order
        cur = order[[it["id"] for it in A.comp.items].index(r.state.current)]
        expect(cur in ("short.mkv", "after.mkv"), "房间跳到了 %s（连跳了）" % cur)
        expect(await until(lambda: os.path.basename(A.mpv.props["path"] or "") == cur
                           and os.path.basename(C.mpv.props["path"] or "") == cur, 4),
               "A、C 没到同一部：房间 %s，A %s，C %s" % (cur, A.mpv.props["path"], C.mpv.props["path"]))
        expect(A.paused() == C.paused(), "A、C 播放状态不同")
        expect(not D.mpv.loads, "等候中的 D 被加载了：%s" % D.mpv.loads)
        expect(os.path.basename(B.mpv.props["path"] or "") == "short.mkv", "自己看的 B 被换了片")
        print("        片尾后房间：%s，%s" % (cur, "暂停" if A.paused() else "播放"))


@scenario("房间移除当前影片时停止同看与慢加载，撤销不重播，个人播放和等候不受影响")
async def remove_playing():
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        D = await r.join("D")
        private = "https://media.example/personal"
        result = await C.ask("open", input=private, trust_once=True)
        expect(result["ok"] and C.comp.private and C.mpv.props["path"] == private, "个人影片未加载")
        playing, other = r.state.current, r.state.items[-1]["id"]
        loads = [len(c.mpv.loads) for c in r.clients]
        await B.call("room.remove", id=other)
        expect(await until(lambda: all(c.comp._index_of(other) < 0 for c in r.clients)), "未移除其他项")
        expect(all(c.comp._on_current() and not c.paused() for c in (A, B)), "删除其他项干扰同看")
        await B.call("room.remove", id=playing)
        expect(await until(lambda: all(c.comp.current is None for c in r.clients)
                           and all(not c.mpv.active and c.bridge.entry is None for c in (A, B))),
               "房间仍在播放或已自动换片")
        expect(r.state.paused and r.pos() == 0, "移除后房间时钟没有停止归零")
        await A.call("room.trash_restore", id=playing)
        expect(await until(lambda: all(c.comp._index_of(playing) == 0 for c in r.clients)), "未恢复到原位")
        expect(r.state.current is None and [len(c.mpv.loads) for c in r.clients] == loads,
               "删除或撤销触发了额外播放")
        A.mpv.load_delay = 1.2
        await A.call("room.select", id=playing)
        expect(await until(lambda: A.comp.loading and A.mpv.active), "未进入慢加载")
        await B.call("room.remove", id=playing)
        expect(await until(lambda: A.comp.loading is None and not A.mpv.active, .9), "未取消加载")
        await asyncio.sleep(1.3)
        expect(not A.mpv.active and A.bridge.entry is None and not A.comp._failed, "迟到的加载仍生效")
        expect(C.comp.private and C.mpv.props["path"] == private and C.mpv.active, "个人播放被中断")
        expect(not D.mpv.loads and D.comp.waiting, "等候成员被自动加载")


@scenario("第一次点播放直接全房开播，不再自动暂停等人", new=True)
async def first_play():
    async with Room(unpause_action=None) as r:
        await r.watch(play=False)
        await r["A"].ask("control.play")
        expect(await until(lambda: not r.state.paused and not any(c.paused() for c in r.clients), 3),
               "A 点播放后没有全房开播")
        await asyncio.sleep(1.0)
        expect(not any(c.paused() for c in r.clients), "开播后又被暂停了")


@scenario("个人拖动进度：只动自己，不改房间进度", new=True)
async def personal_seek():
    async with Room() as r:
        await r.watch()
        A, B, C = r["A"], r["B"], r["C"]
        rev = r.state.rev
        watch = Sampler([A, C])
        res = await B.ask("control.seek", pos=50, mode="absolute", scope="personal")
        expect(res["ok"], "个人跳转失败：%s" % res.get("error"))
        expect(await until(lambda: abs(B.pos() - 50) < 1.0, 3), "B 没跳到 50 秒（在 %.1f）" % B.pos())
        await asyncio.sleep(1.0)
        expect(r.state.rev == rev, "个人跳转改了房间进度")
        watch.untouched("B 个人跳转")


@scenario("房间倍速 1.5×：全员同速，房间时钟按 1.5× 走，没人变成自己看", new=True)
async def room_rate():
    async with Room() as r:
        await r.watch()
        A = r["A"]
        res = await A.ask("control.rate", rate=1.5, scope="room")
        expect(res["ok"], "房间倍速失败：%s" % res.get("error"))
        expect(await until(lambda: all(c.mpv.props["speed"] == 1.5 for c in r.clients), 3),
               "不是全员 1.5×：%s" % {c.name: c.mpv.props["speed"] for c in r.clients})
        expect(not any(c.comp.private for c in r.clients), "有人被变成自己看")
        t0, p0 = now(), r.pos()
        await asyncio.sleep(3.0)
        rate = (r.pos() - p0) / (now() - t0)
        expect(abs(rate - 1.5) < 0.1, "房间时钟按 %.2f× 走" % rate)
        expect(r.spread() < 0.4, "1.5× 下进度不一致（差 %.2f 秒）" % r.spread())
        await A.ask("control.rate", rate=1.0, scope="room")
        expect(await until(lambda: all(c.mpv.props["speed"] == 1.0 for c in r.clients), 3), "没能全员恢复 1×")


@scenario("房主锁定：别人改不了公共进度，跳转变成个人回看，能聊天；解锁后回房才能再控制", new=True)
async def host_lock():
    async with Room() as r:
        await r.watch()
        A, B = r["A"], r["B"]
        expect(A.comp.get_ui_state().get("is_host"), "先进房的 A 不是房主")
        await A.call("room.control_mode", mode="host")
        expect(await until(lambda: B.comp.get_ui_state().get("can_control") is False, 3), "B 仍显示可以控制")
        rev = r.state.rev
        await B.ask("control.seek", pos=30, mode="relative")
        await B.ask("control.pause")
        await asyncio.sleep(1.0)
        expect(r.state.rev == rev and not r.state.paused, "锁定后 B 还能改公共进度")
        expect(not A.paused(), "锁定后 B 让 A 暂停了")
        expect(B.comp.private, "锁定后 B 的跳转没有变成个人回看")
        await B.call("chat", text="锁定时也能聊天")
        expect(await until(lambda: any(e.get("text") == "锁定时也能聊天" for e in A.comp._chat_log), 3),
               "锁定后 B 的聊天没送到")
        await A.ask("control.seek", pos=200, mode="absolute")
        expect(await until(lambda: abs(r.pos() - 200) < 1.0, 3), "房主自己不能跳转")
        try:
            await B.call("room.control_mode", mode="free")
            raise AssertionError("B 不是房主却能解锁")
        except Fail:
            pass
        await A.call("room.control_mode", mode="free")
        expect(await until(lambda: B.comp.get_ui_state().get("can_control") is True, 3), "解锁后 B 没恢复控制权")
        expect(B.comp.private, "解锁不该把 B 从个人回看里拉回房间")
        await B.call("room.back")
        expect(await until(lambda: B.comp._on_current() and abs(B.pos() - r.pos()) < 0.5, 5), "B 回房后没对齐")
        await B.ask("control.seek", pos=300, mode="absolute")
        expect(await until(lambda: abs(r.pos() - 300) < 1.0 and r.spread() < 0.5, 3), "解锁并回房后 B 还是不能跳转")
        expect(r.state.by == "B", "这次跳转没记在 B 名下（%s）" % r.state.by)


# --------------------------------------------------------------------- main
async def run(selected, strict):
    results = []
    for name, title, new, fn in selected:
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(fn(), 90)
            status, why = "通过", ""
        except Fail as e:
            status, why = ("待实现" if new else "失败"), str(e)
        except asyncio.TimeoutError:
            status, why = ("待实现" if new else "失败"), "超时"
        except Exception as e:      # noqa: BLE001 - report and keep going
            status, why = ("待实现" if new else "出错"), "%s: %s" % (type(e).__name__, e)
        tag = "新规" if new else "现有"
        print("%-4s %s  %s  %s（%.1f 秒）" % (status, tag, name, title, time.monotonic() - t0))
        if why:
            print("        " + why)
        results.append((name, new, status))
    passed = sum(s == "通过" for _, _, s in results)
    pending = [n for n, new, s in results if new and s != "通过"]
    broken = [n for n, new, s in results if not new and s != "通过"]
    print("\n%d 个场景：通过 %d，待实现 %d，回归失败 %d" % (len(results), passed, len(pending), len(broken)))
    if pending:
        print("待实现：" + "、".join(pending))
    if broken:
        print("回归失败：" + "、".join(broken))
    return 1 if broken or (strict and pending) else 0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    strict = "--strict" in sys.argv
    selected = [s for s in SCENARIOS if not args or any(a in s[0] for a in args)]
    if not selected:
        print("没有匹配的场景：" + " ".join(args))
        print("可选：" + " ".join(s[0] for s in SCENARIOS))
        return 2
    return asyncio.run(run(selected, strict))


if __name__ == "__main__":
    sys.exit(main())
