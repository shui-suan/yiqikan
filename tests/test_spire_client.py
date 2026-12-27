"""Exercise the actual desktop bridge without starting mpv or a room."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.control import ControlServer
from yqk.queue_store import make_item
from yqk.spire_client import plan
from yqk.spire_map import validate


class Routes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-spire-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.bridge = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        self.bridge.emit_entry = Mock()
        self.store = self.bridge.store
        self.video = self.folder / "not-for-export.mkv"
        self.video.write_bytes(b"clip")
        self.store.add([make_item({"input": str(self.video)})] + [
            make_item({"input": f"https://www.bilibili.com/video/BV1qW4y1a7fU/?p={i}",
                       "title": f"放映第{i}集"}) for i in range(1, 12)])
        self.ids = [i["id"] for i in self.store.load()["items"]]

    async def call(self, op, **extra):
        args = {"op": op, **extra}
        if op not in ("get", "plan", "report"):
            args.setdefault("round", self.bridge._spire.state()["round"])
        return await self.bridge.command("spire.session", args, "entry:desktop")

    async def fails(self, code, op, **extra):
        with self.assertRaises(BridgeError) as catch:
            await self.call(op, **extra)
        self.assertEqual(catch.exception.code, code)

    async def test_active_route_keeps_eof_for_the_desktop_until_cancelled(self):
        b = self.bridge
        b.item_id = self.ids[0]
        b.m.update(path=str(self.video))
        b.play, b._history = AsyncMock(), Mock()
        eof = dict(event="property-change", name="eof-reached", data=True)
        draft = await self.call("plan", ids=self.ids[:3])
        await self.call("start", **draft)
        for op, phase in (("get", "choosing"), ("resolve", "watching")):
            state = await self.call(op)
            self.assertEqual(phase, state["phase"])
            self.store.update(b.item_id, start_pos=15.)
            b._history.reset_mock()
            await b._on_mpv(dict(eof, data=False))
            await b._on_mpv(eof)
            b.play.assert_not_awaited()
            b._history.assert_called_once_with(ended=True)
            self.assertEqual(0., self.store.get(b.item_id)["start_pos"])
            self.assertTrue(b.playback_state()["ended"])
            self.assertEqual(state, await self.call("get"))
        await b.command("queue.next", {}, "entry:desktop")
        self.assertEqual(self.ids[1], b.play.await_args.args[0]["id"])
        b.play.reset_mock()
        await self.call("cancel")
        await b._on_mpv(eof)  # a duplicate notification cannot advance the old film
        b.play.assert_not_awaited()
        await b._on_mpv(dict(eof, data=False))
        await b._on_mpv(eof)
        b.play.assert_awaited_once()

    async def test_fresh_and_finished_routes_respect_end_preference(self):
        b = self.bridge
        b.item_id = self.ids[0]
        b._step = AsyncMock()
        await b._on_eof()
        b._step.assert_awaited_once_with(1, auto=True)
        b._step.reset_mock()
        draft = await self.call("plan", ids=self.ids[:3])
        await self.call("start", **draft)
        for _ in draft["layers"]:
            await self.call("resolve")
            state = await self.call("complete")
        self.assertEqual("finished", state["phase"])
        b.end_pref = "stay"
        await b._on_eof()
        b._step.assert_not_awaited()
        b.end_pref = "next"
        await b._on_eof()
        b._step.assert_awaited_once_with(1, auto=True)

    async def test_room_still_receives_eof_during_a_solo_route(self):
        b = self.bridge
        draft = await self.call("plan", ids=self.ids[:3])
        await self.call("start", **draft)
        b.item_id = self.ids[0]
        b.store.update, b._step = Mock(), AsyncMock()
        sync = SimpleNamespace(owns_playback=lambda: True, on_event=AsyncMock())
        b.plugins["sync"] = sync
        eof = dict(event="property-change", name="eof-reached", data=True)
        await b._on_mpv(eof)
        sync.on_event.assert_awaited_once_with("mpv.event", dict(eof, old=None))
        b.store.update.assert_not_called()
        b._step.assert_not_awaited()

    async def test_plans_preserve_every_entry_and_do_not_commit(self):
        before = await self.call("get")
        for n in range(3, 13):
            draft = await self.call("plan", ids=self.ids[:n])
            self.assertEqual("start", validate(dict(op="start", round=before["round"], **draft), True))
            self.assertEqual(self.ids[:n], [i for row in draft["layers"] for i in row["ids"]])
            self.assertEqual(dict(draft), plan(self.ids[:n], self.store.load()["items"], local=True))
        self.assertEqual(before, await self.call("get"))
        self.bridge.emit_entry.assert_not_called()

    async def test_five_layers_redacted_report_and_no_side_effects(self):
        raw = (self.folder / "queue.json").read_bytes()
        draft = await self.call("plan", ids=self.ids)
        prev = await self.call("get")
        state = await self.call("start", **draft)
        self.assertEqual(state["layers"][3]["ids"], [])
        await self.fails("STALE_SPIRE", "resolve", round=prev["round"])
        await self.fails("SPIRE_PHASE", "report")
        for row in draft["layers"]:
            if row["kind"] == "fork":
                await self.fails("SPIRE_EMPTY", "resolve")
                await self.call("pick", choice=2)
                self.bridge.emit_entry.reset_mock()
                await self.call("pick", choice=2)
                self.bridge.emit_entry.assert_not_called()
            result = await self.call("resolve")
            self.assertIn(result["path"][-1]["selected"], row["ids"])
            if row["kind"] == "fork":
                self.assertEqual(row["ids"][0], result["path"][-1]["skipped"])
            state = await self.call("complete")
        self.assertEqual(state["phase"], "finished")
        self.assertEqual(state["relics"], dict(star=2, compass=2, moon=1))
        report = (await self.call("report"))["markdown"]
        for text in ["http", "not-for-export", str(self.folder), *self.ids]:
            self.assertNotIn(text, report)
        self.assertEqual(report.count("左路"), 2)
        self.assertIn("放映第1集", report)
        self.assertEqual((self.folder / "queue.json").read_bytes(), raw)
        self.bridge.emit_entry.assert_called_with("spire.updated", state)
        self.assertEqual((await self.call("cancel"))["phase"], "idle")
        self.assertEqual((await self.call("get"))["path"], [])

    async def test_wrong_ids_extra_fields_and_unknown_commands(self):
        await self.call("get")
        for ids in [[1, 2, 3], self.ids[:2], self.ids + ["more"], [*self.ids[:3], self.ids[0]],
                    ["a", "b", []], {}, None]:
            await self.fails("BAD_REQUEST", "plan", ids=ids)
        await self.fails("SPIRE_MISSING", "plan", ids=["one", "two", "three"])
        await self.fails("BAD_REQUEST", "plan", ids=self.ids[:4], title="injected")
        await self.fails("BAD_REQUEST", "start", layers=[], t="chat")
        with self.assertRaises(BridgeError):
            plan([True, 2, 3], [{"id": n} for n in range(1, 4)], local=False)
        self.bridge.emit_entry.assert_not_called()

    async def test_only_desktop_can_use_or_observe_route_calls(self):
        for origin, pipe in (("entry:browser-ext", "yiqikan-desktop-1"), ("entry:desktop", "normal")):
            self.bridge.mpv.path = pipe
            for cmd, args in (("spire.session", {"op": "get"}),
                              ("plugin.call", dict(plugin_id="sync", action="spire")),
                              ("plugin.call", dict(plugin_id="sync", action="room.spire"))):
                with self.assertRaises(BridgeError) as catch:
                    await Bridge.command(self.bridge, cmd, args, origin)
                self.assertEqual(catch.exception.code, "FORBIDDEN")
        page, ext = [SimpleNamespace(desktop=d, event=Mock(), topics={"playback"}) for d in (True, False)]
        ControlServer.broadcast(SimpleNamespace(sessions=[page, ext]), "spire.updated", {})
        page.event.assert_called_once_with("spire.updated", {})
        ext.event.assert_not_called()


if __name__ == "__main__":
    unittest.main()
