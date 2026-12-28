"""One native, in-memory WebDAV session per desktop bridge.

Only the signed-in machine reads its library. A room receives an opaque
missing-file marker; each friend explicitly pairs their own copy.
"""
import asyncio
import re
import secrets
import unicodedata

from .common import BridgeError, now

_RELAY = re.compile(r"http://127\.0\.0\.1:\d+/yqk-dav/")
_ID = re.compile("[0-9a-f]{32}")


def relay(url):
    return isinstance(url, str) and bool(_RELAY.match(url))


def options(bridge, url):
    if not relay(url):
        return []
    library = getattr(bridge, "_library", None)
    fmt = library.formats.get(url) if library else None
    if fmt not in ("matroska", "mov", "avi", "flv", "ogg", "mpeg", "mpegts", "asf", "rm"):
        raise BridgeError("DAV_CLOSED", "请重新从片库选择影片")
    return ["demuxer=lavf", "demuxer-lavf-format=" + fmt, "access-references=no",
            "autoload-files=no", "ytdl=no", "load-unsafe-playlists=no",
            "force-media-title=WebDAV", "demuxer-lavf-o=protocol_whitelist=pipe"]


def take_selection(sync, item):
    """Called only for a confirmed echo of our own room selection."""
    session = getattr(sync.bridge, "_library", None)
    if session is None or not session.offer or item.get("kind") != "file":
        return
    room, marker, url, expires = session.offer
    if room == sync._room_session and item.get("name") == marker and now() < expires:
        session.offer = None
        sync._substitute = sync._substitute_key(item), url
        sync._dav_origin = sync._substitute


def _connect(args):
    from .webdav import Library
    lib = Library(**args)
    try:
        return lib, lib.browse()
    except Exception:
        lib.close()
        raise


def _bad():
    raise BridgeError("BAD_REQUEST", "请选择片库中的有效条目")


def _page(data, offset):
    if type(offset) is not int or offset < 0 or offset > len(data["items"]):
        _bad()
    items = data["items"]
    return dict(data, offset=offset, items=items[offset:offset + 40], total=len(items))


def _fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _view(page, args):
    query, sort = args.get("query", ""), args.get("sort", "name")
    if (set(args) - {"snapshot", "query", "sort", "offset"}
            or not isinstance(query, str) or len(query) > 96
            or sort not in ("name", "reverse", "large", "small")):
        _bad()
    terms = _fold(query).split()
    # browse() has already established natural name order. Sorting is stable.
    rows = []
    for item in page["items"]:
        name = _fold(item["name"])
        if all(t in name for t in terms):
            rows.append(item)
    if sort == "reverse":
        rows.reverse()
    if sort in ("large", "small"):
        sign = -1 if sort == "large" else 1
        rows.sort(key=lambda x: (x["size"] is None, sign * (x["size"] or 0)))
    rows.sort(key=lambda x: not x["folder"])
    return _page(dict(page, items=rows), args.get("offset", 0))


class Session:
    def __init__(self, bridge):
        self.bridge = bridge
        self.library = self.offer = self.busy = self.page = None
        self.formats = {}
        self.streams = {}

    async def close(self):
        lib = self.library
        self.library = self.offer = self.page = None
        self.formats.clear()
        self.streams.clear()
        store = getattr(self.bridge, "store", None)
        if store and store.forget_private():
            if self.bridge.item_id and not store.get(self.bridge.item_id):
                self.bridge.item_id = self.bridge.item_index = None
            self.bridge._queue_changed()
            self.bridge._emit_view("trash.updated",
                                   lambda local_names: store.page(trash=True, local_names=local_names))
        # A lookup finishing after close cannot publish a stale load.
        if self.busy:
            self.busy["closed"] = True
            lib = self.busy.pop("new", lib)
        if lib:
            await asyncio.to_thread(lib.close)

    async def _disconnect(self):
        b = self.bridge
        sync = b.plugins.get("sync")
        target = (b.loading or {}).get("target")
        incoming = (getattr(sync, "loading", None) or {}).get("target")
        active = relay(target or incoming or b.m.get("path"))
        await self.close()
        if getattr(b, "control", None):
            b.emit_entry("library.disconnected", {})
        if sync and sync._substitute and relay(sync._substitute[1]):
            sync._clear_substitute()
            if relay(incoming):
                sync.loading = None
            if active:
                sync.loaded_item, sync.missing = None, sync.current
                sync._changed()
        if active:
            ld = b.loading
            if ld:
                b.cancel_open("片库已断开")
            await b.stop_removed(ld)
        return {"connected": False}

    async def play_queued(self, row):
        return await self.command("library.play", {"id": row["_dav_key"]}, queued=row)

    async def command(self, kind, args, *, queued=None):
        op = kind.removeprefix("library.")
        b = self.bridge
        if op == "status" and not args:
            return {"connected": self.library is not None, "busy": bool(self.busy)}
        if op == "disconnect" and not args:
            return await self._disconnect()
        if self.busy:
            raise BridgeError("BUSY", "正在读取片库，请稍候")
        sync = b.plugins.get("sync")
        key = args.get("id")
        guard = None
        if op == "connect":
            if self.library:
                raise BridgeError("BUSY", "请先断开当前片库")
            if (set(args) != {"url", "username", "password", "allow_http", "allow_private"}
                    or any(type(args[a]) is not bool for a in ("allow_http", "allow_private"))
                    or any(not isinstance(args[a], str) or len(args[a]) > 2048
                           for a in ("url", "username", "password"))):
                _bad()
            call, param = _connect, args
        elif not self.library:
            raise BridgeError("DAV_CLOSED", "请先连接私有片库")
        elif op in ("view", "add"):
            if not self.page or args.get("snapshot") != self.page["snapshot"]:
                raise BridgeError("DAV_MISSING", "目录已变化，请刷新后重新选择")
            if op == "view":
                return _view(self.page, args)
            from .queue_store import checked_ids
            if set(args) != {"snapshot", "ids"}:
                _bad()
            keys = checked_ids(args["ids"], 200)
            videos = {x["id"]: x for x in self.page["items"] if not x["folder"]}
            if any(k not in videos for k in keys):
                _bad()
            result = b.store.add_private([videos[k] for k in keys])
            if result["added"]:
                b._queue_changed()
            return result
        elif op == "browse":
            if (set(args) - {"folder", "offset"} or not isinstance(args.get("folder", ""), str)
                    or args.get("folder") and not _ID.fullmatch(args["folder"])):
                _bad()
            call, param = self.library.browse, args.get("folder", "")
            if args.get("offset", 0) != 0:
                if not self.page or self.page["folder"] != param:
                    raise BridgeError("DAV_MISSING", "请重新打开目录")
                return _page(self.page, args["offset"])
            if type(args.get("offset", 0)) is not int:
                _bad()
        elif op in ("play", "share", "match"):
            fields = {"play": {"id"}, "share": {"id", "room_session"},
                      "match": {"id", "room_session", "room_item_id"}}[op]
            if set(args) != fields or not isinstance(key, str) or not _ID.fullmatch(key):
                _bad()
            if op != "play":
                if not sync:
                    raise BridgeError("STALE_ROOM", "请先加入房间")
                sync._check_session(args)
                if op == "match":
                    guard = sync._missing_key(args)
                else:
                    sync._require_control()
                    guard = sync.current
            call, param = self.library.stream, key
        else:
            _bad()
        loop = asyncio.get_running_loop()
        reply = loop.create_future()
        job = self.busy = {"closed": False}

        def selection():
            return b.entry, b.loading, getattr(sync, "loading", None), getattr(sync, "_source_epoch", None)

        before = selection()

        async def finish(task):
            self.busy = None
            try:
                data = task.result()
                if job["closed"]:
                    raise BridgeError("DAV_CLOSED", "已取消读取片库")
                if op in ("connect", "browse"):
                    if op == "connect":
                        self.library, data = data
                    self.page = data = dict(data, snapshot=secrets.token_hex(16))
                    return reply.set_result(_page(data, 0))
                url = data["url"]
                self.formats[url] = data["format"]
                self.streams[key] = url
                if before != selection() or b.plugins.get("sync") is not sync:
                    raise BridgeError("STALE_MEDIA", "影片已经更换，请重新选择")
                if op != "play":
                    sync._check_session(args)
                    if guard != (sync._missing_key(args) if op == "match" else sync.current):
                        raise BridgeError("STALE_MEDIA", "房间影片已经更换")
                if op == "play":
                    source = {"kind": "url", "uri": url, "title": "私有片库"}
                    if queued is not None:
                        current = b.store.get(queued["id"])
                        if not current or current.get("_dav_key") != key:
                            raise BridgeError("STALE_MEDIA", "已移出个人片单")
                        source["id"] = queued["id"]
                    pending = await b.play(source, "entry:desktop", confirmed="127.0.0.1",
                                           keep=False, selected=queued["local_path"] if queued else None)
                    pending.add_done_callback(lambda done: not reply.done() and reply.set_result(done.result()))
                elif op == "share":
                    marker = "WebDAV-" + secrets.token_hex(10) + ".mkv"
                    sync._publish_item({"kind": "file", "name": marker,
                                        "title": "私有片库影片 · " + marker[7:11]}, True)
                    self.offer = sync._room_session, marker, url, now() + 30
                    reply.set_result({"submitted": True})
                else:
                    sync._clear_substitute()
                    binding = sync._substitute = guard, url
                    sync._failed = None
                    try:
                        await sync._load_room_target(sync._current_item(), url)
                    except Exception:
                        if sync._substitute is binding:
                            sync._clear_substitute()
                            sync.missing, sync.loading = sync.current, None
                            sync._changed()
                        raise
                    if sync._substitute is not binding:
                        raise BridgeError("LOAD_FAILED", "无法从片库播放该影片")
                    sync._changed()
                    reply.set_result({"submitted": True})
            except BridgeError as exc:
                reply.set_result(exc)
            except Exception:
                reply.set_result(BridgeError("DAV_RESPONSE", "片库暂时不可用，请检查连接和媒体格式"))
            finally:
                self.trim()

        def ready(task):
            if op == "connect" and not task.cancelled() and task.exception() is None:
                if job["closed"]:
                    loop.run_in_executor(None, task.result()[0].close)
                else:
                    job["new"] = task.result()[0]
            b.post(finish, task)

        loop.run_in_executor(None, call, param).add_done_callback(ready)
        return reply

    def trim(self):
        b = self.bridge
        sync = b.plugins.get("sync")
        keep = {b.m.get("path"), (b.loading or {}).get("target"),
                (getattr(sync, "loading", None) or {}).get("target")}
        if self.offer:
            if now() < self.offer[3] and self.offer[0] == getattr(sync, "_room_session", None):
                keep.add(self.offer[2])
            else:
                self.offer = None
        if getattr(sync, "_substitute", None):
            keep.add(sync._substitute[1])
        for k, url in list(self.streams.items()):
            if url not in keep:
                self.library.discard(k)
                self.streams.pop(k)
                self.formats.pop(url, None)
