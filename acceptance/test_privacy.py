"""本机隐私验收。全部数据临时生成，不使用个人配置、浏览器、网络或真实 mpv。"""
import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from queue_adapter import SRC  # 同其他验收脚本使用同一个源码目录
from native_host import Host
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.control import answer
from yqk.media import privacy_name
from yqk.queue_store import make_item


class Privacy(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(prefix="yqk-accept-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "sample-private.mp4"
        self.file.touch()
        cfg = Config({"plugins": "", "filename_privacy": "hash", "name": "review"})
        self.bridge = Bridge("unused", cfg, data_dir=temp.name, script_dir=temp.name)
        self.bridge.queue = asyncio.Queue()
        store = self.bridge.store
        self.item_id = store.add([make_item({"input": str(self.file)})])["ids"][0]
        self.host = Host(io.BytesIO(), cfg=cfg, store=store)

    def check_hidden(self, response):
        wire = json.dumps(response, ensure_ascii=False)
        self.assertFalse(self.root.name in wire, "响应包含本地目录")
        self.assertFalse(self.file.name in wire, "开启隐藏文件名后仍返回真实名称")
        self.assertIn(privacy_name(self.file.name, "hash"), wire)

    async def test_standby_snapshot(self):
        self.check_hidden(self.host.standby("hello", {}))

    async def test_live_snapshot(self):
        self.check_hidden(await self.bridge.command("hello", {}, "entry:browser-ext"))

    async def test_load_error(self):
        # 只模拟 mpv 返回加载错误，错误包装和控制口的响应序列化均使用生产代码。
        ipc = self.bridge.mpv

        def reply(packet):
            pending = ipc._pending.pop(packet["request_id"], None)
            if pending is not None:
                error = "error loading file" if packet["command"][0] == "loadfile" else "success"
                pending.set_result({"error": error})

        with patch.object(ipc, "_write", reply):
            result = await self.bridge.command("queue.select", {"id": self.item_id}, "entry:browser-ext")
            if asyncio.isfuture(result):
                result = await asyncio.wait_for(result, 1)
        self.assertIsInstance(result, BridgeError)
        self.assertEqual(result.code, "LOAD_FAILED")
        wire = json.dumps(answer("review", error=result), ensure_ascii=False)
        self.assertFalse(self.root.name in wire, "播放失败响应包含本地目录")
        self.assertFalse(self.file.name in wire, "播放失败响应包含隐藏的文件名")


if __name__ == "__main__":
    unittest.main(verbosity=2)
