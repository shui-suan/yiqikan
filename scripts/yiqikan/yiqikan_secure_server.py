# -*- coding: utf-8 -*-
"""Standalone encrypted room server, packaged as a standard-library zipapp."""
import argparse
import asyncio
from collections import OrderedDict
import errno
import ipaddress
import json
import logging
import os
from pathlib import Path
import signal
import socket
import stat
import sys

from yqk.common import APP_VERSION, MAX_LINE, BridgeError, RateLimit, now

try:
    import ssl
except ImportError:
    # A minimal Python build may omit _ssl. Avoid a traceback containing the
    # install path even before room_transport can be imported.
    if __name__ == "__main__" and ("--check" in sys.argv or "--preflight" in sys.argv):
        report = {"status": "unavailable", "version": APP_VERSION}
        if "--preflight" in sys.argv:
            report.update(python313=sys.version_info >= (3, 13), tls13_psk=False)
        print(json.dumps(report, separators=(",", ":")))
        sys.exit(1)
    raise

from yqk.room_transport import context, key_bytes, new_key, port_number
from yqk.server import MAX_ROOMS, Server


SERVICE = "一起看 v" + APP_VERSION + " 加密房间服务"
DEFAULT_HOST_GRACE = 18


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


def valid_grace(seconds):
    return type(seconds) is int and 0 <= seconds <= 60


def valid_room_limit(limit):
    return type(limit) is int and 1 <= limit <= Admission.TOTAL


class SecureServer(Server):
    """Standalone only. Embedded LAN servers keep the existing asyncio listener."""

    def __init__(self, *, host_grace=DEFAULT_HOST_GRACE, max_rooms=MAX_ROOMS):
        if not valid_grace(host_grace) or not valid_room_limit(max_rooms):
            raise ValueError("invalid standalone server limits")
        super().__init__(max_rooms=max_rooms)
        self.owner_grace = host_grace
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


def probe_tls():
    """Exercise both callbacks without ever opening a connection or loading the real PSK."""
    try:
        code = new_key()
        a, b = ssl.MemoryBIO(), ssl.MemoryBIO()
        client = context(code).wrap_bio(a, b, server_hostname="localhost")
        server = context(code, server=True).wrap_bio(b, a, server_side=True)
        for _ in range(8):
            for endpoint in (client, server):
                try:
                    endpoint.do_handshake()
                except ssl.SSLWantReadError:
                    pass
            if client.version() and server.version():
                return client.version() == server.version() == "TLSv1.3" and client.session_reused
    except (OSError, ValueError, BridgeError, AttributeError, NotImplementedError):
        pass
    return False


def probe_key(path):
    """Read at most one small regular file. Never create or replace a connection code."""
    try:
        path = path.absolute()
        if os.name == "nt":
            import ctypes
            if (path.drive.startswith("\\\\") or not hasattr(os.path, "isreserved")
                    or os.path.isreserved(path) or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
                return "unavailable"
        for part in (*reversed(path.parents), path):
            try:
                info = part.lstat()
            except FileNotFoundError:
                if part == path and os.access(path.parent, os.W_OK | os.X_OK):
                    return "new"
                return "unavailable"
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return "unavailable"
        if not stat.S_ISREG(info.st_mode):
            return "unavailable"
        with path.open("rb") as source:
            data = source.read(257)
        if len(data) > 256:
            return "invalid"
        key_bytes(data.decode("ascii").strip())
        return "valid"
    except (ValueError, BridgeError):
        return "invalid"
    except (OSError, ImportError):
        return "unavailable"


def probe_bind(host, port):
    """Literal addresses only, so a local check cannot trigger a DNS lookup."""
    try:
        port = port_number(port)
        if host.startswith("[") and host.endswith("]"):
            addr = ipaddress.IPv6Address(host[1:-1])
        else:
            addr = ipaddress.ip_address(host)
        if addr.is_multicast or "%" in host:
            return "invalid"
        family = socket.AF_INET6 if addr.version == 6 else socket.AF_INET
        with socket.create_server((str(addr), port), family=family, backlog=1):
            return "ready"
    except (BridgeError, ValueError):
        return "invalid"
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            return "in_use"
        if isinstance(exc, PermissionError):
            return "denied"
        return "unavailable"


def preflight(options):
    runtime = sys.version_info >= (3, 13)
    tls = probe_tls()
    interval = 0 <= options.health_interval <= 3600
    key = probe_key(options.key_file)
    bind = probe_bind(options.host, options.port)
    grace = valid_grace(options.host_grace)
    rooms = valid_room_limit(options.max_rooms)
    ok = runtime and tls and interval and grace and rooms and key in ("new", "valid") and bind == "ready"
    # Keep the old probe's exact shape. Never echo a rejected argument.
    limits = {}
    if options.json or not grace or not rooms:
        limits = dict(host_grace=options.host_grace if grace else None,
                      max_rooms=options.max_rooms if rooms else None)
    emit(dict(status="ready" if ok else "unavailable", version=APP_VERSION, python313=runtime,
              tls13_psk=tls, key_file=key, bind=bind, health_interval=interval, **limits))
    return 0 if ok else 1


class ServerParser(argparse.ArgumentParser):
    def error(self, message):
        # Invalid types and unknown flags normally echo arbitrary command-line input.
        if "--preflight" in sys.argv[1:] or "--json" in sys.argv[1:]:
            emit(dict(status="invalid_arguments", version=APP_VERSION))
            self.exit(2)
        super().error(message)


async def run(options):
    port = port_number(options.port)
    server = SecureServer(host_grace=getattr(options, "host_grace", DEFAULT_HOST_GRACE),
                          max_rooms=getattr(options, "max_rooms", MAX_ROOMS))
    tls = context(load_code(options.key_file), server=True)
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
    ap = ServerParser(description=SERVICE, allow_abbrev=False)
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只在本机运行")
    ap.add_argument("--port", default=8999, type=int, help="TCP 监听端口，默认 8999")
    ap.add_argument("--key-file", type=Path, default=Path("yiqikan-room.key"), help="连接码文件，首次启动自动生成")
    checks = ap.add_mutually_exclusive_group()
    checks.add_argument("--check", action="store_true", help="只检查本机加密运行环境，不监听、不访问连接码文件")
    checks.add_argument("--preflight", action="store_true",
                        help="离线预检加密握手、连接码配置与监听端口，短暂试绑定后退出")
    ap.add_argument("--json", action="store_true", help="与 --preflight 同用，在脱敏 JSON 中列出宽限秒数和房间上限")
    ap.add_argument("--host-grace", type=int, default=DEFAULT_HOST_GRACE,
                    help="房主意外断线保留秒数（0–60，默认 %(default)s，0 关闭）")
    ap.add_argument("--max-rooms", type=int, default=MAX_ROOMS,
                    help=f"最大并发房间数（1–{Admission.TOTAL}，默认 %(default)s）")
    ap.add_argument("--health-interval", type=int, default=0, help="每隔多少秒输出脱敏 JSON 摘要，0 为关闭")
    options = ap.parse_args()
    if options.preflight:
        return preflight(options)
    if options.json:
        ap.error("--json 仅用于 --preflight")
    if not valid_grace(options.host_grace):
        ap.error("--host-grace 仅支持 0 到 60 秒")
    if not valid_room_limit(options.max_rooms):
        ap.error(f"--max-rooms 仅支持 1 到 {Admission.TOTAL} 间房")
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
