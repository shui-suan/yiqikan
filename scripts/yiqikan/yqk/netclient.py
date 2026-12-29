# -*- coding: utf-8 -*-
"""Connection from the companion to a yiqikan server, with reconnects and
clock synchronisation (offset between local and server monotonic clocks)."""
from __future__ import annotations

import asyncio
import logging
import secrets
import ssl

from .common import APP_VERSION, MAX_LINE, PROTO_VERSION, as_number, as_pos, auth_digest, decode, encode, now

log = logging.getLogger("yiqikan.net")

# Rooms send sync every second. Allow two missed 5-second pings as well
# before reconnecting a socket which has stopped delivering any data.
SILENCE_TIMEOUT = 12


def clock_stamp(msg):
    """Reject invalid clock frames before they can reset the room watchdog."""
    if not isinstance(msg, dict):
        return None
    at, rev = as_number(msg.get("at")), msg.get("rev")
    if (at is None or abs(at) > 1e12 or type(rev) is not int or not 0 <= rev < 2**63
            or type(msg.get("paused")) is not bool or as_pos(msg.get("pos")) is None):
        return None
    return rev, at


class AuthError(Exception):
    pass


class NetClient:
    def __init__(self, host, port, name, room, password, sid, on_message, on_status, tls=None):
        self.host = host
        self.tls = tls
        self._has_joined = False
        self._received_room = False
        self._pending = None
        self.port = port
        self.name = name
        self.hall = True
        self.nitro = False
        self.ballot = False
        self.spire = False
        self.coop = False
        self.spotlight = False
        self.interactions = self.pulse = self.presence = self.episode_match = self.shield = False
        self.spoiler = self.party = self.countdown = False
        self.afterglow = self.chain = False
        self.live_capable = False
        self.relay = None
        self.room = room
        self.password = password or ""
        self.sid = sid
        self._resume_key = None
        self._can_leave = False
        self.on_message = on_message      # callback(dict)
        self.on_status = on_status        # callback(kind, text)
        self.connected = False
        self.stopped = False
        self.writer = None
        self._samples = []
        self.offset = None                # server_time - local_time
        self.rtt = None

    @property
    def round_trips(self):
        return tuple(rtt for rtt, _ in self._samples)

    def server_now(self):
        return None if self.offset is None else now() + self.offset

    def to_local(self, server_t):
        """Convert a server timestamp into the local monotonic clock."""
        server_t = as_number(server_t)
        if self.offset is None or server_t is None:
            return now()
        return server_t - self.offset

    async def _wait(self, coro):
        # stop() also has to interrupt a connection attempt or backoff, when
        # there isn't a live writer yet. Don't cancel the caller of run().
        self._pending = asyncio.ensure_future(coro)
        try:
            await self._pending
        except asyncio.CancelledError:
            if not self.stopped:
                raise
        finally:
            self._pending = None

    async def run(self):
        delay = 1.0
        while not self.stopped:
            self._received_room = False
            try:
                await self._wait(self._session())
            except AuthError as e:
                self.on_status("auth_failed", str(e))
                self.stopped = True
                break
            except (OSError, ConnectionError, asyncio.TimeoutError,
                    asyncio.IncompleteReadError, ValueError) as e:
                if not self.stopped:
                    # A local policy can deny even ::1 before TLS starts. Don't
                    # misreport it as an invalid invitation or wait for timeout.
                    # Keep normal retries for a previously connected guest.
                    if (isinstance(e, PermissionError) and not self._has_joined
                            and self.tls is not None and ":" in self.host):
                        self.on_status("ipv6_denied", "系统拒绝了 IPv6 连接，请检查本机网络权限，或改用 IPv4 邀请")
                        self.stopped = True
                        break
                    self.on_status("disconnected", str(e) or e.__class__.__name__)
            finally:
                self.connected = False
                self.writer = None
            if self.stopped:
                break
            # A healthy session normally ends *by throwing* on EOF. Reset the
            # delay on an actual room snapshot, not a clean coroutine return.
            if self._received_room:
                delay = 1.0
            await self._wait(asyncio.sleep(delay))
            delay = min(delay * 2, 15.0)

    async def _first_snapshot(self, reader):
        # A transport can still send pongs while its room is unavailable.
        # Keep one deadline across all messages until we have a baseline.
        deadline = now() + SILENCE_TIMEOUT
        while True:
            remaining = deadline - now()
            if remaining <= 0:
                raise asyncio.TimeoutError("等待房间状态超时")
            line = await asyncio.wait_for(reader.readline(), remaining)
            if not line:
                raise ConnectionError("未收到房间状态，服务器关闭了连接")
            msg = decode(line)
            if msg["t"] in ("room", "bye"):
                return msg
            if msg["t"] == "error":
                raise ConnectionError(msg.get("text") or "房间暂不可用")

    async def _session(self):
        try:
            if self.relay is not None:
                reader, writer = await asyncio.wait_for(self.relay.connect(self.tls), 12)
            else:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port, limit=MAX_LINE * 16, ssl=self.tls), 10)
        except ConnectionResetError as e:
            # On Windows OpenSSL can report a PSK mismatch as a TCP reset.
            # Diagnose it on entry, but retry transient resets on reconnect.
            if self.tls is not None and not self._has_joined:
                raise AuthError("加密连接被中断，请检查邀请、服务端连接码和 TCP 转发设置") from e
            raise
        except ssl.SSLError as e:
            if self.tls is not None and not self._has_joined:
                raise AuthError("加密握手失败，请检查邀请、连接码和 TCP 转发设置") from e
            raise
        ping_task = None
        try:
            if self.stopped:
                return
            if self.tls is not None:
                channel = writer.get_extra_info("ssl_object")
                if channel is None or not channel.session_reused:
                    raise AuthError("未能验证房间连接码")
            welcome = decode(await asyncio.wait_for(reader.readline(), 10))
            if self.stopped:
                return
            if welcome.get("t") != "welcome":
                raise ConnectionError("这不是 yiqikan 服务器")
            if welcome.get("v") != PROTO_VERSION:
                raise AuthError("服务器协议版本 v%s 与插件 v%d 不兼容" % (welcome.get("v"), PROTO_VERSION))
            hello = {"t": "hello", "v": PROTO_VERSION, "client": "yiqikan/" + APP_VERSION,
                     "name": self.name, "room": self.room, "sid": self.sid}
            grace = welcome.get("owner_grace")
            if self.tls is not None and self.sid and type(grace) in (int, float) and 0 < grace <= 60:
                # Per NetClient, not the plugin's process-wide sid. Never expose
                # this proof in snapshots, JS events, invitations or logs.
                if self._resume_key is None:
                    self._resume_key = secrets.token_hex(32)
                hello["resume_key"] = self._resume_key
            if self.ballot and welcome.get("ballot") is True:
                hello["ballot"] = True
            if self.spire and self.sid and welcome.get("spire") is True:
                hello["spire"] = True
            features = ("afterglow", "chain", "coop", "spotlight", "pulse", "presence",
                        "episode_match", "interactions", "shield", "spoiler", "party", "countdown")
            for key in features:
                if self.sid and getattr(self, key) and welcome.get(key) is True:
                    hello[key] = True
            unsupported = {k for k in features if k not in hello}
            if "interactions" in unsupported:
                unsupported.update(("dub", "laser", "auto_wait"))
            if "spotlight" in unsupported:
                unsupported.add("spotlight_signal")
            if "coop" in unsupported:
                unsupported.add("coop_signal")
            if self.nitro and welcome.get("nitro") is True:
                hello["nitro"] = True
            if welcome.get("live") is True:
                hello["live"] = True
            if welcome.get("art") is True:
                hello["art"] = True
            if welcome.get("hall") is True and (self.hall or "art" not in hello):
                # Pre-costume halls cannot subscribe again without reconnecting.
                hello["hall"] = True
            if welcome.get("auth"):
                if not self.password:
                    raise AuthError("服务器需要密码，请在 yiqikan.conf 里填写 password")
                hello["auth"] = auth_digest(self.password, str(welcome.get("nonce", "")))
            writer.write(encode(hello))
            await writer.drain()
            first = decode(await asyncio.wait_for(reader.readline(), 10))
            if self.stopped:
                return
            if first.get("t") == "error":
                if first.get("code") in ("bad_password", "version"):
                    raise AuthError(first.get("text", "被服务器拒绝"))
                raise ConnectionError(first.get("text", "被服务器拒绝"))
            if first.get("t") != "joined":
                raise ConnectionError("握手失败")
            self._has_joined = True
            # Keep the exact server-assigned seat if the first snapshot is lost.
            self.name = first.get("name", self.name)
            self.room = first.get("room", self.room)
            snapshot = await self._first_snapshot(reader)
            if self.stopped:
                return
            if snapshot["t"] == "bye":
                self.on_message(snapshot)
                self.stopped = True
                return
            # Don't let local controls act on the previous room's state
            # while its replacement is still in flight.
            self._received_room = True
            self.writer = writer
            self.connected = True
            self.live_capable = hello.get("live") is True
            self._can_leave = "resume_key" in hello
            self.on_status("connected", welcome.get("motd", ""))
            for key in unsupported:
                snapshot.pop(key, None)
            self.on_message(first)
            self.on_message(snapshot)
            ping_task = asyncio.ensure_future(self._pinger())
            # A room emits its clock every second, including when paused.
            # Chat and pong traffic can survive a stalled room ticker.
            deadline = now() + SILENCE_TIMEOUT
            last = clock_stamp(snapshot.get("state"))
            while not self.stopped:
                remaining = deadline - now()
                if remaining <= 0:
                    raise asyncio.TimeoutError("等待房间时钟超时")
                line = await asyncio.wait_for(reader.readline(), remaining)
                if not line:
                    raise ConnectionError("服务器关闭了连接")
                msg = decode(line)
                if msg["t"] in unsupported:
                    continue
                if msg["t"] == "room":
                    for key in unsupported:
                        msg.pop(key, None)
                elif msg["t"] == "joined":
                    self.name = msg.get("name", self.name)
                    self.room = msg.get("room", self.room)
                if msg["t"] in ("sync", "state", "room"):
                    stamp = clock_stamp(msg.get("state") if msg["t"] == "room" else msg)
                    # A fresh snapshot can replace the room and reset its revision.
                    if stamp is None or (msg["t"] != "room" and last and stamp < last):
                        continue
                    if msg["t"] != "room" and stamp == last and not msg["paused"]:
                        continue
                    deadline = now() + SILENCE_TIMEOUT
                    last = stamp
                if msg["t"] == "pong":
                    self._on_pong(msg)
                else:
                    self.on_message(msg)
        finally:
            self.connected = False
            self._can_leave = False
            self.writer = None
            # A new connection may even use a different monotonic origin.
            self.offset = self.rtt = None
            self._samples.clear()
            self.live_capable = False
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
        c, s = as_number(msg.get("c")), as_number(msg.get("s"))
        if c is None or s is None or abs(s) > 1e12:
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
        if self._can_leave and not self.stopped:
            self.send({"t": "leave"})
        self._resume_key = None
        self.stopped = True
        if self._pending is not None:
            self._pending.cancel()
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
