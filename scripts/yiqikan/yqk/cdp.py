# -*- coding: utf-8 -*-
"""Minimal Chrome DevTools Protocol client over a hand-written WebSocket
(standard library only). Enough for Edge/Chrome: commands, events and
flattened target sessions."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import struct
from urllib.parse import urlsplit

log = logging.getLogger("yiqikan.cdp")

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class CDPError(Exception):
    pass


def _mask(data: bytes, key: bytes) -> bytes:
    n = len(data)
    if not n:
        return data
    k = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(k, "little")).to_bytes(n, "little")


class CDP:
    def __init__(self):
        self.reader = None
        self.writer = None
        self.on_event = None          # callback(method, params, session_id)
        self.closed = None
        self._id = 0
        self._pending = {}
        self._task = None

    async def connect(self, ws_url, timeout=10.0):
        parts = urlsplit(ws_url)
        host, port = parts.hostname, parts.port or 80
        path = parts.path or "/"
        self.closed = asyncio.Event()
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, limit=64 * 1024 * 1024), timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (path, host, port, key)
        self.writer.write(req.encode())
        head = await asyncio.wait_for(self.reader.readuntil(b"\r\n\r\n"), timeout)
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise CDPError("websocket handshake failed: %r" % status)
        expect = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest())
        if expect not in head:
            raise CDPError("bad websocket accept key")
        self._task = asyncio.ensure_future(self._read_loop())

    async def _read_frame(self):
        b1, b2 = await self.reader.readexactly(2)
        fin, op = b1 & 0x80, b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", await self.reader.readexactly(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
        key = await self.reader.readexactly(4) if b2 & 0x80 else None
        data = await self.reader.readexactly(n)
        if key:
            data = _mask(data, key)
        return bool(fin), op, data

    async def _read_loop(self):
        buf = bytearray()
        try:
            while True:
                fin, op, data = await self._read_frame()
                if op == 0x8:          # close
                    break
                if op == 0x9:          # ping
                    self._send_frame(data, 0xA)
                    continue
                if op == 0xA:
                    continue
                if op in (0x1, 0x2):
                    buf = bytearray(data)
                else:                  # continuation
                    buf += data
                if not fin:
                    continue
                try:
                    msg = json.loads(buf.decode("utf-8"))
                except ValueError:
                    continue
                self._dispatch(msg)
        except (asyncio.IncompleteReadError, ConnectionError, OSError) as e:
            log.info("cdp connection ended: %s", e)
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(CDPError("browser connection closed"))
            self._pending.clear()
            self.closed.set()

    def _dispatch(self, msg):
        if "id" in msg:
            fut = self._pending.pop(msg["id"], None)
            if fut is not None and not fut.done():
                fut.set_result(msg)
        elif "method" in msg and self.on_event:
            try:
                self.on_event(msg["method"], msg.get("params") or {}, msg.get("sessionId"))
            except Exception:
                log.exception("cdp event handler failed")

    def _send_frame(self, payload: bytes, op=0x1):
        if self.writer is None or self.closed.is_set():
            raise CDPError("browser not connected")
        n = len(payload)
        head = bytearray([0x80 | op])
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        key = os.urandom(4)
        self.writer.write(bytes(head) + key + _mask(payload, key))

    async def send(self, method, params=None, session=None, timeout=15.0):
        self._id += 1
        mid = self._id
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        try:
            self._send_frame(json.dumps(msg, ensure_ascii=False).encode("utf-8"))
            res = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise CDPError("timeout: " + method)
        finally:
            self._pending.pop(mid, None)
        if "error" in res:
            raise CDPError("%s: %s" % (method, res["error"].get("message")))
        return res.get("result") or {}

    def close(self):
        if self.writer is not None:
            try:
                self._send_frame(b"", 0x8)
            except Exception:
                pass
            try:
                self.writer.close()
            except Exception:
                pass
