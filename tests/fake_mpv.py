# -*- coding: utf-8 -*-
"""A small fake of mpv's JSON IPC for integration tests.

Windows: a named pipe, like the real mpv. Other systems: a Unix socket.

Simulates a playback clock (pause, speed, seeks, loading delay, end of file
with keep-open) and the events the companion relies on.
"""
import asyncio
import json
import os
import secrets
import time


def ipc_address(sock_path):
    """Windows has no Unix sockets in asyncio: turn the path into a pipe name.
    The random part keeps parallel test runs apart."""
    if os.name != "nt" or sock_path.startswith("\\\\.\\pipe\\"):
        return sock_path
    name = os.path.splitext(os.path.basename(sock_path))[0]
    return "\\\\.\\pipe\\yqk-test-%s-%s" % (name, secrets.token_hex(6))


class FakeMpv:
    def __init__(self, sock_path, files=None, load_delay=0.15, url_duration=600.0):
        self.sock_path = ipc_address(sock_path)
        self.files = dict(files or {})          # local path -> duration
        self.load_delay = load_delay
        self.url_duration = url_duration
        self.props = {
            "pause": False, "path": None, "duration": None, "file-size": None,
            "eof-reached": False, "paused-for-cache": False, "speed": 1.0,
            "media-title": None, "idle": "yes", "keep-open": "no", "start": "none",
            "playlist": [], "track-list": [], "pid": 4242, "sub-visibility": True, "sub-delay": 0.0,
        }
        self.waiting = []               # rest of mpv's own playlist
        self.broken = set()             # addresses that fail to load
        self.refused = set()            # ... that loadfile does not even accept
        self.number = 0                 # playlist_entry_id
        self.active = False             # loading or playing
        self._pos = 0.0
        self._pos_t = time.monotonic()
        self.loaded = False
        self.writers = []
        self.observers = []
        self.lua_msgs = []
        self.loads = []
        self.server = None
        self._tasks = []

    # --------------------------------------------------------------- server
    async def start(self):
        if os.name == "nt":
            self.server = await self._serve_pipe()
        else:
            self.server = await asyncio.start_unix_server(self._client, path=self.sock_path)
        self._tasks.append(asyncio.ensure_future(self._eof_loop()))

    async def _serve_pipe(self):
        def factory():
            return asyncio.StreamReaderProtocol(asyncio.StreamReader(), self._client)
        servers = await asyncio.get_running_loop().start_serving_pipe(factory, self.sock_path)
        return servers[0]

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        for w in list(self.writers):
            w.close()
        self.server.close()

    def _write(self, w, obj):
        try:
            w.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception:
            pass

    def _emit(self, obj):
        for w in list(self.writers):
            self._write(w, obj)

    async def _client(self, reader, writer):
        self.writers.append(writer)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                req = json.loads(line)
                rid = req.get("request_id", 0)
                try:
                    data = self._handle(writer, req["command"])
                    resp = {"error": "success", "data": data, "request_id": rid}
                except KeyError:
                    resp = {"error": "property unavailable", "request_id": rid}
                except ValueError as e:
                    resp = {"error": str(e), "request_id": rid}
                self._write(writer, resp)
        finally:
            if writer in self.writers:
                self.writers.remove(writer)
            self.observers = [o for o in self.observers if o[0] is not writer]

    # -------------------------------------------------------------- playback
    def time_pos(self):
        if not self.loaded:
            return None
        p = self._pos
        if not (self.props["pause"] or self.props["paused-for-cache"] or self.props["eof-reached"]):
            p += (time.monotonic() - self._pos_t) * self.props["speed"]
        dur = self.props["duration"]
        return min(p, dur) if dur else p

    def _rebase(self):
        p = self.time_pos()
        if p is not None:
            self._pos = p
        self._pos_t = time.monotonic()

    def _prop_event(self, w, oid, name):
        ev = {"event": "property-change", "id": oid, "name": name}
        if self.props.get(name) is not None:
            ev["data"] = self.props[name]
        self._write(w, ev)

    def _set(self, name, value):
        if name in ("pause", "speed", "paused-for-cache"):
            self._rebase()
        old = self.props.get(name)
        self.props[name] = value
        if old != value:
            for w, oid, n in self.observers:
                if n == name:
                    self._prop_event(w, oid, name)

    def _handle(self, writer, cmd):
        name = cmd[0]
        if name == "get_property":
            p = cmd[1]
            # The active item has the same identity that loadfile and
            # start-file reported, even when replacing a URL with itself.
            if p == "playlist-pos":
                return 0 if self.active else -1
            if p == "playlist/0/id" and self.active:
                return self.number
            if p == "time-pos":
                v = self.time_pos()
                if v is None:
                    raise KeyError(p)
                return v
            if p not in self.props or self.props[p] is None:
                raise KeyError(p)
            return self.props[p]
        if name == "set_property":
            self._set(cmd[1], cmd[2])
            return None
        if name == "observe_property":
            self.observers.append((writer, cmd[1], cmd[2]))
            asyncio.get_event_loop().call_soon(self._prop_event, writer, cmd[1], cmd[2])
            return None
        if name == "loadfile":
            if cmd[1] in self.refused:
                raise ValueError("error loading file")
            opts = dict(o.split("=", 1) for o in cmd[4].split(",")) if len(cmd) > 4 else {}
            return {"playlist_entry_id": self._loadfile(cmd[1], start=opts.get("start"))}
        if name == "seek":
            self._seek(float(cmd[1]))
            return None
        if name == "cycle":
            self._set(cmd[1], not self.props[cmd[1]])
            return None
        if name == "stop":
            self._unload("stop")
            return None
        if name == "change-list":
            return None
        if name == "sub-add":
            tracks = list(self.props["track-list"])
            tracks.append({"id": len(tracks) + 1, "type": "sub", "external-filename": cmd[1], "title": cmd[3]})
            self.props["track-list"] = tracks
            return None
        if name == "sub-remove":
            self.props["track-list"] = [t for t in self.props["track-list"] if t["id"] != cmd[1]]
            return None
        if name == "script-message-to":
            self.lua_msgs.append((cmd[2], json.loads(cmd[3])))
            return None
        raise ValueError("unknown command %s" % name)

    def _unload(self, reason):
        if self.active:
            self._emit({"event": "end-file", "reason": reason, "playlist_entry_id": self.number})
        self.loaded = self.active = False
        self._set("path", None)

    def _loadfile(self, target, own=True, start=None):
        self.loads.append(target)
        if own:
            self.waiting = []
        if self.active:
            self._emit({"event": "end-file", "reason": "stop", "playlist_entry_id": self.number})
        self.loaded = False
        self.active = True
        self.number = number = self.number + 1
        self._emit({"event": "start-file", "playlist_entry_id": number})

        async def finish():
            await asyncio.sleep(self.load_delay)
            if number != self.number or not self.active:
                return                      # replaced by a newer loadfile
            if target in self.broken:
                self.active = False
                self._set("path", None)
                self._emit({"event": "end-file", "reason": "error", "playlist_entry_id": number,
                            "file_error": "loading failed"})
                return
            self.props["track-list"] = []
            if target in self.files:
                dur = self.files[target]
            elif target.startswith("http"):
                dur = self.url_duration
            else:
                self.active = False
                self._emit({"event": "end-file", "reason": "error", "playlist_entry_id": number,
                            "file_error": "loading failed"})
                return
            at = start or self.props["start"]
            self._pos = float(at) if at not in (None, "none") else 0.0
            self._pos_t = time.monotonic()
            self.loaded = True
            self._set("eof-reached", False)
            self._set("path", target)
            self._set("duration", dur)
            self._set("file-size", os.path.getsize(target) if target in self.files and os.path.isfile(target) else 1000)
            if target.startswith("http"):
                self._set("media-title", "Title of " + target.rsplit("/", 2)[-2])
            else:
                self._set("media-title", os.path.basename(target))
            if not self.waiting:
                self.props["playlist"] = [{"id": number, "filename": target, "current": True, "playing": True}]
            self._emit({"event": "file-loaded"})
            await asyncio.sleep(0.02)
            self._emit({"event": "playback-restart"})

        self._tasks.append(asyncio.ensure_future(finish()))
        return number

    def _seek(self, target):
        self._rebase()
        dur = self.props["duration"] or 1e9
        self._pos = min(max(0.0, target), dur)
        self._pos_t = time.monotonic()
        if self.props["eof-reached"]:
            self._set("eof-reached", False)
        self._emit({"event": "seek"})

        async def restart():
            await asyncio.sleep(0.03)
            self._emit({"event": "playback-restart"})

        self._tasks.append(asyncio.ensure_future(restart()))

    async def _eof_loop(self):
        while True:
            await asyncio.sleep(0.05)
            dur = self.props["duration"]
            if (self.loaded and dur and not self.props["eof-reached"] and not self.props["pause"]
                    and self.time_pos() >= dur):
                if self.waiting and self.props["keep-open"] != "always":
                    self._loadfile(self.waiting.pop(0), own=False)
                    continue
                self._rebase()
                self._set("eof-reached", True)
                self._set("pause", True)       # keep-open=yes pauses at the end

    # ---------------------------------------------------------- user actions
    def user_pause(self, value):
        self._set("pause", value)

    def user_seek(self, target):
        self._seek(target)

    def user_load(self, path, *more):
        """Open a file; more = the rest of a selection dropped onto mpv."""
        self._loadfile(path)
        self.waiting = list(more)
        self.props["playlist"] = [{"filename": p, "current": p == path} for p in (path,) + more]

    def drift(self, delta):
        """Shift the clock without any event (simulates desync)."""
        self._rebase()
        self._pos += delta

    def lua_texts(self, kind=None):
        return [p.get("text", "") for n, p in self.lua_msgs
                if n == "chat" and (kind is None or p.get("kind") == kind)]

    def lua_message(self, payload):
        """Simulate main.lua sending something to the companion."""
        self._emit({"event": "client-message", "args": ["yiqikan-in", json.dumps(payload, ensure_ascii=False)]})
