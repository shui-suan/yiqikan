"""Bounded local file discovery for a room. Only the bridge queue commits results."""
import asyncio
import logging
from dataclasses import dataclass

from ..common import BridgeError
from ..queue_store import make_item

log = logging.getLogger(__name__)
TIMEOUT = 12.0
MAX_COLLECT = 4


@dataclass
class _Request:
    session: str
    item: dict
    use: object
    playback: bool
    timer: object


class RoomLookup:
    """One worker per finder, even when a device outlives the request deadline.

    A new selection can replace the pending play without queuing more walks.
    Collect is independent of selection but must still refer to the same file
    in the same room when the result comes back.
    """

    def __init__(self, sync):
        self.sync = sync
        self.play = None
        self._pending = {}
        self._busy = False

    def cancel_play(self):
        if self.play is not None:
            self._remove(self.play).set_result(BridgeError("STALE_MEDIA", "播放内容已改变"))

    def disconnect(self):
        for reply in list(self._pending):
            self._remove(reply).set_result(BridgeError("STALE_ROOM", "房间连接已改变"))

    def _remove(self, reply):
        self._pending.pop(reply).timer.cancel()
        if reply is self.play:
            self.play = None
        return reply

    def start(self, item, use, *, playback=False):
        if playback:
            self.cancel_play()
        elif len(self._pending) - int(self.play is not None) >= MAX_COLLECT:
            raise BridgeError("BUSY", "正在查找多个本地文件，请稍后再试")
        loop = asyncio.get_running_loop()
        reply = loop.create_future()
        timer = loop.call_later(TIMEOUT, self.sync.bridge.post, self._finish, reply, None, True)
        self._pending[reply] = _Request(self.sync._room_session, dict(item), use, playback, timer)
        if playback:
            self.play = reply
        self._pump()
        return reply

    @staticmethod
    def _read(finder, request):
        item = request.item
        path = finder.find(item["name"], item.get("size"))
        if request.playback or not path:
            return path
        # Collect also needs stat() for the queue entry. Keep that off the
        # command queue as well, particularly for removable/network drives.
        local = make_item({"input": path})
        if item.get("size") is not None and local.get("size") != item["size"]:
            return None
        return local

    def _pump(self):
        if self._busy or not self._pending:
            return
        reply = self.play or next(iter(self._pending))
        self._busy = True
        job = asyncio.get_running_loop().run_in_executor(
            None, self._read, self.sync.finder, self._pending[reply])

        def ready(done):
            error = None if done.cancelled() else done.exception()
            if error:
                log.warning("room file lookup: %s", type(error).__name__)
            self.sync.bridge.post(self._finish, reply, None if error or done.cancelled() else done.result())

        job.add_done_callback(ready)

    async def _finish(self, reply, result, expired=False):
        if not expired:
            self._busy = False
        if reply not in self._pending:
            self._pump()
            return
        request = self._pending[reply]
        self._remove(reply)
        self._pump()
        s = self.sync
        try:
            if (s.bridge.plugins.get("sync") is not s or not s._in_room()
                    or request.session != s._room_session):
                raise BridgeError("STALE_ROOM", "房间连接已改变")
            item = request.item
            actual = next((it for it in s.items if it.get("id") == item["id"]), None)
            if (not actual or any(actual.get(k) != item.get(k) for k in ("kind", "name", "size"))
                    or request.playback and (s.current != item["id"] or s.private or s.waiting)):
                raise BridgeError("STALE_MEDIA", "房间片单已改变，请重新选择")
            if expired and not request.playback:
                raise BridgeError("LOAD_TIMEOUT", "查找文件超时，请检查媒体文件夹后重试")
            answer = await request.use(actual, result, expired)
        except BridgeError as exc:
            answer = exc
        except Exception as exc:
            log.warning("could not use room file: %s", type(exc).__name__)
            answer = BridgeError("LOAD_FAILED", "无法使用本地文件，请重试")
        reply.set_result(answer)
        if request.playback:
            s._changed()
