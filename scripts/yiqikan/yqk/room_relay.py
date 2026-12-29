"""Outbound, session-only access to tools/room_relay.py. No virtual adapter or inbound proxy."""
from __future__ import annotations

import asyncio
import re
import secrets
import socket
import ssl

from . import room_transport as tr
from .common import BridgeError, MAX_LINE, MAX_ROOM, clean_text
from .config import parse_hostport

PREFIX = "YQK4-relay"
MAX_LINKS = 50


def _tls(key):
    ctx = tr._tls(False)
    ctx.set_psk_client_callback(lambda hint: ("yiqikan-relay-1", key))
    return ctx


def available():
    return bool(getattr(ssl, "HAS_PSK", False) and getattr(ssl, "HAS_TLSv1_3", False))


def _abort(writer):
    if writer is not None:
        writer.transport.abort()


async def _pipe(a, b):
    async def copy(src, dst):
        while chunk := await src.read(32768):
            dst.write(chunk)
            await asyncio.wait_for(dst.drain(), 12)

    pumps = [asyncio.create_task(copy(a[0], b[1])), asyncio.create_task(copy(b[0], a[1]))]
    try:
        await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in pumps:
            task.cancel()
        _abort(a[1])
        _abort(b[1])
        await asyncio.gather(*pumps, return_exceptions=True)


class Link:
    """Host control plane and opaque streaming pairs belong to one desktop session."""
    def __init__(self, address, route, guest_key, operator=None):
        self.address = tr.endpoint(address)
        self._dest = parse_hostport(self.address, None)
        self._route = route
        self._guest_key = guest_key
        self._outer = _tls(operator if operator else guest_key)
        self.host = operator is not None
        self._tasks = set()
        self._closed = False
        self.status = "connecting"

    @classmethod
    def create(cls, address, code):
        try:
            operator = tr.key_bytes(code)
        except BridgeError:
            raise BridgeError("BAD_KEY", "请填入中继节点的 43 位建房码") from None
        return cls(address, secrets.token_bytes(16), secrets.token_bytes(32), operator)

    def invitation(self, room_key, room):
        tr.key_bytes(room_key)
        return " ".join((PREFIX, self.address, self._route.hex(), tr._pack(self._guest_key),
                         room_key, tr._pack(room.encode("utf-8"))))

    @classmethod
    def read(cls, text):
        try:
            tag, address, route, guest, code, encoded = text.split()
            if (tag != PREFIX or not re.fullmatch("[0-9a-f]{32}", route) or guest == code
                    or len(encoded) > 344):
                raise ValueError
            room = tr._unpack(encoded).decode("utf-8")
            if not room or clean_text(room, MAX_ROOM) != room:
                raise ValueError
            tr.key_bytes(code)
            endpoint = tr.endpoint(address)
            key = tr.key_bytes(guest)
        except (AttributeError, ValueError, BridgeError):
            raise BridgeError("BAD_INVITATION", "请重新复制完整的中继邀请") from None
        return cls(endpoint, bytes.fromhex(route), key), code, room

    async def _open(self, prefix, ident):
        # Send exactly 20 routing bytes, then hand the untouched receiving side to TLS.
        # The room name, room PSK and messages never belong to this transport.
        host, port = self._dest
        loop = asyncio.get_running_loop()
        addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        for family, _, _, _, address in addresses[:8]:
            raw = socket.socket(family, socket.SOCK_STREAM)
            raw.setblocking(False)
            try:
                try:
                    await asyncio.wait_for(loop.sock_connect(raw, address), 3)
                except OSError:
                    continue
                await loop.sock_sendall(raw, prefix + ident)
                reader, writer = await asyncio.open_connection(
                    sock=raw, ssl=self._outer, server_hostname=host, ssl_handshake_timeout=5)
                raw = None
                channel = writer.get_extra_info("ssl_object")
                if not channel or not channel.session_reused:
                    _abort(writer)
                    raise ConnectionError("中继身份验证失败")
                return reader, writer
            finally:
                if raw is not None:
                    raw.close()
        raise ConnectionError("无法连接中继")

    def _track(self, coro):
        def done(task):
            self._tasks.discard(task)
            if not task.cancelled():
                task.exception()
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(done)
        return task

    async def _forward(self, ticket, local_port):
        remote = local = None
        try:
            async with asyncio.timeout(9):
                remote = await self._open(b"YRD1", ticket)
                if await remote[0].readexactly(1) != b"+":
                    return
                # The only possible destination is this session's embedded TLS server.
                local = await asyncio.open_connection("127.0.0.1", local_port)
            await _pipe(remote, local)
        finally:
            for side in (local, remote):
                if side:
                    _abort(side[1])

    def publish(self, port, notify):
        if not self.host or self._closed or self._tasks:
            raise RuntimeError("inactive host")
        self._track(self._register(port, notify))

    async def _register(self, port, notify):
        delay = 1
        while not self._closed:
            writer = None
            try:
                async with asyncio.timeout(9):
                    reader, writer = await self._open(b"YRH1", self._route)
                    writer.write(self._guest_key)
                    await writer.drain()
                    if await reader.readexactly(1) != b"+":
                        raise ConnectionError()
                notify("relayed")
                delay = 1
                deadline = asyncio.get_running_loop().time() + 10
                pending = False
                while not self._closed:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        if pending:
                            raise ConnectionError()
                        pending = True
                        writer.write(b"P")
                        await asyncio.wait_for(writer.drain(), 3)
                        deadline += 10
                        continue
                    try:
                        tag = await asyncio.wait_for(reader.readexactly(1), remaining)
                    except asyncio.TimeoutError:
                        continue
                    if tag == b"P":
                        pending = False
                    elif tag == b"J":
                        token = await asyncio.wait_for(reader.readexactly(16), 4)
                        if len(self._tasks) <= MAX_LINKS:
                            self._track(self._forward(token, port))
                    else:
                        raise ConnectionError()
            except (OSError, EOFError, TimeoutError, ValueError):
                if not self._closed:
                    notify("failed")
            finally:
                _abort(writer)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 15)
            if not self._closed:
                notify("connecting")

    async def connect(self, tls):
        """Guest side. Hand the existing NetClient a real, end-to-end TLS stream."""
        if self.host or self._closed or not tls or self._tasks:
            raise ConnectionError("中继会话不可用")
        # Reserve the link before the first await. close() must also interrupt a
        # guest waiting for a ticket, before its bidirectional pump even exists.
        dial = self._track(self._connect(tls))
        try:
            stream = await dial
        except asyncio.CancelledError:
            # Cancellation can race delivery of a just-completed handshake.
            if dial.done() and not dial.cancelled() and dial.exception() is None:
                _abort(dial.result()[1])
            raise
        if self._closed:
            _abort(stream[1])
            raise ConnectionError("中继会话已关闭")
        return stream

    async def _connect(self, tls):
        pair = inner = outer = local = pump = None
        try:
            outer = await self._open(b"YRG1", self._route)
            if await outer[0].readexactly(1) != b"+" or self._closed:
                raise ConnectionError()
            # No guest listening port. Bytes from the relay can only enter the inner
            # TLS handshake, never the plaintext room reader (including read-ahead).
            pair, inner = socket.socketpair()
            pair.setblocking(False)
            inner.setblocking(False)
            local = await asyncio.open_connection(sock=pair)
            pair = None
            if self._closed:
                raise ConnectionError()
            pump = self._track(_pipe(local, outer))
            result = await asyncio.open_connection(sock=inner, ssl=tls, server_hostname="localhost",
                                                   limit=MAX_LINE * 16, ssl_handshake_timeout=6)
            inner = outer = local = pump = None
            return result
        except (OSError, EOFError, ValueError):
            raise ConnectionError("中继不可用，请确认房主在线、邀请有效") from None
        finally:
            if pump:
                pump.cancel()
            for side in (outer, local):
                if side:
                    _abort(side[1])
            for raw in (pair, inner):
                if raw:
                    raw.close()
            if pump:
                await asyncio.gather(pump, return_exceptions=True)

    async def close(self):
        self._closed = True
        jobs = tuple(self._tasks)
        for task in jobs:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        self._tasks.clear()
