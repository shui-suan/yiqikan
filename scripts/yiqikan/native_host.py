# -*- coding: utf-8 -*-
"""Started by Chrome / Edge for the browser extension (Native Messaging).

It passes requests on to the running bridge. Without one it looks after the
personal list itself and starts mpv only when something has to be played:
looking at the list never opens a window. See BRIDGE_PROTOCOL.md, 2.1.
"""
import asyncio
import json
import logging
import logging.handlers
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from yqk import plugin, queue_store, runtime, winapi  # noqa: E402
from yqk.browser_series import browser_series  # noqa: E402
from yqk.common import APP_VERSION, MAX_LINE, MAX_URI, BridgeError, live_page, now  # noqa: E402
from yqk.config import Config  # noqa: E402
from yqk.control import answer, check, frame  # noqa: E402
from yqk.media import confirmed_host, host_of, is_short_link, is_trusted, normalize_url  # noqa: E402
from yqk.mpvipc import open_pipe  # noqa: E402
from yqk.public_list import public_url  # noqa: E402
from yqk.queue_store import QueueStore, make_item, public_label  # noqa: E402

log = logging.getLogger("yiqikan.host")
START_TIMEOUT = 20.0          # mpv and the bridge, cold start
LOCAL = ("queue.list", "queue.add", "queue.remove", "queue.move", "queue.clear")


def browser_url(url):
    """Browser-only additions. Keep the public list file format and playback trust rules unchanged."""
    if not isinstance(url, str) or not url.isascii() or len(url) > MAX_URI:
        return None
    if re.fullmatch(r"https://www\.twitch\.tv/videos/[1-9][0-9]{0,18}", url):
        return url
    if url.startswith(("https://www.youtube.com/", "https://www.twitch.tv/")) and live_page(url):
        # Encoded Unicode channel names are allowed. Reject aliases and extra parameters.
        if (quote(unquote(url), safe=":/@") == url and not {".", ".."}.intersection(url.split("/"))
                and normalize_url(url) == url):
            return url
        return None
    return public_url(url)


def room_add(payload):
    """Build a queue-only call. No tab titles, credentials or local positions."""
    url = browser_url(payload.get("url"))
    session = payload.get("room_session")
    if payload.keys() != {"url", "room_session"} or not url or url != payload["url"]:
        raise BridgeError("INVALID_MEDIA", "仅支持规范化的公开播放页")
    if not isinstance(session, str) or not 1 <= len(session) <= 128:
        raise BridgeError("STALE_ROOM", "请重新确认当前房间")
    if url.startswith("https://www.twitch.tv/"):
        title = ("Twitch 回放 · " if "/videos/" in url else "Twitch 直播 · ") + url.rsplit("/", 1)[1]
    elif url.endswith("/live"):
        title = "YouTube 频道直播 · " + unquote(url.split("/")[-2])
    elif "youtube.com/" in url:
        title = "YouTube · " + url.rsplit("=", 1)[1]
    elif "live.bilibili.com/" in url:
        title = "B站直播 · " + url.rsplit("/", 1)[1]
    else:
        path, _, part = url.partition("?p=")
        title = "B站 · " + path.rstrip("/").rsplit("/", 1)[1] + (" P" + part if part else "")
    return dict(plugin_id="sync", action="room.add",
                args=dict(input=url, title=title, room_session=session, play=False))


class Link:
    """Connection to a running bridge."""

    def __init__(self, host, info):
        self.host = host
        self.info = info
        self.writer = None
        self.waiting = {}           # id -> message that has no answer yet
        self.alive = False

    async def open(self):
        if os.name == "nt":
            reader, self.writer = await open_pipe(self.info["endpoint"], MAX_LINE * 2)
        else:
            reader, self.writer = await asyncio.open_unix_connection(self.info["endpoint"], limit=MAX_LINE * 2)
        self.writer.write(frame({"v": 1, "kind": "req", "id": "host-hello", "type": "hello", "origin": "entry:host",
                                 "payload": {"token": self.info["token"], "client": "native_host"}}))
        first = json.loads((await asyncio.wait_for(reader.readline(), 5)).decode("utf-8") or "{}")
        if not first.get("ok"):
            self.writer.close()
            raise ConnectionError("refused: %s" % (first.get("error"),))
        self.alive = True
        asyncio.ensure_future(self._read(reader))
        return first["data"]["snapshot"]

    def send(self, msg):
        data = frame(msg)
        if len(data) > MAX_LINE:
            raise BridgeError("BAD_REQUEST", "消息太长了（最多 64 KB）")
        if msg.get("id") is not None:
            self.waiting[msg["id"]] = msg
        self.writer.write(data)

    async def _read(self, reader):
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line.decode("utf-8"))
                if msg.get("kind") == "res":
                    if msg.get("id") not in self.waiting:
                        continue
                    del self.waiting[msg["id"]]
                self.host.send(msg)
        except (OSError, ConnectionError, ValueError) as e:
            log.info("bridge connection: %s", e)
        self.alive = False
        self.writer.close()
        self.host.lost(self)


class Host:
    def __init__(self, out, cfg=None, store=None):
        self.out = out
        self.cfg = cfg or Config.load(os.path.normpath(os.path.join(HERE, "..", "..", "script-opts", "yiqikan.conf")))
        self.store = store or QueueStore()
        self.store.privacy = self.cfg.str("filename_privacy")
        self.link = None
        self.topics = None
        self.starting = None
        self.stamp = None
        self.seq = 0
        self._connecting = asyncio.Lock()
        self.standby_lists = SimpleNamespace(store=self.store, capabilities={"series": True},
                                             plugins={}, _queue_changed=self._queue_changed, _browser_lists=None)

    # ------------------------------------------------------------- browser
    def send(self, msg):
        data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            self.out.write(struct.pack("<I", len(data)) + data)
            self.out.flush()
        except (OSError, ValueError):
            pass                        # the browser is gone

    def event(self, kind, payload):
        self.seq += 1
        self.send({"v": 1, "kind": "evt", "seq": self.seq, "type": kind, "payload": payload})

    # -------------------------------------------------------------- bridge
    async def connect(self):
        """Use the bridge if one is running. Returns its snapshot, or None."""
        async with self._connecting:
            if self.link is not None and self.link.alive:
                return None
            for info in runtime.instances(self.store.dir):
                link = Link(self, info)
                try:
                    snapshot = await link.open()
                except (OSError, ConnectionError, asyncio.TimeoutError, ValueError) as e:
                    log.info("bridge %s is gone: %s", info["instance_id"], e)
                    try:
                        runtime.unregister(self.store.dir, info["instance_id"])
                    except (BridgeError, OSError):
                        pass
                    continue
                self.link = link
                if self.topics:
                    link.writer.write(frame({"v": 1, "kind": "req", "id": "host-sub", "type": "subscribe",
                                             "origin": "entry:host", "payload": {"topics": self.topics}}))
                return snapshot
            return None

    def lost(self, link):
        """mpv was closed."""
        if self.link is link:
            self.link = None
        for rid in list(link.waiting):
            self.send(answer(rid, error=BridgeError("PLAYER_UNAVAILABLE", "mpv 已经关掉了")))
        link.waiting.clear()
        self.stamp = self.store.stamp()
        if self.topics is not None:
            self.event("state.snapshot", self.snapshot())

    def mpv_path(self):
        custom = self.cfg.str("mpv_path")
        if custom and custom.lower() != "auto":
            return custom if os.path.isfile(custom) else None
        near = os.path.normpath(os.path.join(HERE, "..", "..", "..", "mpv.exe"))     # portable_config's neighbour
        return near if os.path.isfile(near) else shutil.which("mpv")

    async def _start(self):
        if os.environ.get("YQK_BROWSER_PORTABLE") == "1":
            # <root>/app/portable_config/scripts/yiqikan/native_host.py
            exe = Path(HERE).resolve().parents[3] / "Yiqikan.exe"
            if not exe.is_file():
                raise BridgeError("PLAYER_UNAVAILABLE", "未找到一起看，请先手动启动已登记的桌面版")
            args = [str(exe)]
        else:
            exe = self.mpv_path()
            if not exe:
                raise BridgeError("PLAYER_UNAVAILABLE", "找不到 mpv：在 yiqikan.conf 里写 mpv_path = mpv.exe 的完整路径")
            args = [exe, "--player-operation-mode=pseudo-gui"]
        log.info("starting player")
        try:
            winapi.spawn_detached(args)
        except OSError as e:
            log.error("could not start player: %s", type(e).__name__)
            raise BridgeError("PLAYER_UNAVAILABLE", "无法启动播放器，请先手动打开")
        deadline = now() + START_TIMEOUT
        while now() < deadline:
            await asyncio.sleep(0.15)
            snapshot = await self.connect()
            if snapshot is not None or self.link is not None:
                return snapshot
        raise BridgeError("PLAYER_UNAVAILABLE", "暂时无法连接播放器，请先手动打开并检查一起看插件")

    async def need_bridge(self):
        """Start mpv; several requests at the same time share one start."""
        if self.link is not None:
            return
        snapshot = await self.connect()
        if self.link is None:
            if self.starting is None:
                self.starting = asyncio.ensure_future(self._start())
                self.starting.add_done_callback(lambda _: setattr(self, "starting", None))
            snapshot = await asyncio.shield(self.starting)
        if snapshot is not None and self.topics is not None:
            self.event("state.snapshot", snapshot)

    async def watch(self):
        """The side panel is open: notice mpv being started and list changes."""
        while True:
            await asyncio.sleep(1.0)
            if self.link is not None or self.starting is not None:
                continue
            snapshot = await self.connect()
            if snapshot is not None:
                if self.topics is not None:
                    self.event("state.snapshot", snapshot)
            elif self.topics and "queue" in self.topics and self.store.stamp() != self.stamp:
                self.stamp = self.store.stamp()
                self.event("queue.updated", dict(self.store.page(), current_id=None))

    # ------------------------------------------------------------- standby
    def plugins(self):
        on = plugin.enabled_at_start(self.cfg, HERE, self.store.dir)
        return [{"plugin_id": pid, "name": name, "enabled": pid in on}
                for pid, (_, _, name) in plugin.available(self.cfg).items()]

    def snapshot(self):
        return {"mode": "standby", "mpv_running": False, "bridge_version": APP_VERSION,
                "playback": {"title": "", "paused": True, "pos": None, "dur": None, "rate": 1.0,
                             "buffering": False, "item_id": None},
                "queue": self.store.page(), "current_id": None, "driver": "mpv", "plugins": self.plugins()}

    def check_playable(self, kind, payload):
        """Refuse before a window opens for nothing."""
        if kind == "open":
            item = make_item(payload)
        else:
            item = self.store.get(payload.get("id"))
            if item is None:
                raise BridgeError("BAD_REQUEST", "待播列表里没有这一项")
        if item["kind"] == "file":
            if not os.path.isfile(item["local_path"]):
                raise BridgeError("FILE_NOT_FOUND", "找不到文件：%s" % public_label(item, self.store.privacy))
            return
        if is_short_link(item["uri"]):
            return                      # the bridge finds out where it leads
        host = host_of(item["uri"])
        if confirmed_host(payload, item["uri"]) != host and self.cfg.bool("only_trusted_domains") \
                and not is_trusted(item["uri"], self.cfg.list("trusted_domains", ",;")):
            raise BridgeError("UNTRUSTED_DOMAIN", "网站 %s 不在信任列表里，需要你确认后再播放" % host, host=host)

    def _queue_changed(self):
        self.stamp = self.store.stamp()
        if self.topics and "queue" in self.topics:
            self.event("queue.updated", dict(self.store.page(), current_id=None))

    def standby(self, kind, payload):
        if kind == "hello":
            return {"mode": "standby", "mpv_running": False, "bridge_version": APP_VERSION, "snapshot": self.snapshot()}
        if kind == "plugin.list":
            return {"plugins": self.plugins()}
        if kind == "plugin.toggle":
            pid = payload.get("plugin_id")
            if not isinstance(pid, str) or pid not in plugin.available(self.cfg):
                raise BridgeError("PLUGIN_NOT_FOUND", "没有这个插件：%s" % pid)
            plugin.remember(self.store.dir, pid, bool(payload.get("enabled")))
            return {"plugins": self.plugins()}
        if kind in LOCAL:
            res = queue_store.handle(self.store, kind, payload)
            if kind != "queue.list":
                self._queue_changed()
            return res
        if kind.startswith("control.") or kind == "plugin.call":
            raise BridgeError("PLAYER_UNAVAILABLE", "mpv 没有打开")
        raise BridgeError("BAD_REQUEST", "不认识的请求：%s" % kind)

    async def handle(self, msg):
        rid = msg.get("id") if isinstance(msg, dict) else None
        try:
            if not isinstance(msg, dict):
                raise BridgeError("BAD_REQUEST", "看不懂的消息")
            if msg.get("kind") != "req":
                return
            if msg.get("too_long") is True:
                raise BridgeError("BAD_REQUEST", "消息太长了（最多 64 KB）")
            check(msg)
            kind, payload = msg["type"], msg.get("payload") or {}
            if kind == "ping":
                self.send(answer(rid, {"c": payload.get("c"), "s": now()}))
                return
            if kind == "subscribe":
                topics = payload.get("topics")
                self.topics = [t for t in topics if isinstance(t, str)] if isinstance(topics, list) else []
                self.stamp = self.store.stamp()
            if self.link is None:
                await self.connect()
            if kind.startswith("browser."):
                if msg.get("origin") != "entry:browser-ext":
                    raise BridgeError("FORBIDDEN", "请使用一起看扩展")
                if kind == "browser.room.add":
                    action = room_add(payload)
                    if self.link is None:
                        raise BridgeError("NOT_IN_ROOM", "请先在一起看中加入房间")
                    self.link.send(dict(msg, type="plugin.call", payload=action))
                    return
                if self.link is None and kind.startswith("browser.series."):
                    result = browser_series(self.standby_lists, kind, payload)
                    if asyncio.isfuture(result):
                        result = await result
                    if isinstance(result, BridgeError):
                        raise result
                    self.send(answer(rid, result))
                    return
            if self.link is None and (kind in ("open", "queue.select", "queue.next", "queue.prev")
                                      or kind == "queue.add" and payload.get("select")):
                if kind in ("open", "queue.select"):
                    self.check_playable(kind, payload)
                await self.need_bridge()
            if self.link is not None:
                if kind == "hello":
                    msg = dict(msg, payload=dict(payload, token=self.link.info["token"]))
                self.link.send(msg)
            elif kind == "subscribe":
                self.send(answer(rid, {"topics": self.topics}))
            else:
                self.send(answer(rid, self.standby(kind, payload)))
        except BridgeError as e:
            self.send(answer(rid, error=e))
        except Exception:
            log.exception("request failed")
            self.send(answer(rid, error=BridgeError("INTERNAL_ERROR", "出错了（详情见 native_host.log）")))


def read_messages(stream, put):
    """Thread: 4 bytes length (little endian), then JSON."""
    while True:
        head = stream.read(4)
        if len(head) < 4:
            break
        size = struct.unpack("<I", head)[0]
        if size > 4 * 1024 * 1024:
            log.error("message of %d bytes, giving up", size)
            break
        data = stream.read(size)
        if len(data) < size:
            break
        try:
            msg = json.loads(data.decode("utf-8"))
        except ValueError:
            msg = None
        if size > MAX_LINE and isinstance(msg, dict):
            msg["too_long"] = True
        put(msg)
    put(StopIteration)


async def amain(stdin, stdout):
    loop = asyncio.get_running_loop()
    inbox = asyncio.Queue()
    host = Host(stdout)
    threading.Thread(target=read_messages, daemon=True,
                     args=(stdin, lambda m: loop.call_soon_threadsafe(inbox.put_nowait, m))).start()
    watcher = asyncio.ensure_future(host.watch())
    running = set()
    while True:
        msg = await inbox.get()
        if msg is StopIteration:
            break
        # one after the other, except that nothing waits for mpv to start
        if running:
            await asyncio.wait(running, timeout=0.2)
        task = asyncio.ensure_future(host.handle(msg))
        running.add(task)
        task.add_done_callback(running.discard)
    # the browser is gone, perhaps in the middle of "play this": still do that
    if running:
        await asyncio.wait(running, timeout=START_TIMEOUT)
    watcher.cancel()
    if host.standby_lists._browser_lists:
        host.standby_lists._browser_lists.close()
    if host.link is not None:
        await asyncio.sleep(0.3)      # let the last request leave


def main():
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr           # a stray print must not end up between the messages
    data_dir = queue_store.default_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(os.path.join(data_dir, "native_host.log"), maxBytes=500_000,
                                                   backupCount=1, encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(process)d %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    started = time.time()
    asyncio.run(amain(stdin, stdout))
    log.info("done after %.1f s", time.time() - started)
    os._exit(0)                       # the reader thread may still sit in read()


if __name__ == "__main__":
    main()
