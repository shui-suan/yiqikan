# -*- coding: utf-8 -*-
"""Connection from the companion to a yiqikan server, with reconnects and
clock synchronisation (offset between local and server monotonic clocks)."""
from __future__ import annotations

import asyncio
import logging
import ssl

from .common import APP_VERSION, MAX_LINE, PROTO_VERSION, auth_digest, decode, encode, now

log = logging.getLogger("yiqikan.net")


class AuthError(Exception):
    pass


class NetClient:
    def __init__(self, host, port, name, room, password, sid, on_message, on_status, tls=None):
        self.host = host
        self.tls = tls
        self._has_joined = False
        self.port = port
        self.name = name
        self.room = room
        self.password = password or ""
        self.sid = sid
        self.on_message = on_message      # callback(dict)
        self.on_status = on_status        # callback(kind, text)
        self.connected = False
        self.stopped = False
        self.writer = None
        self._samples = []
        self.offset = None                # server_time - local_time
        self.rtt = None

    def server_now(self):
        return None if self.offset is None else now() + self.offset

    def to_local(self, server_t):
        """Convert a server timestamp into the local monotonic clock."""
        if self.offset is None or server_t is None:
            return now()
        return server_t - self.offset

    async def run(self):
        delay = 1.0
        while not self.stopped:
            try:
                await self._session()
                delay = 1.0
            except AuthError as e:
                self.on_status("auth_failed", str(e))
                self.stopped = True
                break
            except (OSError, ConnectionError, asyncio.TimeoutError,
                    asyncio.IncompleteReadError, ValueError) as e:
                if not self.stopped:
                    self.on_status("disconnected", str(e) or e.__class__.__name__)
            finally:
                self.connected = False
                self.writer = None
            if self.stopped:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 15.0)

    async def _session(self):
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, limit=MAX_LINE * 16, ssl=self.tls), 10)
        except ConnectionResetError as e:
            # On Windows OpenSSL can report a PSK mismatch as a TCP reset.
            # Diagnose it on entry, but retry transient resets on reconnect.
            if self.tls is not None and not self._has_joined:
                raise AuthError("加密连接被中断，请检查邀请、服务端连接码和 TCP 转发设置") from e
            raise
        except ssl.SSLError as e:
            if self.tls is not None:
                raise AuthError("加密握手失败，请检查邀请、连接码和 TCP 转发设置") from e
            raise
        ping_task = None
        try:
            if self.tls is not None:
                channel = writer.get_extra_info("ssl_object")
                if channel is None or not channel.session_reused:
                    raise AuthError("未能验证房间连接码")
            welcome = decode(await asyncio.wait_for(reader.readline(), 10))
            if welcome.get("t") != "welcome":
                raise ConnectionError("这不是 yiqikan 服务器")
            if welcome.get("v") != PROTO_VERSION:
                raise AuthError("服务器协议版本 v%s 与插件 v%d 不兼容" % (welcome.get("v"), PROTO_VERSION))
            hello = {"t": "hello", "v": PROTO_VERSION, "client": "yiqikan/" + APP_VERSION,
                     "name": self.name, "room": self.room, "sid": self.sid}
            if welcome.get("auth"):
                if not self.password:
                    raise AuthError("服务器需要密码，请在 yiqikan.conf 里填写 password")
                hello["auth"] = auth_digest(self.password, str(welcome.get("nonce", "")))
            writer.write(encode(hello))
            await writer.drain()
            first = decode(await asyncio.wait_for(reader.readline(), 10))
            if first.get("t") == "error":
                if first.get("code") in ("bad_password", "version"):
                    raise AuthError(first.get("text", "被服务器拒绝"))
                raise ConnectionError(first.get("text", "被服务器拒绝"))
            if first.get("t") != "joined":
                raise ConnectionError("握手失败")
            self.writer = writer
            self.connected = True
            self._has_joined = True
            self._samples = []
            self.name = first.get("name", self.name)
            self.room = first.get("room", self.room)
            self.on_status("connected", welcome.get("motd", ""))
            self.on_message(first)
            ping_task = asyncio.ensure_future(self._pinger())
            while True:
                line = await asyncio.wait_for(reader.readline(), 30)
                if not line:
                    raise ConnectionError("服务器关闭了连接")
                msg = decode(line)
                if msg["t"] == "pong":
                    self._on_pong(msg)
                else:
                    self.on_message(msg)
        finally:
            self.connected = False
            self.writer = None
            if ping_task:
                ping_task.cancel()
            try:
                writer.close()
            except Exception:
                pass

    async def _pinger(self):
        # a quick burst for a good first estimate, then every 5 seconds
        for _ in range(5):
            self.send({"t": "ping", "c": now()})
            await asyncio.sleep(0.15)
        while True:
            self.send({"t": "ping", "c": now()})
            await asyncio.sleep(5)

    def _on_pong(self, msg):
        c, s = msg.get("c"), msg.get("s")
        if not isinstance(c, (int, float)) or not isinstance(s, (int, float)):
            return
        t1 = now()
        rtt = t1 - c
        if rtt < 0 or rtt > 10:
            return
        self._samples.append((rtt, s - (c + rtt / 2.0)))
        self._samples = self._samples[-12:]
        # the sample with the smallest round trip is the most trustworthy
        self.offset = min(self._samples)[1]
        self.rtt = rtt

    def send(self, msg):
        if self.writer is None or not self.connected:
            return False
        try:
            self.writer.write(encode(msg))
            return True
        except (ConnectionError, OSError, RuntimeError):
            return False

    def stop(self):
        self.stopped = True
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
