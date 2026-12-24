# -*- coding: utf-8 -*-
"""Minimal asyncio client for mpv's JSON IPC.

Windows: named pipe (\\\\.\\pipe\\name) through the Proactor event loop.
Other systems: Unix domain socket (used by the tests).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

log = logging.getLogger("yiqikan.mpv")

READ_LIMIT = 16 * 1024 * 1024


class MpvError(Exception):
    """`reason` can be shown to the user. The full text has the arguments as
    well (paths, for example) and belongs into the log."""

    def __init__(self, reason, *args):
        super().__init__("%s: %r" % (reason, args) if args else reason)
        self.reason = reason


async def open_pipe(path, limit):
    """Connect to a Windows named pipe."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=limit)
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await loop.create_pipe_connection(lambda: protocol, path)
    return reader, asyncio.StreamWriter(transport, protocol, reader, loop)


async def sample_position(mpv):
    """Best-effort sample, never tie the serial event queue to a 10s IPC timeout."""
    try:
        return await asyncio.wait_for(mpv.get("time-pos"), .25)
    except asyncio.TimeoutError:
        return None


class MpvIpc:
    def __init__(self, path):
        self.path = path
        self.reader = None
        self.writer = None
        self.on_event = None          # callback(dict)
        self.closed = None            # asyncio.Event, created inside the running loop
        self._rid = 0
        self._obs = 0
        self._pending = {}
        self._task = None

    async def connect(self, timeout=20.0):
        loop = asyncio.get_running_loop()
        self.closed = asyncio.Event()
        deadline = loop.time() + timeout
        last = None
        while True:
            try:
                if os.name == "nt":
                    self.reader, self.writer = await open_pipe(self.path, READ_LIMIT)
                else:
                    self.reader, self.writer = await asyncio.open_unix_connection(self.path, limit=READ_LIMIT)
                break
            except (OSError, ConnectionError) as e:
                last = e
                if loop.time() > deadline:
                    raise ConnectionError("无法连接 mpv IPC %s：%s" % (self.path, last))
                await asyncio.sleep(0.2)
        self._task = asyncio.ensure_future(self._read_loop())
        log.info("connected to mpv at %s", self.path)

    async def _read_loop(self):
        try:
            while True:
                line = await self.reader.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if "event" in obj:
                    if self.on_event:
                        try:
                            self.on_event(obj)
                        except Exception:
                            log.exception("event callback failed")
                elif "request_id" in obj:
                    fut = self._pending.pop(obj.get("request_id"), None)
                    if fut is not None and not fut.done():
                        fut.set_result(obj)
        except (ConnectionError, OSError, asyncio.IncompleteReadError, ValueError) as e:
            log.info("mpv IPC read ended: %s", e)
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(MpvError("mpv closed"))
            self._pending.clear()
            self.closed.set()

    def _write(self, obj):
        if self.writer is None or self.closed is None or self.closed.is_set():
            raise MpvError("mpv not connected")
        self.writer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))

    async def command(self, *args, timeout=10.0):
        self._rid += 1
        rid = self._rid
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            self._write({"command": list(args), "request_id": rid})
            res = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise MpvError("timeout", *args)
        finally:
            # Also release cancelled and failed writes, not just normal replies.
            self._pending.pop(rid, None)
        if res.get("error") != "success":
            raise MpvError(str(res.get("error")), *args)
        return res.get("data")

    def send_nowait(self, *args):
        """Fire and forget (the reply is ignored)."""
        self._rid += 1
        try:
            self._write({"command": list(args), "request_id": self._rid})
        except MpvError:
            pass

    async def get(self, name, default=None):
        try:
            return await self.command("get_property", name)
        except MpvError:
            return default

    async def set(self, name, value):
        try:
            await self.command("set_property", name, value)
            return True
        except MpvError as e:
            log.info("set %s=%r failed: %s", name, value, e)
            return False

    async def observe(self, name):
        self._obs += 1
        await self.command("observe_property", self._obs, name)

    def close(self):
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
