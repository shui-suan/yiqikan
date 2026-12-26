"""Optional desktop cinema and transient, room-scoped costume exchange."""
from __future__ import annotations

import asyncio

from .. import avatar
from ..common import BridgeError
from ..plugin import BridgePlugin


def stale():
    return BridgeError("STALE_ROOM", "放映厅或房间已变化，请重新选择形象")


async def inspect_image(png, **kw):
    # The bridge queue must not wait for the decompressor, image validation
    # or a remote peer. Its asynchronous replies carry errors as values.
    try:
        return await asyncio.get_running_loop().run_in_executor(None, lambda: avatar.inspect(png, **kw))
    except BridgeError as exc:
        return exc
    except (asyncio.CancelledError, Exception):
        return BridgeError("INVALID_AVATAR", "形象图暂时无法读取")


class HallPlugin(BridgePlugin):
    plugin_id = "hall"
    name = "放映厅"

    async def on_enable(self, ctx):
        self.ctx = ctx
        self.jobs = 0
        self.enabled = True
        sync = ctx.bridge.plugins.get("sync")
        if sync:
            sync.hall_changed(True)

    async def on_disable(self):
        self.enabled = False
        sync = self.ctx.bridge.plugins.get("sync")
        if sync:
            sync.hall_changed(False)

    async def on_call(self, action, args):
        if action != "import":
            raise BridgeError("BAD_REQUEST", "不支持的放映厅操作")
        if self.jobs >= 3:
            raise BridgeError("BUSY", "正在处理形象，请稍后再试")
        self.jobs += 1

        async def process():
            try:
                result = await inspect_image(args.get("png"), importing=True)
                return result if self.enabled else stale()
            finally:
                self.jobs -= 1

        return asyncio.ensure_future(process())


class RoomArt:
    """One object per joined connection. A new session never inherits bytes.

    A look references an image by digest, never by URL. art_put only stages
    an image on this device. It leaves the device on an explicit room.look.
    Incoming images are requested once per distinct currently worn costume.
    """

    def __init__(self, net):
        self.net = net
        self.visible = set()
        self.cache = {}
        self.requests = {}
        self.pending = {}
        self.preparing = 0
        self.generation = 0
        self.own = None
        self.slots = asyncio.Semaphore(3)

    def close(self):
        self.net = self.own = None
        self.prune(set())

    def prune(self, visible):
        self.visible = visible
        for key in self.cache.keys() - visible:
            del self.cache[key]
        for key in self.pending.keys() - visible:
            self.receive(key, None)

    def stage(self, args):
        key = args.get("art")
        if not avatar.valid_id(key):
            raise BridgeError("INVALID_AVATAR", "形象编号不正确")
        if self.preparing >= 3:
            raise BridgeError("BUSY", "正在检查形象，请稍后再试")
        self.generation += 1
        current = self.generation
        self.preparing += 1

        async def prepare():
            try:
                item = await inspect_image(args.get("png"), art=key)
                if self.net is None or self.generation != current:
                    return stale()
                if isinstance(item, BridgeError):
                    return item
                self.own = item
                return {"art": key}
            finally:
                self.preparing -= 1

        return asyncio.ensure_future(prepare())

    def outfit(self, key):
        if not self.own or self.own["art"] != key:
            raise BridgeError("INVALID_AVATAR", "请先在本机选择这张形象图")
        return self.own["png"]

    def unwear(self):
        self.generation += 1
        self.own = None

    def get(self, key):
        if not avatar.valid_id(key) or key not in self.visible:
            raise BridgeError("NOT_FOUND", "房间成员已更换或收起这个形象")
        if key in self.cache:
            return dict(self.cache[key])
        if self.own and self.own["art"] == key:
            return dict(self.own)
        if key not in self.requests:
            self.requests[key] = asyncio.ensure_future(self._fetch(key))
        return self.requests[key]

    def receive(self, key, png):
        waiter = self.pending.get(key) if avatar.valid_id(key) else None
        if waiter is not None and not waiter.done():
            waiter.set_result(png)

    async def _fetch(self, key):
        try:
            async with self.slots:
                if self.net is None or key not in self.visible:
                    return stale()
                future = self.pending[key] = asyncio.get_running_loop().create_future()
                if not self.net.send({"t": "art_get", "art": key}):
                    return stale()
                png = await asyncio.wait_for(future, 4)
                if self.net is None or key not in self.visible:
                    return stale()
                if png is None:
                    return BridgeError("NOT_FOUND", "暂时取不到朋友的形象")
                item = await inspect_image(png, art=key)
                if self.net is None or key not in self.visible:
                    return stale()
                if isinstance(item, BridgeError):
                    return item
                self.cache[key] = item
                return dict(item)
        except (asyncio.CancelledError, Exception):
            return BridgeError("UNAVAILABLE", "朋友的形象暂时不可用")
        finally:
            self.pending.pop(key, None)
            self.requests.pop(key, None)
