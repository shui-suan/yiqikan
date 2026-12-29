"""Explicit desktop previews. Never interpret a submitted row as a URL.

Only the service which minted a preview knows its full set of rows. A public
list is local-only; a network series can also go to the original room.
"""
import asyncio
import secrets

from . import public_list
from .common import BridgeError, encode, now
from .queue_store import PAGE_BYTES, PAGE_ITEMS

TTL = 600
MAX_PREVIEWS = 8


def require(ok):
    if not ok:
        raise BridgeError("BAD_REQUEST", "请检查片单操作和所选分集")


class Collections:
    def __init__(self, bridge):
        self.b = bridge
        self.resolver = None
        self._pending = set()
        self._previews = {}

    def expire(self):
        t = now()
        for token, preview in list(self._previews.items()):
            if preview["expires"] <= t:
                del self._previews[token]

    def close(self):
        if self.resolver:
            self.resolver.close()
        for task in self._pending:
            task.cancel()
        self._previews.clear()

    def _remember(self, source, rows, session=None):
        if not 1 <= len(rows) <= public_list.MAX_ITEMS:
            raise BridgeError("INVALID_LIST", "片单数量超限或为空")
        self.expire()
        if len(self._previews) >= MAX_PREVIEWS:
            del self._previews[next(iter(self._previews))]
        token = secrets.token_hex(16)
        self._previews[token] = dict(source=source, rows=rows, session=session, expires=now() + TTL)
        return token

    def _preview(self, token, source):
        self.expire()
        preview = self._previews.get(token) if type(token) is str else None
        if not preview or preview["source"] != source:
            raise BridgeError("STALE_LIST", "片单预览已失效，请重新打开")
        return preview

    def _page(self, token, offset):
        preview = self._preview(token, "series")
        rows = preview["rows"]
        require(type(offset) is int and 0 <= offset <= len(rows))
        items, size = [], 0
        for i, row in enumerate(rows[offset:offset + PAGE_ITEMS], offset + 1):
            view = dict(row, index=i)
            size += len(encode(view))
            if size > PAGE_BYTES:
                break
            items.append(view)
        return dict(token=token, count=len(rows), items=items, offset=offset,
                    has_more=offset + len(items) < len(rows), room_session=preview["session"])

    async def _resolve(self, url, session):
        rows = await self.resolver.resolve(url)
        # Do not forward any other upstream fields (e.g. cookies, headers,
        # redirects, token-bearing video streams) even to the local UI.
        clean = []
        for i, row in enumerate(rows, 1):
            link = public_list.public_url(row.get("url"))
            if not link:
                raise BridgeError("INVALID_LIST", "分集列表中有不支持的网址")
            duration = row.get("duration")
            if type(duration) not in (int, float) or not 0 < duration <= 604800:
                duration = None
            clean.append(dict(url=link, title=public_list.safe_title(row.get("title"), "第 %d 集" % i),
                              duration=duration))
        return self._page(self._remember("series", clean, session), 0)

    def _background(self, fn, *args):
        if len(self._pending) >= 4:
            raise BridgeError("BUSY", "请等上一批片单请求完成")

        async def run():
            try:
                return await fn(*args)
            except BridgeError as err:
                return err
            except asyncio.CancelledError:
                return BridgeError("CANCELLED", "已取消读取片单")
            except Exception:
                return BridgeError("INTERNAL_ERROR", "读取片单失败，请稍后再试")

        task = asyncio.create_task(run())
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return task

    def _selected(self, args, source):
        preview = self._preview(args.get("token"), source)
        indices, rows = args.get("indices"), preview["rows"]
        require(type(indices) is list and 1 <= len(indices) <= len(rows)
                and all(type(i) is int and 1 <= i <= len(rows) for i in indices)
                and len(set(indices)) == len(indices))
        return preview["session"], [rows[i - 1] for i in sorted(indices)]

    def command(self, kind, args):
        b = self.b
        if kind == "link.extract":
            from .share_text import extract
            require(args.keys() == {"text"})
            return extract(args["text"])
        if kind in ("link.preview", "link.add") and not b.capabilities["share_text"]:
            raise BridgeError("PLAYER_UNSUPPORTED", "请切换到 mpv 后添加在线链接")
        if kind == "link.preview":
            from .share_text import extract_batch
            require(args.keys() == {"text"})
            rows, duplicates, skipped = extract_batch(args["text"])
            room = b.plugins.get("sync")
            session = room._room_session if room and room._in_room() else None
            items = [dict(row, index=i, trusted=b.trusted(row["url"])) for i, row in enumerate(rows, 1)]
            require(len(encode(items)) <= PAGE_BYTES)
            return dict(token=self._remember("links", rows, session), items=items, count=len(items),
                        duplicates=duplicates, skipped=skipped, room_session=session,
                        can_share=bool(session and room._can_control()))
        if kind in ("queue.import_folder", "queue.import_playlist"):
            from .local_inputs import scan_playlist
            from .local_video import scan_folder
            require(args.keys() == {"path"} and type(args["path"]) is str)
            scan = scan_playlist if kind == "queue.import_playlist" else scan_folder

            async def ingest():
                loop = asyncio.get_running_loop()
                try:
                    rows = await asyncio.wait_for(loop.run_in_executor(None, scan, args["path"]), 12)
                except asyncio.TimeoutError:
                    raise BridgeError("TIMEOUT", "读取超时，请尝试较小的文件夹或片单") from None
                # A timed out worker only scans. Commit only while this request still owns the result.
                result = b.store.add_folder(rows)
                if result["added"]:
                    b._queue_changed()
                return result

            return self._background(ingest)
        if kind == "queue.labels":
            result = b.store.labels(args)
            if "group" in args or "tags" in args:
                b._queue_changed()
            return result
        if kind == "queue.public.import":
            require(args.keys() == {"text"})
            rows = public_list.loads(args["text"])
            return dict(token=self._remember("file", rows), count=len(rows),
                        items=[dict(row, index=i) for i, row in enumerate(rows, 1)])
        if kind == "queue.public.export":
            require(not args or args.keys() == {"ids"} and type(args["ids"]) is list)
            async def export():
                return await asyncio.get_running_loop().run_in_executor(
                    None, public_list.export_list, b.store, args.get("ids"))
            return self._background(export)
        if kind.startswith("series.") and not b.capabilities["series"]:
            raise BridgeError("PLAYER_UNSUPPORTED", "请切换到 mpv 后使用在线分集")
        if kind == "series.resolve":
            require(args.keys() == {"url"} and type(args["url"]) is str)
            if self.resolver is None:
                from .series import SeriesResolver
                self.resolver = SeriesResolver(b)
            room = b.plugins.get("sync")
            session = room._room_session if room and room._in_room() else None
            return self._background(self._resolve, args["url"], session)
        if kind == "series.page":
            require(args.keys() == {"token", "offset"})
            return self._page(args["token"], args["offset"])
        if kind in ("series.add", "queue.public.add", "link.add"):
            source = {"series.add": "series", "link.add": "links", "queue.public.add": "file"}[kind]
            fields = {"token", "indices"}
            if source != "file":
                fields.add("target")
                if args.get("target") == "room":
                    require(args.keys() == fields | {"room_session"})
                    session, rows = self._selected(args, source)
                    room = b.plugins.get("sync")
                    if not room or not session or session != args["room_session"]:
                        raise BridgeError("STALE_ROOM", "请在当前房间重新预览片单")
                    if source == "links":
                        room._check_session(args)
                        room._require_control()
                    result = room.publish_series(session, rows)
                    if getattr(b, "_titles", None):
                        for row in rows:
                            if not row.get("title"):
                                b._titles.submitted(room, row["url"])
                    return result
                require(args.get("target") == "personal")
            require(not args.keys() - fields - {"group", "tags"})
            _, rows = self._selected(args, source)
            result = b.store.add_batch(rows, group=args.get("group", ""), tags=args.get("tags", []),
                                       shared_links=source == "links")
            if result["added"]:
                b._queue_changed()
                if getattr(b, "_titles", None):
                    b._titles.personal(result["ids"], rows)
            return result
        raise BridgeError("BAD_REQUEST", "不支持此片单操作")
