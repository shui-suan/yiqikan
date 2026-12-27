"""本机隐私验收。全部数据临时生成，不使用个人配置、浏览器、网络或真实 mpv。"""
import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from queue_adapter import SRC  # 同其他验收脚本使用同一个源码目录
from native_host import Host
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.control import Session, answer, frame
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

    def desktop(self, **options):
        cfg = Config(dict(plugins="", filename_privacy="hash", **options))
        b = Bridge("yiqikan-desktop-local", cfg, data_dir=str(self.root), control=True)
        b.queue = asyncio.Queue()
        b.entry = 47
        b.m.update({"path": str(self.file), "media-title": str(self.file), "duration": 180})
        b.frame_ready = True
        return b

    async def test_local_display_never_becomes_a_public_title(self):
        b = self.desktop()
        b.history.begin(b.store.get(self.item_id))
        b.history.track(25, 180)
        self.assertTrue(b.history.note())
        hello = await b.command("hello", {}, "entry:desktop")
        snap = hello["snapshot"]
        self.assertNotIn(self.root.name, json.dumps(snap))
        self.assertEqual(snap["queue"]["items"][0]["title"], self.file.name)
        self.assertEqual(snap["queue"]["items"][0]["name"], privacy_name(self.file.name, "hash"))
        self.assertEqual(snap["history"]["items"][0]["title"], self.file.name)
        self.assertEqual(snap["playback"]["local_title"], self.file.name)
        self.assertNotIn(self.file.name, snap["playback"]["title"])
        self.check_hidden(b.snapshot())
        self.check_hidden(b.public_queue())
        self.check_hidden(await b.command("hello", {"local_names": True}, "entry:browser-ext"))
        self.check_hidden(await self.desktop(desktop_filenames="no").command("hello", {}, "entry:desktop"))
        b._substitute_entries.append(47)
        self.assertNotIn("local_title", (await b.command("hello", {}, "entry:desktop"))["snapshot"]["playback"])

    async def test_desktop_and_browser_subscribe_to_the_same_events(self):
        b = self.desktop()
        sessions = []
        for origin in ("entry:browser-ext", "entry:desktop", "entry:desktop"):
            s = Session(Mock())
            s.writer.transport.get_write_buffer_size.return_value = 0
            # Even a browser asking for the display projection gets no local names.
            msg = dict(v=1, kind="req", type="hello", id=1, origin=origin,
                       payload=dict(token=b.control.token, queue_view="display"))
            self.assertTrue(b.control._accept(s, frame(msg)))
            s.topics = {"queue", "plugins", "history", "playback"}
            b.control.sessions.append(s)
            sessions.append(s)
        b.history.begin(b.store.get(self.item_id))
        b.pos = 25
        b._history(force=True)
        b._queue_changed()
        b._push_playback()
        b._push_snapshot()
        for i, s in enumerate(sessions):
            events = [json.loads(call.args[0]) for call in s.writer.write.call_args_list]
            self.assertEqual([e["type"] for e in events],
                             ["history.updated", "queue.updated", "playback.updated", "state.snapshot"])
            for e in events:
                self.assertNotIn(self.root.name, str(e))
                self.assertEqual(self.file.name in str(e), i != 0)

    async def test_search_trash_and_cache_follow_the_audience(self):
        b = self.desktop()
        for trash in (False, True):
            if trash:
                b.store.remove(self.item_id)
            args = dict(query="sample-private", trash=trash)
            self.assertEqual(b.store.search(args)["total"], 0)
            result = await (await b.command("queue.library", args, "entry:desktop"))
            self.assertEqual(result["items"][0]["title"], self.file.name)
            self.assertEqual(b.store.search(args)["total"], 0)
            self.assertEqual(b.store.search(dict(query=self.root.name, trash=trash), local_names=True)["total"], 0)
            method = "queue.trash.list" if trash else "queue.list"
            page = await b.command(method, {}, "entry:desktop")
            self.assertEqual(page["items"][0]["title"], self.file.name)
            self.assertNotIn(self.root.name, str(page))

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
