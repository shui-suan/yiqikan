# -*- coding: utf-8 -*-
"""The bridge's local control channel (BRIDGE_PROTOCOL.md, protocol 1).

One JSON object per line over a named pipe (Windows) or a Unix socket. The
first message has to be "hello" with the token from runtime.json.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import secrets
import time

from . import runtime
from .common import MAX_LINE, BridgeError, clean_text, now, web_label
from .media import desktop_label

log = logging.getLogger("yiqikan.control")

PROTOCOL = 1
TOPIC = {"playback.updated": "playback", "queue.updated": "queue", "plugin.event": "plugins",
         "library.disconnected": "queue", "trash.updated": "queue",
         "state.snapshot": "plugins", "appearance.updated": "plugins", "sleep.updated": "playback",
         "ui.toast": "toast", "diary.updated": "history", "diary.reunion": "history",
         "history.updated": "history", "bookmark.updated": "playback", "preferences.updated": "playback",
         "replay.updated": "playback", "replay.cue": "playback", "spire.updated": "playback"}
# A 64 KiB local JSON file can grow when encoded inside another JSON
# message. This exception is never available to a room or a browser entry.
REPLAY_FRAME = 512 * 1024
FILE_REQUESTS = ("replay.import", "replay.export", "queue.public.import")
FILE_RESPONSES = ("replay.export", "queue.public.export", "queue.public.import")
MAX_PENDING_BYTES = 1024 * 1024
DESKTOP_EVENTS = ("diary.updated", "diary.reunion", "bookmark.updated", "replay.updated", "replay.cue", "spire.updated",
                  "library.disconnected", "trash.updated", "preferences.updated")


def frame(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _fit_snapshot(obj, data):
    """A full queue, resume list and room may each fit but exceed one line together."""
    result = obj.get("data")
    if obj.get("kind") == "res" and isinstance(result, dict):
        snapshot = result.get("snapshot")
    elif obj.get("type") == "state.snapshot":
        snapshot = obj.get("payload")
    else:
        return data
    if not isinstance(snapshot, dict):
        return data
    view = snapshot.copy()
    for field in ("queue", "history"):
        page = view.get(field)
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            continue
        rows = page["items"].copy()
        remaining = len(data) - MAX_LINE + 32  # room for an optional has_more key
        while remaining > 0 and len(rows) > 1:
            remaining -= len(frame(rows.pop()))
        if len(rows) == len(page["items"]):
            continue
        view[field] = dict(page, items=rows, has_more=True)
        if obj.get("kind") == "res":
            data = frame(dict(obj, data=dict(result, snapshot=view)))
        else:
            data = frame(dict(obj, payload=view))
        if len(data) <= MAX_LINE:
            break
    return data


_DISPLAY_FIELDS = frozenset(("id", "kind", "title", "name", "size", "start_pos", "target_driver",
                             "added_at", "deleted_at", "dur", "played", "temporary"))


def _display_page(page):
    """The desktop opens and shares by ID. Keep raw targets and caller tokens
    inside the bridge, without changing other local subscribers' messages."""
    result = []
    for item in page["items"]:
        row = {k: v for k, v in item.items() if k in _DISPLAY_FIELDS}
        if row.get("kind") == "url":
            uri = item.get("uri") or ""
            row["host"] = web_label(uri)[:253]
            row["title"] = desktop_label(item)[:200]
        result.append(row)
    return dict(page, items=result)


def _display_snapshot(snap):
    return dict(snap, queue=_display_page(snap["queue"])) if "queue" in snap else snap


def answer(rid, data=None, error=None):
    return {"v": PROTOCOL, "kind": "res", "id": rid, "ok": error is None,
            "data": data if error is None else None,
            "error": error.as_dict() if isinstance(error, BridgeError) else error}


def parse(line):
    """Returns the request, or raises BridgeError."""
    try:
        msg = json.loads(line.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise BridgeError("BAD_REQUEST", "看不懂的消息")
    if not isinstance(msg, dict):
        raise BridgeError("BAD_REQUEST", "看不懂的消息")
    return msg


def check(msg):
    if msg.get("v") != PROTOCOL:
        raise BridgeError("UNSUPPORTED_VERSION", "协议版本不一致，请更新插件和浏览器扩展")
    if not isinstance(msg.get("type"), str) or not isinstance(msg.get("payload", {}), dict):
        raise BridgeError("BAD_REQUEST", "消息格式不对")


class Session:
    def __init__(self, writer):
        self.writer = writer
        self.known = False
        self.desktop = False
        self.display_queue = False
        self.topics = set()
        self.seq = 0

    def send(self, obj, *, limit=MAX_LINE):
        data = frame(obj)
        if len(data) > limit:
            data = _fit_snapshot(obj, data)
        if len(data) > limit:
            log.error("message too long: %s %s bytes", obj.get("type") or obj.get("id"), len(data))
            if obj.get("kind") != "res":
                return
            data = frame(answer(obj.get("id"), error=BridgeError("INTERNAL_ERROR", "回复太长了")))
        try:
            if self.writer.transport.get_write_buffer_size() > MAX_PENDING_BYTES:
                log.error("client does not read, dropped")
                self.writer.transport.abort()
                return
            self.writer.write(data)
        except (ConnectionError, OSError, RuntimeError):
            pass

    def result(self, rid, kind, data):
        if self.display_queue:
            if kind == "hello" and "snapshot" in data:
                data = dict(data, snapshot=_display_snapshot(data["snapshot"]))
            elif kind == "queue.list" or kind.startswith("queue.trash."):
                data = _display_page(data)
        limit = REPLAY_FRAME if self.desktop and kind in FILE_RESPONSES else MAX_LINE
        self.send(answer(rid, data), limit=limit)

    def event(self, kind, payload):
        if self.display_queue:
            if kind in ("queue.updated", "trash.updated"):
                payload = _display_page(payload)
            elif kind == "state.snapshot":
                payload = _display_snapshot(payload)
        self.seq += 1
        self.send({"v": PROTOCOL, "kind": "evt", "seq": self.seq, "type": kind, "payload": payload})


class ControlServer:
    def __init__(self, bridge):
        self.bridge = bridge
        self.sessions = []
        self.server = None
        self.token = secrets.token_hex(32)
        self.endpoint = None

    async def start(self):
        name = "yiqikan-bridge-%d-%s" % (os.getpid(), self.bridge.instance_id)
        if os.name == "nt":
            self.endpoint = "\\\\.\\pipe\\" + name
            loop = asyncio.get_running_loop()
            self.server = (await loop.start_serving_pipe(
                lambda: asyncio.StreamReaderProtocol(asyncio.StreamReader(limit=REPLAY_FRAME), self._client),
                self.endpoint))[0]
        else:
            os.makedirs(self.bridge.store.dir, exist_ok=True)
            self.endpoint = os.path.join(self.bridge.store.dir, name + ".sock")
            self.server = await asyncio.start_unix_server(self._client, path=self.endpoint, limit=REPLAY_FRAME)
            os.chmod(self.endpoint, 0o600)
        runtime.register(self.bridge.store.dir, {
            "v": PROTOCOL, "instance_id": self.bridge.instance_id, "pid": os.getpid(),
            "mpv_pid": await self.bridge.mpv.get("pid"), "transport": "pipe" if os.name == "nt" else "unix",
            "endpoint": self.endpoint, "token": self.token, "started_at": int(time.time())})
        log.info("control channel at %s", self.endpoint)

    async def stop(self):
        try:
            runtime.unregister(self.bridge.store.dir, self.bridge.instance_id)
        except (BridgeError, OSError) as e:
            log.info("unregister: %s", e)
        if self.server is not None:
            self.server.close()
        for s in list(self.sessions):
            s.writer.close()
        if os.name != "nt" and self.endpoint and os.path.exists(self.endpoint):
            os.unlink(self.endpoint)

    def touch(self):
        try:
            runtime.prefer(self.bridge.store.dir, self.bridge.instance_id)
        except (BridgeError, OSError) as e:
            log.info("runtime: %s", e)

    def listening(self, topic):
        return any(topic in s.topics for s in self.sessions)

    def broadcast(self, kind, payload=None, *, view=None):
        """Only the authenticated first hello can choose the desktop view."""
        topic = TOPIC.get(kind)
        views = {} if view else None
        desktop_only = kind in DESKTOP_EVENTS or (kind == "plugin.event" and isinstance(payload, dict)
                                                   and payload.get("name") in ("room.spoiler", "room.bell"))
        for s in self.sessions:
            if topic in s.topics and (s.desktop or not desktop_only):
                if view and s.desktop not in views:
                    views[s.desktop] = view(local_names=s.desktop)
                s.event(kind, views[s.desktop] if view else payload)

    async def _client(self, reader, writer):
        s = Session(writer)
        self.sessions.append(s)
        try:
            while True:
                try:
                    line = await reader.readline()
                except ValueError:
                    s.send(answer(None, error=BridgeError("BAD_REQUEST", "消息太长了（最多 64 KB）")))
                    break
                if not line:
                    break
                if not self._accept(s, line):
                    break
            await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            if s in self.sessions:
                self.sessions.remove(s)
            writer.close()

    def _accept(self, s, line):
        """False closes the connection."""
        rid = None
        try:
            if len(line) > MAX_LINE and (not s.desktop or len(line) > REPLAY_FRAME):
                raise BridgeError("BAD_REQUEST", "消息太长了")
            msg = parse(line)
            if len(line) > MAX_LINE and (msg.get("origin") != "entry:desktop" or
                                         msg.get("type") not in FILE_REQUESTS):
                raise BridgeError("BAD_REQUEST", "消息太长了")
            rid = msg.get("id")
            if not s.known:
                payload = msg.get("payload")
                token = payload.get("token") if isinstance(payload, dict) else None
                if msg.get("type") != "hello" or not isinstance(token, str) or \
                        not hmac.compare_digest(token.encode("utf-8"), self.token.encode("utf-8")):
                    s.send(answer(rid, error=BridgeError("UNAUTHORIZED", "没有通过验证")))
                    return False
                # The native browser host forwards later requests verbatim.
                # Only the original authenticated handshake can opt a session
                # into desktop-only APIs. A second hello cannot promote it.
                s.desktop = msg.get("origin") == "entry:desktop"
                s.known = True
                s.display_queue = payload.get("queue_view") == "display"
            if msg.get("kind") != "req":
                return True                      # nothing we know: ignored
            check(msg)
        except BridgeError as e:
            s.send(answer(rid, error=e))
            return s.known
        payload = msg.get("payload") or {}
        if msg["type"] == "ping":
            s.send(answer(rid, {"c": payload.get("c"), "s": now()}))
        elif msg["type"] == "subscribe":
            topics = payload.get("topics")
            s.topics = {t for t in topics if isinstance(t, str)} if isinstance(topics, list) else set()
            s.send(answer(rid, {"topics": sorted(s.topics)}))
        else:
            self.bridge.post(self._run, s, msg, payload)
        return True

    async def _run(self, s, msg, payload):
        origin = clean_text(msg.get("origin"), 40)
        if not origin.startswith("entry:") or origin == "entry:mpv":
            origin = "entry:unknown"
        rid = msg.get("id")
        try:
            if origin == "entry:desktop" and not s.desktop:
                raise BridgeError("FORBIDDEN", "请在桌面播放器中操作")
            res = await self.bridge.command(msg["type"], payload, origin)
        except BridgeError as e:
            s.send(answer(rid, error=e))
            return
        except Exception:
            log.exception("request %s", msg["type"])
            s.send(answer(rid, error=BridgeError("INTERNAL_ERROR", "出错了（详情见 yiqikan.log）")))
            return
        if not asyncio.isfuture(res):
            s.result(rid, msg["type"], res if isinstance(res, dict) else {})
            return

        def done(fut):
            r = fut.result()
            if isinstance(r, BridgeError):
                s.send(answer(rid, error=r))
            else:
                s.result(rid, msg["type"], r)
        res.add_done_callback(done)
