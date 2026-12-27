# -*- coding: utf-8 -*-
"""native_host.py as the browser runs it: its own process, length-prefixed JSON
on stdin / stdout. Part two starts a real mpv (no window, no sound) from a
temporary portable folder.

Run:  python tests/test_native_host.py [path to mpv.exe | --standby-only]
"""
import asyncio
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.normpath(os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, SRC)
sys.path.insert(0, HERE)

from test_integration import PASSED, check, until  # noqa: E402
from yqk.mpvipc import MpvIpc  # noqa: E402
from yqk import runtime  # noqa: E402
from yqk.queue_store import QueueStore  # noqa: E402

BV = "https://www.bilibili.com/video/BV17Ky6zqETA/"
MPV = sys.argv[1] if len(sys.argv) > 1 else (os.environ.get("YQK_MPV") or shutil.which("mpv") or "mpv.exe")


class Browser:
    """One port (connectNative) or one message (sendNativeMessage)."""

    def __init__(self, script, data_dir):
        self.script = script
        self.env = dict(os.environ, YQK_RUNTIME_DIR=data_dir)
        self.events = []
        self.answers = {}
        self.n = 0

    async def open(self):
        self.proc = await asyncio.create_subprocess_exec(sys.executable, "-u", self.script, "chrome-extension://x/",
                                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env)
        self.task = asyncio.ensure_future(self._read())
        return self

    async def _read(self):
        try:
            while True:
                size = struct.unpack("<I", await self.proc.stdout.readexactly(4))[0]
                msg = json.loads(await self.proc.stdout.readexactly(size))
                if msg["kind"] == "res":
                    self.answers[msg["id"]] = msg
                else:
                    self.events.append(msg)
        except asyncio.IncompleteReadError:
            pass

    def post(self, kind, **payload):
        self.n += 1
        rid = "b%d" % self.n
        data = json.dumps({"v": 1, "kind": "req", "id": rid, "type": kind, "origin": "entry:browser-ext",
                           "payload": payload}, ensure_ascii=False).encode()
        self.proc.stdin.write(struct.pack("<I", len(data)) + data)
        return rid

    async def ask(self, kind, timeout=30, **payload):
        rid = self.post(kind, **payload)
        if not await until(lambda: rid in self.answers, timeout):
            raise AssertionError("no answer to " + kind)
        return self.answers[rid]

    def snapshots(self):
        return [e["payload"]["mode"] for e in self.events if e["type"] == "state.snapshot"]

    async def close(self):
        self.proc.stdin.close()
        await asyncio.wait_for(self.proc.wait(), 30)


def code(r):
    return None if r["ok"] else r["error"]["code"]


async def standby(tmp):
    print("\n--- no mpv running")
    d = os.path.join(tmp, "data")
    script = os.path.join(SRC, "native_host.py")
    b = await Browser(script, d).open()
    r = await b.ask("hello", client="test", capabilities=["sidepanel"])
    check(r["ok"] and r["data"]["mode"] == "standby" and not r["data"]["mpv_running"]
          and r["data"]["snapshot"]["queue"]["total"] == 0, "hello without mpv: standby")
    await b.ask("subscribe", topics=["playback", "queue", "plugins", "toast"])

    one = await Browser(script, d).open()               # right click -> add silently
    r = await one.ask("queue.add", items=[{"input": BV + "?t=5", "client_item_id": "q1", "title": "中文标题", "start_pos": 5}])
    await one.close()
    check(r["ok"] and r["data"]["total"] == 1 and one.proc.returncode == 0, "one-shot add works and the process ends")
    r = await b.ask("queue.add", items=[{"input": BV, "client_item_id": "q1"}, {"input": BV + "?p=2", "client_item_id": "q2"}])
    check(r["data"]["total"] == 2 and len(r["data"]["deduped"]) == 1, "retry of the same entry is recognised across processes")
    check(await until(lambda: any(e["type"] == "queue.updated" and e["payload"]["total"] == 2 for e in b.events)),
          "the open side panel is told")
    items = (await b.ask("queue.list"))["data"]["items"]
    check(items[0]["title"] == "中文标题" and items[0]["start_pos"] == 5, "entry complete")
    check((await b.ask("queue.remove", id=items[1]["id"]))["ok"], "remove in standby")
    check(code(await b.ask("control.pause")) == "PLAYER_UNAVAILABLE", "controls say that mpv is not open")
    check(code(await b.ask("open", input="https://evil.example.com/v")) == "UNTRUSTED_DOMAIN", "unknown site refused before mpv starts")
    check(code(await b.ask("open", input="https://evil.example.com/v", trust_once=True, trust_host="other.example"))
          == "UNTRUSTED_DOMAIN", "... also when the user said yes to another one")
    check(code(await b.ask("open", input="C:\\nope\\x.mkv")) == "FILE_NOT_FOUND", "missing file refused before mpv starts")
    check(code(await b.ask("queue.select", id="it_x")) == "BAD_REQUEST", "unknown entry refused")
    check(code(await b.ask("browser.room.add", url=BV, room_session="old")) == "NOT_IN_ROOM",
          "room send in standby cannot start a player or fall back to the personal list")
    check(code(await b.ask("browser.series.resolve", url="https://localhost/private")) == "SERIES_URL",
          "standby only resolves canonical public lists")
    check(code(await b.ask("queue.add", items=[{"input": BV + "x" * 70000}])) == "BAD_REQUEST", "oversized message refused")
    r = await b.ask("plugin.toggle", plugin_id="danmaku", enabled=False)
    check([p["enabled"] for p in r["data"]["plugins"]] == [True, False, False], "plugins can be switched in standby")
    check(code(await b.ask("plugin.toggle", plugin_id="hall", enabled=True)) == "PLUGIN_NOT_FOUND",
          "standby cannot enable a desktop-only renderer")
    check(runtime.instances(d) == [], "nothing of this started mpv")

    # many writers at once
    async def writer(i):
        w = await Browser(script, d).open()
        res = await w.ask("queue.add", items=[{"input": BV + "?p=%d" % (i + 10), "client_item_id": "w%d" % i}])
        await w.close()
        return res["ok"]
    oks = await asyncio.gather(*[writer(i) for i in range(8)])
    check(all(oks) and len(QueueStore(d).load()["items"]) == 9, "eight processes writing at once lose nothing")
    await b.close()
    check(b.proc.returncode == 0, "ends with the browser")


async def until_async(fn, timeout):
    for _ in range(int(timeout / 0.1)):
        if await fn():
            return True
        await asyncio.sleep(0.1)
    return False


def make_wav(path, seconds):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(500 * math.sin(i / 10))) for i in range(int(8000 * seconds))))


def portable_mpv(tmp, conf=""):
    """A portable mpv with the plugin inside, apart from the user's own."""
    home = os.path.join(tmp, "mpv folder 中文")
    scripts = os.path.join(home, "portable_config", "scripts", "yiqikan")
    shutil.copytree(SRC, scripts, ignore=shutil.ignore_patterns("__pycache__", "*.log*"))
    os.makedirs(os.path.join(home, "portable_config", "script-opts"))
    exe = os.path.join(home, "mpv.exe")
    try:
        os.link(MPV, exe)
    except OSError:
        shutil.copy(MPV, exe)
    with open(os.path.join(home, "portable_config", "mpv.conf"), "w") as f:
        f.write("vo=null\nao=null\n")
    with open(os.path.join(home, "portable_config", "script-opts", "yiqikan.conf"), "w", encoding="utf-8") as f:
        f.write("python = %s\nname = test\nplugins = sync\n%s" % (sys.executable, conf))
    return home, scripts


async def live(tmp):
    print("\n--- real mpv")
    home, scripts = portable_mpv(tmp)
    a, bwav = os.path.join(home, "甲.wav"), os.path.join(home, "b.wav")
    make_wav(a, 60)
    make_wav(bwav, 60)
    d = os.path.join(tmp, "data2")
    script = os.path.join(scripts, "native_host.py")

    b = await Browser(script, d).open()
    await b.ask("hello", client="test")
    await b.ask("subscribe", topics=["playback", "queue", "plugins", "toast"])
    r = await b.ask("queue.add", items=[{"input": bwav}])
    await asyncio.sleep(1.5)
    check(r["ok"] and runtime.instances(d) == [], "looking and adding does not start mpv")
    t = time.time()
    r = await b.ask("open", input=a, start_pos=20)
    check(r["ok"] and r["data"]["status"] == "loaded", "play: mpv is started and the answer comes after loading (%.1f s)" % (time.time() - t))
    check("live" in b.snapshots(), "the side panel learns that mpv is running now")
    check(await until(lambda: any(e["type"] == "playback.updated" and (e["payload"]["pos"] or 0) > 19.9 for e in b.events), 5),
          "playing from second 20")
    info = runtime.instances(d)[0]
    check((await b.ask("control.pause"))["ok"] and await until(
        lambda: [e for e in b.events if e["type"] == "playback.updated"][-1]["payload"]["paused"], 3), "pause works")
    check(code(await b.ask("open", input=os.path.join(home, "mpv.exe"))) == "LOAD_FAILED", "a file that is no video: failure reported")
    r = await b.ask("queue.select", id=QueueStore(d).load()["items"][0]["id"])
    check(r["ok"], "queue.select plays an entry")

    # messages from the bridge must not press the keys of the same name
    ipc = MpvIpc("\\\\.\\pipe\\yiqikan-%d" % info["mpv_pid"])
    await ipc.connect(5)
    for text in ("/seek nonsense", "/help", "/pl"):         # answered with a line, with a box of text
        await ipc.command("script-message-to", "yiqikan", "type", text)
    await asyncio.sleep(0.8)
    builtins = (await b.ask("plugin.list"))["data"]["plugins"]
    check("hall" not in {p["plugin_id"] for p in builtins}
          and code(await b.ask("plugin.toggle", plugin_id="hall", enabled=True)) == "PLUGIN_NOT_FOUND",
          "bare mpv and browser use the same available controls")
    on = [p["plugin_id"] for p in builtins if p["enabled"]]
    check(not await ipc.get("user-data/mpv/console/open") and on == ["sync"],
          "messages do not open the input box or the old panel (%s)" % on)
    await ipc.command("script-binding", "yiqikan/key-chat")
    check(await until_async(lambda: ipc.get("user-data/mpv/console/open"), 3), "the key does open the input box")
    ipc.close()

    await b.close()
    await asyncio.sleep(1.0)
    check(runtime.instances(d) and runtime.instances(d)[0]["instance_id"] == info["instance_id"], "closing the browser leaves mpv running")
    b = await Browser(script, d).open()
    r = await b.ask("hello", client="test")
    check(r["data"]["mode"] == "live" and r["data"]["snapshot"]["playback"]["title"] == "b.wav", "reopened side panel finds it")
    await b.ask("subscribe", topics=["plugins"])

    # mpv gets closed
    subprocess.run(["taskkill", "/PID", str(info["mpv_pid"]), "/F"], capture_output=True)
    check(await until(lambda: "standby" in b.snapshots(), 8), "mpv closed: back to standby")
    check((await b.ask("queue.list"))["data"]["total"] == 2, "the list is still there")
    check(await until(lambda: runtime.instances(d) == [], 5), "the closed instance is gone from runtime.json")

    # the browser disappears right after the click
    b.post("open", input=a)
    await b.proc.stdin.drain()
    b.proc.stdin.close()
    check(await until(lambda: runtime.instances(d), 15), "mpv starts even if the browser closes right after the click")
    c = await Browser(script, d).open()
    ok = False
    for _ in range(20):
        r = await c.ask("hello", client="test")
        ok = r["data"]["mode"] == "live" and r["data"]["snapshot"]["playback"]["title"] == "甲.wav"
        if ok:
            break
        await asyncio.sleep(0.3)
    check(ok, "... and plays the video")
    subprocess.run(["taskkill", "/PID", str(runtime.instances(d)[0]["mpv_pid"]), "/F"], capture_output=True)
    await c.close()
    await asyncio.sleep(1.5)
    log = open(os.path.join(scripts, "yiqikan.log"), encoding="utf-8").read()
    check("Traceback" not in log, "no errors in the companion's log")


async def main():
    tmp = tempfile.mkdtemp(prefix="yqkh")
    await standby(tmp)
    if MPV == "--standby-only":
        print("(standby-only requested)")
    elif os.name == "nt" and os.path.isfile(MPV):
        await live(tmp)
    else:
        print("(mpv not found, second part skipped)")
    print("\nALL %d HOST CHECKS PASSED" % len(PASSED))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
