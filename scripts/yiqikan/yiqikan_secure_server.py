# -*- coding: utf-8 -*-
"""Standalone encrypted room server, packaged as a standard-library zipapp."""
import argparse
import asyncio
from collections import OrderedDict
import ipaddress
import json
import logging
import os
from pathlib import Path
import signal
import socket
import sys

from yqk.common import APP_VERSION, MAX_LINE, BridgeError, RateLimit, now
from yqk.room_transport import context, new_key, port_number
from yqk.server import Server


SERVICE = "一起看 v" + APP_VERSION + " 加密房间服务"


def load_code(path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text(encoding="ascii").strip()
    code = new_key()
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(code + "\n")
    return code


class Admission:
    """Charge each accepted TCP socket before TLS. Keep one full room behind a NAT viable."""

    RATE, BURST = 8, 64
    PER_SOURCE, TOTAL, MAX_SOURCES = 64, 512, 4096

    def __init__(self):
        self.active = {}
        self.cooldown = OrderedDict()
        self.current = self.refused = 0

    @staticmethod
    def source(ip):
        addr = ipaddress.ip_address(ip)
        if addr.version == 4:
            return addr.packed
        if addr.ipv4_mapped:
            return addr.ipv4_mapped.packed
        return addr.packed[:8]  # One bucket per IPv6 /64, irrespective of temporary suffixes.

    def expire(self, t):
        while self.cooldown and next(iter(self.cooldown.values()))[0] <= t:
            self.cooldown.popitem(last=False)

    def take(self, ip):
        key, t = self.source(ip), now()
        self.expire(t)
        if self.current >= self.TOTAL:
            self.refused += 1
            return None
        if key in self.active:
            count, bucket = self.active[key]
        elif key in self.cooldown:
            count, bucket = 0, self.cooldown[key][1]
        elif len(self.active) + len(self.cooldown) < self.MAX_SOURCES:
            count, bucket = 0, RateLimit(self.RATE, self.BURST)
        else:
            self.refused += 1
            return None
        if count >= self.PER_SOURCE or not bucket.allow(t):
            self.refused += 1
            return None
        self.cooldown.pop(key, None)
        self.active[key] = (count + 1, bucket)
        self.current += 1
        return key

    def release(self, key):
        count, bucket = self.active[key]
        self.current -= 1
        if count > 1:
            self.active[key] = count - 1, bucket
        else:
            del self.active[key]
            self.cooldown[key] = (now() + self.BURST / self.RATE, bucket)


class SecureServer(Server):
    """Standalone only. Embedded LAN servers keep the existing asyncio listener."""

    def __init__(self):
        super().__init__()
        self.gate = Admission()
        self.started = now()
        self.listeners = []
        self.clients = set()
        self.handshakes = set()
        self.unclaimed = set()
        self.stopping = False
        self.failures = self.errors = 0

    async def start(self, host, port, tls):
        if not tls:
            raise ValueError("TLS required")
        # CLI accepts both the bare socket address and the bracketed spelling
        # used in invitations. Never silently turn a malformed host into '*'.
        if host and host.startswith("[") and host.endswith("]"):
            host = str(ipaddress.IPv6Address(host[1:-1]))
        loop = asyncio.get_running_loop()
        addresses = await loop.getaddrinfo(host or None, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
        try:
            for family, _, _, _, address in dict.fromkeys(addresses):
                sock = socket.create_server(address, family=family, backlog=100)
                sock.setblocking(False)
                self.listeners.append((sock, asyncio.create_task(self._accept(sock, tls))))
            self._tick = asyncio.create_task(self._ticker())
        except BaseException:
            await self.stop()
            raise

    @property
    def port(self):
        return self.listeners[0][0].getsockname()[1] if self.listeners else None

    async def _accept(self, sock, tls):
        loop = asyncio.get_running_loop()
        accepted = 0
        while not self.stopping:
            try:
                client, address = await loop.sock_accept(sock)
            except ConnectionError:
                continue
            except OSError:
                self.errors += 1
                await asyncio.sleep(0.25)
                continue
            key = self.gate.take(address[0])
            if key is None:
                client.close()
            else:
                self.unclaimed.add(client)
                task = asyncio.create_task(self._serve(client, tls))
                self.clients.add(task)
                self.handshakes.add(task)
                # Covers cancellation before _serve starts, including during shutdown.
                task.add_done_callback(lambda done, c=client, k=key: self._released(done, c, k))
            # A selector can return ready sockets synchronously for a whole backlog.
            accepted += 1
            if accepted % 16 == 0:
                await asyncio.sleep(0)

    def _released(self, task, sock, key):
        self.clients.discard(task)
        self.handshakes.discard(task)
        self.gate.release(key)
        if sock in self.unclaimed:
            self.unclaimed.remove(sock)
            sock.close()
        if not task.cancelled() and task.exception() is not None:
            self.errors += 1

    async def _serve(self, client, tls):
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=MAX_LINE)
        protocol = asyncio.StreamReaderProtocol(reader)
        try:
            self.unclaimed.remove(client)  # asyncio owns the socket from here.
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol, client, ssl=tls, ssl_handshake_timeout=8, ssl_shutdown_timeout=1)
        except (OSError, asyncio.TimeoutError):
            self.failures += 1
            return
        self.handshakes.discard(asyncio.current_task())
        writer = asyncio.StreamWriter(transport, protocol, reader, loop)
        try:
            if not self.stopping:
                await super()._handle(reader, writer)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, asyncio.TimeoutError):
                pass

    def health(self):
        status = "running" if self.listeners and all(not t.done() for _, t in self.listeners) else "offline"
        return {"status": "stopping" if self.stopping else status, "version": APP_VERSION,
                "uptime_s": int(now() - self.started), "connections": self.gate.current,
                "handshakes": len(self.handshakes), "joined": sum(c.member is not None for c in self.conns),
                "active_rooms": sum(bool(r.members) for r in self.rooms.values()),
                "limited": self.gate.refused, "handshake_failures": self.failures, "errors": self.errors}

    async def stop(self):
        self.stopping = True
        for _, task in self.listeners:
            task.cancel()
        await asyncio.gather(*(task for _, task in self.listeners), return_exceptions=True)
        for sock, _ in self.listeners:
            sock.close()
        self.listeners.clear()
        for task in self.handshakes:
            task.cancel()
        # Queue the existing protocol notification before the FIFO close sentinel.
        self.say_goodbye("服务器关闭了房间")
        await super().stop()
        if self.clients:
            _, pending = await asyncio.wait(self.clients.copy(), timeout=2)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)


def emit(status):
    print(json.dumps(status, separators=(",", ":")), flush=True)


async def run(options):
    port = port_number(options.port)
    tls = context(load_code(options.key_file), server=True)
    server = SecureServer()
    await server.start(host=options.host, port=port, tls=tls)
    previous = {}
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()

    def request_stop(*_):
        loop.call_soon_threadsafe(stop.set)

    try:
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, name):
                sig = getattr(signal, name)
                previous[sig] = signal.signal(sig, request_stop)
        print(SERVICE + "已启动  TCP %d" % port, flush=True)
        print("请保管好连接码文件，仅发给可信的观影成员。", flush=True)
        interval = getattr(options, "health_interval", 0)
        next_report = now() + interval if interval else float("inf")
        while not stop.is_set():
            t = now()
            server.gate.expire(t)
            if t >= next_report:
                emit(server.health())
                next_report = t + interval
            try:
                await asyncio.wait_for(stop.wait(), min(8, next_report - t))
            except asyncio.TimeoutError:
                pass
    finally:
        try:
            await server.stop()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def main():
    ap = argparse.ArgumentParser(description=SERVICE)
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只在本机运行")
    ap.add_argument("--port", default=8999, type=int, help="TCP 监听端口，默认 8999")
    ap.add_argument("--key-file", type=Path, default=Path("yiqikan-room.key"), help="连接码文件，首次启动自动生成")
    ap.add_argument("--check", action="store_true", help="只检查本机加密运行环境，不监听、不访问连接码文件")
    ap.add_argument("--health-interval", type=int, default=0, help="每隔多少秒输出脱敏 JSON 摘要，0 为关闭")
    options = ap.parse_args()
    if not 0 <= options.health_interval <= 3600:
        ap.error("--health-interval 仅支持 0 到 3600 秒")
    if options.check:
        try:
            context(new_key(), server=True)
        except (ValueError, BridgeError, OSError):
            emit({"status": "unavailable", "version": APP_VERSION})
            return 1
        emit({"status": "ready", "version": APP_VERSION})
        return 0
    # Embedded servers retain their logger. The stand-alone process exposes
    # aggregate counters only, never the peer addresses in connection warnings.
    logging.getLogger("yiqikan.server").disabled = True
    try:
        asyncio.run(run(options), debug=False)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, BridgeError):
        sys.exit("未能启动服务，请检查监听设置、连接码文件和加密运行环境。")


if __name__ == "__main__":
    sys.exit(main())
