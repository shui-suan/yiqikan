"""Standalone opt-in Yiqikan relay. Python 3.13+ with TLS 1.3 PSK.

All channels are incoming. Pair only a guest authenticated to a live route and
a fresh host data connection with a matching one-use ticket. The application
inside the pipe performs its own, independent room TLS handshake.
"""
import argparse
import asyncio
import base64
import binascii
from dataclasses import dataclass, field
import os
import re
import secrets
import socket
import ssl
import stat
import sys
import time

IDENTITY = "yiqikan-relay-1"
HANDSHAKE_TIMEOUT = 6
CONTROL_TIMEOUT = 30
TICKET_TIMEOUT = 10
IDLE_TIMEOUT = 90
WRITE_TIMEOUT = 10
MAX_PENDING = 128
MAX_CONNECTIONS = 2048
MAX_GUESTS = 50
CHUNK = 32 * 1024
BYTES_PER_SECOND = 256 * 1024


def _decode(code):
    if isinstance(code, str) and re.fullmatch(r"[a-zA-Z0-9_-]{43}", code):
        try:
            key = base64.urlsafe_b64decode(code + "=")
            if len(key) == 32 and base64.urlsafe_b64encode(key).decode()[:-1] == code:
                return key
        except (ValueError, binascii.Error):
            pass
    raise ValueError("invalid relay key")


def load_code(path):
    """Never replace damaged keys or follow a symlink. Use a private key directory."""
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                               getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
            f.write(secrets.token_urlsafe(32).encode() + b"\n")
    except FileExistsError:
        pass
    info = os.lstat(path)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 64
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or os.name != "nt" and info.st_mode & 0o077):
        raise ValueError("unsafe relay key file")
    with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                           getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)), "rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise ValueError("relay key file changed")
        code = f.read(65).decode("ascii").removesuffix("\n").removesuffix("\r")
    _decode(code)
    return code


def _context(key):
    if not getattr(ssl, "HAS_PSK", False) or not ssl.HAS_TLSv1_3:
        raise RuntimeError("TLS 1.3 PSK unavailable")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.num_tickets = 0
    ctx.set_psk_server_callback(lambda ident: key if ident == IDENTITY else b"")
    return ctx


class _Bucket:
    def __init__(self, rate, burst):
        self.rate = rate
        self.tokens = self.capacity = burst
        self.last = time.monotonic()

    def take(self):
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


@dataclass
class _Route:
    writer: asyncio.StreamWriter
    guest_ctx: ssl.SSLContext
    tasks: set = field(default_factory=set)
    guests: int = 0
    joins: _Bucket = field(default_factory=lambda: _Bucket(16, 50))


@dataclass
class _Ticket:
    route: _Route
    paired: asyncio.Future
    expires: float
    finished: asyncio.Event = field(default_factory=asyncio.Event)


async def _preamble(sock):
    # Never buffer a single byte of the subsequent ClientHello as plaintext.
    loop = asyncio.get_running_loop()
    data = bytearray()
    while len(data) < 20:
        part = await loop.sock_recv(sock, 20 - len(data))
        if not part:
            raise ConnectionError()
        data.extend(part)
    return bytes(data[:4]), bytes(data[4:])


async def _send(writer, data):
    writer.write(data)
    async with asyncio.timeout(WRITE_TIMEOUT):
        await writer.drain()


async def _copy(reader, writer):
    # Limit sustained traffic per direction. Bound both reads and write backlogs.
    due = 0
    while True:
        async with asyncio.timeout(IDLE_TIMEOUT):
            data = await reader.read(CHUNK)
        if not data:
            return
        now = time.monotonic()
        due = max(due, now - 1) + len(data) / BYTES_PER_SECOND
        if due > now:
            await asyncio.sleep(due - now)
        await _send(writer, data)


async def _pipe(guest, host):
    await _send(host[1], b"+")
    await _send(guest[1], b"+")
    pumps = [asyncio.create_task(_copy(guest[0], host[1])),
             asyncio.create_task(_copy(host[0], guest[1]))]
    try:
        await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for pump in pumps:
            pump.cancel()
        await asyncio.gather(*pumps, return_exceptions=True)


class RelayService:
    def __init__(self, code, max_rooms=32):
        if type(max_rooms) is not int or not 1 <= max_rooms <= 256:
            raise ValueError("invalid room limit")
        self._operator = _decode(code)
        self._tls = _context(self._operator)
        self.max_rooms = max_rooms
        self.port = None
        self._listener = self._acceptor = None
        self._routes = {}
        self._tickets = {}
        self._workers = set()
        self._pending = 0
        self._rate = _Bucket(128, 256)

    async def start(self, host, port):
        if self._listener is not None:
            raise RuntimeError("relay already running")
        # The operator chooses one concrete bind address. No DNS, discovery or outbound dial.
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        socket.inet_pton(family, host)
        listener = socket.socket(family, socket.SOCK_STREAM)
        try:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            listener.bind((host, port))
            listener.listen(128)
            listener.setblocking(False)
        except BaseException:
            listener.close()
            raise
        self.port = listener.getsockname()[1]
        self._listener = listener
        self._acceptor = asyncio.create_task(self._accept(listener))

    async def stop(self):
        if self._acceptor is None:
            return
        self._acceptor.cancel()
        await asyncio.gather(self._acceptor, return_exceptions=True)
        self._listener.close()
        self._acceptor = self._listener = None
        workers = tuple(self._workers)
        for task in workers:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

    async def _accept(self, listener):
        loop = asyncio.get_running_loop()
        while True:
            try:
                sock, _ = await loop.sock_accept(listener)
            except OSError:
                await asyncio.sleep(.1)
                continue
            if (not self._rate.take() or self._pending >= MAX_PENDING
                    or len(self._workers) >= MAX_CONNECTIONS):
                sock.close()
                await asyncio.sleep(.001)
                continue
            sock.setblocking(False)
            self._pending += 1
            task = asyncio.create_task(self._client(sock))
            self._workers.add(task)
            task.add_done_callback(self._workers.discard)

    async def _client(self, sock):
        task = asyncio.current_task()
        route = writer = None
        negotiating = True
        try:
            async with asyncio.timeout(HANDSHAKE_TIMEOUT):
                mode, key = await _preamble(sock)
                tls = self._tls
                if mode == b"YRG1":
                    route = self._routes.get(key)
                    if route is None:
                        return
                    tls = route.guest_ctx
                elif mode == b"YRD1":
                    ticket = self._tickets.get(key)
                    if ticket is None:
                        return
                    route = ticket.route
                elif mode != b"YRH1":
                    return
                if route is not None:
                    route.tasks.add(task)
                loop = asyncio.get_running_loop()
                reader = asyncio.StreamReader(limit=CHUNK)
                proto = asyncio.StreamReaderProtocol(reader)
                transport, _ = await loop.connect_accepted_socket(
                    lambda: proto, sock, ssl=tls, ssl_handshake_timeout=HANDSHAKE_TIMEOUT,
                    ssl_shutdown_timeout=1)
                writer = asyncio.StreamWriter(transport, proto, reader, loop)
                if mode == b"YRH1":
                    guest_key = await reader.readexactly(32)
            negotiating = False
            self._pending -= 1
            if mode == b"YRH1":
                await self._host(key, guest_key, reader, writer)
            elif mode == b"YRG1":
                if self._routes.get(key) is route:
                    await self._guest(route, reader, writer)
            elif (self._tickets.get(key) is ticket and not ticket.paired.done()
                  and loop.time() < ticket.expires):
                # Consume once, and only after operator authentication has succeeded.
                del self._tickets[key]
                ticket.paired.set_result((reader, writer))
                await ticket.finished.wait()
        except (OSError, EOFError, ValueError, RuntimeError):
            pass  # Never print input, endpoints, handshake details or bearer material.
        finally:
            if negotiating:
                self._pending -= 1
            if route is not None:
                route.tasks.discard(task)
            if writer is None:
                sock.close()
            elif task.cancelling():
                writer.transport.abort()
            else:
                # Flush already accepted frames. A peer that holds the TLS
                # shutdown open cannot keep a worker past the transport timer.
                writer.close()
                try:
                    await writer.wait_closed()
                except (OSError, RuntimeError):
                    writer.transport.abort()
                except asyncio.CancelledError:
                    writer.transport.abort()
                    raise

    async def _host(self, key, guest_key, reader, writer):
        if key in self._routes or len(self._routes) >= self.max_rooms or guest_key == self._operator:
            return
        route = self._routes[key] = _Route(writer, _context(guest_key))
        try:
            await _send(writer, b"+")
            heartbeats = _Bucket(1, 4)
            while True:
                async with asyncio.timeout(CONTROL_TIMEOUT):
                    beat = await reader.readexactly(1)
                if beat != b"P" or not heartbeats.take():
                    return
                await _send(writer, b"P")
        finally:
            del self._routes[key]
            for task in tuple(route.tasks):
                if not task.cancelling():
                    task.cancel()

    async def _guest(self, route, reader, writer):
        if route.guests >= MAX_GUESTS or not route.joins.take():
            return
        route.guests += 1
        key = secrets.token_bytes(16)
        while key in self._tickets:
            key = secrets.token_bytes(16)
        loop = asyncio.get_running_loop()
        ticket = self._tickets[key] = _Ticket(route, loop.create_future(), loop.time() + TICKET_TIMEOUT)
        try:
            async with asyncio.timeout_at(ticket.expires):
                await _send(route.writer, b"J" + key)
                while not ticket.paired.done():
                    if reader.at_eof() or reader.exception() or writer.is_closing():
                        return
                    await asyncio.wait((ticket.paired,), timeout=.25)
                host = ticket.paired.result()
            await _pipe((reader, writer), host)
        finally:
            route.guests -= 1
            if self._tickets.get(key) is ticket:
                del self._tickets[key]
            ticket.paired.cancel()
            ticket.finished.set()


async def _run(options):
    if not 1 <= options.port <= 65535 or not 1 <= options.max_rooms <= 256:
        raise ValueError()
    service = RelayService(load_code(options.key_file), options.max_rooms)
    await service.start(options.listen, options.port)
    print("Relay ready. Port %d, maximum rooms %d." % (service.port, service.max_rooms), flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await service.stop()


def main():
    parser = argparse.ArgumentParser(description="Yiqikan private room relay (Python 3.13+ TLS-PSK)")
    parser.add_argument("--listen", default="127.0.0.1", help="bind IP, default 127.0.0.1")
    parser.add_argument("--port", type=int, default=19090)
    parser.add_argument("--key-file", default="relay.key", help="private operator key, created if missing")
    parser.add_argument("--max-rooms", type=int, default=32, help="1-256, default 32")
    options = parser.parse_args()
    try:
        asyncio.run(_run(options))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError):
        print("Relay unavailable. Check Python TLS 1.3 PSK support, bind IP, limits and private key file.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
