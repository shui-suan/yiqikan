"""Exercise the real desktop command/notification path without a media player."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import control
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE
from yqk.config import Config
from yqk.replay_format import build, dumps, loads


LOCAL = "entry:desktop"
BROWSER = "entry:browser"
TICKET = dumps(build([
    dict(kind="quiz", at=2, text="谁先来", options=["白猫", "黑猫"], answer=1, reveal_at=4),
    dict(kind="note", at=2.5, text="隐藏剧情", unlock_at=5),
    dict(kind="pause_prompt", at=6, text="休息一下"),
]))


class Sink:
    def __init__(self):
        self.messages = []
        self.transport = Mock()
        self.transport.get_write_buffer_size.return_value = 0

    def write(self, data):
        self.messages.append(json.loads(data))

    def cues(self):
        return [m["payload"]["cue"] for m in self.messages if m.get("type") == "replay.cue"]


class Sessions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        b = self.b = Bridge("yiqikan-desktop-test", Config({}), data_dir=folder.name, control=True)
        b.queue = asyncio.Queue()
        b.entry, b.frame_ready = 8, True
        source = str(Path(folder.name) / "private.mkv")
        b.m.update(path=source, duration=40, pause=True)
        b._share_source = b.entry, source, source
        self.native = {"playlist-pos": 0, "playlist/0/id": b.entry, "path": source, "time-pos": 2}
        b.mpv.get = AsyncMock(side_effect=self.native.get)
        b.mpv.command = AsyncMock()

    async def asyncTearDown(self):
        if self.b.replay:
            self.b.replay.clear()
        self.b.mpv.command.assert_not_awaited()

    async def request(self, action, **args):
        return await self.b.command("replay." + action, {"entry": 8, **args}, LOCAL)

    async def reject(self, code, action, **args):
        with self.assertRaises(BridgeError) as error:
            await self.request(action, **args)
        self.assertEqual(error.exception.code, code)
        self.assertNotIn("隐藏剧情", str(error.exception))

    async def next_job(self):
        owner, fn, args = await asyncio.wait_for(self.b.queue.get(), 2)
        self.assertIsNone(owner)
        return fn, args

    async def flush(self):
        fn, args = await self.next_job()
        await fn(*args)

    async def send(self, client, kind, args, origin=LOCAL):
        before = len(client.writer.messages)
        msg = dict(v=control.PROTOCOL, kind="req", id=before + 1, type=kind, payload=args, origin=origin)
        self.b.control._accept(client, control.frame(msg))
        # The server queues bridge calls but rejects malformed frames inline.
        while not any(m["kind"] == "res" for m in client.writer.messages[before:]):
            await self.flush()
        return next(m for m in client.writer.messages[before:] if m["kind"] == "res")

    async def connect(self, origin=LOCAL):
        client = control.Session(Sink())
        self.b.control.sessions.append(client)
        for kind, body in (("hello", {"token": self.b.control.token}), ("subscribe", {"topics": ["playback"]})):
            reply = await self.send(client, kind, body, origin)
            self.assertTrue(reply["ok"], reply)
        client.writer.messages.clear()
        return client

    async def test_only_authenticated_desktop_peers_get_cues(self):
        a, b, browser = await self.connect(), await self.connect(), await self.connect(BROWSER)
        loaded = await self.send(a, "replay.import", {"entry": 8, "text": TICKET})
        rev = loaded["data"]["rev"]
        self.assertEqual(a.writer.cues(), b.writer.cues())
        self.assertEqual([c["kind"] for c in b.writer.cues()], ["quiz"])
        choice = await self.send(b, "replay.answer", dict(entry=8, rev=rev, id=1, choice=0))
        self.assertEqual(choice["data"]["item"], dict(id=1, choice=0))
        self.assertEqual(a.writer.messages[-1]["payload"]["quizzes"][0]["choice"], 0)
        for messages in (a.writer.messages, b.writer.messages):
            self.assertNotIn("answer", str(messages))
            self.assertNotIn("隐藏剧情", str(messages))
        self.native["time-pos"] = 5
        await self.request("get")
        for peer in (a, b):
            self.assertEqual([c["kind"] for c in peer.writer.cues()], ["quiz", "reveal", "note"])
            self.assertEqual(peer.writer.cues()[1]["answer"], 1)
        self.assertFalse(browser.writer.messages)
        # A repeated hello or forged origin cannot promote a browser session.
        for cmd, payload, origin in [("hello", {"token": self.b.control.token}, LOCAL),
                                     ("replay.get", {"entry": 8}, LOCAL),
                                     ("replay.get", {"entry": 8}, BROWSER),
                                     ("replay.export", dict(entry=8, rev=rev, mode="receipt"), BROWSER)]:
            reply = await self.send(browser, cmd, payload, origin)
            self.assertEqual(reply["error"]["code"], "FORBIDDEN")
        self.assertFalse(browser.desktop)
        self.assertNotIn("隐藏剧情", str(browser.writer.messages))
        self.assertNotIn("隐藏剧情", str(self.b.snapshot()))
        self.b.mpv.path = "standalone"
        await self.reject("FORBIDDEN", "get")

    async def test_large_frames_are_scoped_to_desktop_import_and_export(self):
        desktop, browser = await self.connect(), await self.connect(BROWSER)
        # Leading blanks disappear in the canonical file. Both the large
        # create request and the escaped file in the host reply exceed 64 KiB.
        events = [dict(kind="note", at=i + 10, text=" " * 18 + "测" * 102) for i in range(190)]
        text = dumps(build(events))
        self.assertLess(len(text.encode()), MAX_LINE)
        self.assertGreater(len(control.frame({"text": text})), MAX_LINE)
        self.assertGreater(len(control.frame(events)), MAX_LINE)
        args = dict(entry=8, text=text)
        response = await self.send(desktop, "replay.import", args)
        self.assertEqual(response["data"]["count"], 190)
        self.assertNotIn("text", response["data"])
        response = await self.send(desktop, "replay.export", dict(entry=8, mode="create", events=events))
        self.assertEqual(response["data"]["text"], text)
        for peer, kind, origin in ((desktop, "ping", LOCAL), (desktop, "replay.react", LOCAL),
                                   (desktop, "replay.import", BROWSER), (browser, "replay.import", LOCAL),
                                   (browser, "replay.export", BROWSER)):
            response = await self.send(peer, kind, args, origin)
            self.assertEqual(response["error"]["code"], "BAD_REQUEST")
        invalid = await self.send(desktop, "replay.import", dict(entry=8, text=" " * (MAX_LINE + 1)))
        self.assertEqual(invalid["error"]["code"], "INVALID_REPLAY")
        too_large = await self.send(desktop, "replay.import", dict(entry=8, text=" " * control.REPLAY_FRAME))
        self.assertEqual(too_large["error"]["code"], "BAD_REQUEST")
        self.assertEqual((await self.request("get"))["count"], 190)

    async def test_atomic_import_and_revision_guards(self):
        initial = await self.request("get")
        self.assertFalse(initial["loaded"])
        rev = (await self.request("import", text=TICKET))["rev"]
        await self.request("react", rev=rev, text="好耶")
        before = await self.request("get")
        for bad in ("{}", TICKET + "null", None, []):
            await self.reject("INVALID_REPLAY", "import", text=bad)
        await self.reject("INVALID_REPLAY", "import", text=TICKET, offset=601)
        self.assertEqual(before, await self.request("get"))
        current = await self.request("offset", rev=rev, offset=1)
        self.assertGreater(current["rev"], rev)
        self.assertEqual(current["reactions"], 1)
        self.assertFalse(current["quizzes"])
        for action, payload in (("unload", {}), ("export", {"mode": "receipt"}),
                                ("react", {"text": "迟到"}), ("answer", {"id": 1, "choice": 1}),
                                ("offset", {"offset": 0})):
            await self.reject("STALE_REPLAY", action, rev=rev, **payload)
        self.assertEqual(current, await self.request("get"))
        new = await self.request("import", text=TICKET)
        self.assertEqual(new["reactions"], 0)
        await self.reject("STALE_REPLAY", "unload", rev=current["rev"])
        await self.reject("STALE_REPLAY", "unload", rev=True)
        self.assertFalse((await self.request("unload", rev=new["rev"]))["loaded"])
        await self.reject("STALE_REPLAY", "unload", rev=new["rev"])

    async def test_current_decoder_identity_and_unconfirmed_seeks(self):
        rev = (await self.request("import", text=TICKET))["rev"]
        for field, invalid in (("playlist/0/id", 9), ("path", "other.mkv"), ("playlist-pos", False),
                               ("time-pos", None), ("time-pos", float("nan"))):
            previous = self.native[field]
            self.native[field] = invalid
            await self.reject("STALE_MEDIA", "import", text=TICKET)
            await self.reject("STALE_MEDIA", "react", text="作废", rev=rev)
            self.native[field] = previous
        self.b._seek_started = 1
        await self.reject("STALE_MEDIA", "get")
        self.b._seek_started = None
        self.assertEqual((await self.request("get"))["rev"], rev)
        self.assertEqual(self.b.replay.state()["reactions"], 0)

    async def test_external_decoder_uses_confirmed_position_only(self):
        self.b.engine = "vlc"
        self.b.mpv.confirmed_position = None
        self.native["time-pos"] = self.b.pos = 30
        await self.reject("STALE_MEDIA", "import", text=TICKET)
        self.b.mpv.confirmed_position = 2.1
        state = await self.request("import", text=TICKET)
        self.assertEqual(len(state["quizzes"]), 1)
        self.assertNotIn("answer", str(state))
        self.assertFalse(any(c.args[0] == "time-pos" for c in self.b.mpv.get.await_args_list))

    async def test_invalid_operations_live_and_unknown_duration(self):
        for op, payload in (("exec", {}), ("import", {"path": "forbidden"}),
                            ("export", {"mode": "receipt", "rev": 1, "events": []}),
                            ("export", {"mode": "create", "include_notes": True}),
                            ("export", {"mode": "create", "include_bookmarks": 1}),
                            ("answer", {"rev": 1, "answer": 0}), ("react", {"at": 5})):
            await self.reject("BAD_REQUEST", op, **payload)
        for wrong in (7, False, "8", None):
            await self.reject("STALE_MEDIA", "get", entry=wrong)
        for field, bad in (("frame_ready", False), ("_short_open", True), ("loading", {"busy": True})):
            before = getattr(self.b, field)
            setattr(self.b, field, bad)
            await self.reject("STALE_MEDIA", "import", text=TICKET)
            setattr(self.b, field, before)
        self.b.m["duration"] = None
        await self.reject("STALE_MEDIA", "import", text=TICKET)
        self.b.live_window.live = True
        await self.reject("LIVE_STREAM", "import", text=TICKET)
        self.b.mpv.get.assert_not_awaited()

    async def test_bookmarks_are_opt_in_and_export_is_local(self):
        observer = await self.connect()
        await self.b.command("bookmark.add", dict(entry=8, pos=10, note="旁白"), LOCAL)
        await self.b.command("bookmark.add", dict(entry=8, pos=12, note="C:/secret.mp4", highlight=True), LOCAL)
        observer.writer.messages.clear()
        for include in (False, True):
            ticket = await self.request("export", mode="create", include_bookmarks=True, include_notes=include)
            self.assertEqual(ticket["count"], 2)
            self.assertEqual(ticket.get("hidden_notes", 0), int(include))
            self.assertEqual("旁白" in ticket["text"], include)
            self.assertEqual(loads(ticket["text"])["events"][1]["kind"], "highlight")
            self.assertNotIn("secret", ticket["text"])
            self.assertNotIn("private", ticket["text"])
        self.assertEqual(observer.writer.messages, [])

    async def test_bookmark_draft_merges_by_ms_and_skips_invalid_times(self):
        add = self.b._bookmarks.add
        _, key = self.b.bookmark_media(8)
        add(key, 1, "普通备注")
        add(key, 1.0004, "高能备注", True)
        add(key, 1, "不覆盖", True)
        add(key, 1.001, "下一毫秒")
        add(key, 2, "＜script＞")
        add(key, 3, "邀请码 YQK4-secret")
        add(key, 40, "片尾")
        add(key, 604801, "格式越界")
        add("a" * 64, 4, "另一部")
        before = Path(self.b._bookmarks.path).read_bytes()
        for notes in (True, False):
            result = await self.request("export", mode="create", include_bookmarks=True, include_notes=notes)
            self.assertEqual((result["merged"], result["skipped"], result.get("hidden_notes", 0)),
                             (2, 2, 2 if notes else 0))
            events = loads(result["text"])["events"]
            self.assertEqual([(r["kind"], r["at"], r["text"]) for r in events], [
                ("highlight", 1, "高能备注" if notes else "高能"),
                ("note", 1.001, "下一毫秒" if notes else "书签"),
                ("note", 2, "书签"), ("note", 3, "书签")])
            self.assertNotIn(key, result["text"])
        self.assertEqual(before, Path(self.b._bookmarks.path).read_bytes())
        self.b.m["duration"] = 604802
        result = await self.request("export", mode="create", include_bookmarks=True)
        self.assertEqual(result["skipped"], 1)

    async def test_bookmark_draft_empty_damaged_and_switched_media(self):
        create = dict(mode="create", include_bookmarks=True)
        await self.reject("INVALID_REPLAY", "export", **create)
        _, key = self.b.bookmark_media(8)
        self.b._bookmarks.add(key, 1, "正常")
        store = Path(self.b._bookmarks.path)
        data = json.loads(store.read_bytes())
        data["items"].append(dict(data["items"][0], note="broken\n", id="b_" + "0" * 24))
        store.write_text(json.dumps(data), encoding="utf8")
        result = await self.request("export", **create)
        self.assertTrue(result["damaged"])
        self.assertEqual(result["count"], 1)
        self.native["playlist/0/id"] = 10
        await self.reject("STALE_MEDIA", "export", **create)
        store.write_bytes(b"{")
        await self.reject("STORAGE_ERROR", "export", **create)

    async def test_background_sampling_stops_on_pause_and_never_repeats(self):
        receiver = await self.connect()
        self.b.m["pause"] = False
        self.native["time-pos"] = 0
        await self.request("import", text=TICKET)
        self.native["time-pos"] = 2
        await self.flush()
        self.b.m["pause"] = True
        for _ in range(5):
            self.b.replay.wake()
        await self.flush()
        self.assertIsNone(self.b.replay._probe)
        self.assertEqual([item["kind"] for item in receiver.writer.cues()], ["quiz"])
        self.native["time-pos"] = 6
        self.b.replay.wake()
        await self.flush()
        kinds = [item["kind"] for item in receiver.writer.cues()]
        self.assertEqual(kinds, ["quiz", "reveal", "note", "pause_prompt"])
        self.assertTrue(self.b.queue.empty())
        self.assertIsNone(self.b.replay._probe)

    async def test_clock_jump_retires_question_on_both_pages_without_dumping_missed_events(self):
        viewer, panel = await self.connect(), await self.connect()
        await self.request("import", text=TICKET)
        for page in viewer, panel:
            self.assertEqual(len(page.writer.cues()), 1)
            page.writer.messages.clear()
        # A native companion can jump directly without a preceding seek event.
        self.native["time-pos"] = 19
        self.b.replay.wake()
        await self.flush()
        for page in viewer, panel:
            self.assertEqual(page.writer.cues(), [])
            self.assertEqual([m["payload"]["quizzes"] for m in page.writer.messages], [[]])
        self.native["time-pos"] = 0
        self.b.replay.wake()
        await self.flush()
        self.native["time-pos"] = 2
        self.b.replay.wake()
        await self.flush()
        self.assertEqual(len(viewer.writer.cues()), 1)
        self.assertNotIn("answer", str(viewer.writer.messages))

    async def test_late_probe_cannot_publish_after_unload_or_replacement(self):
        receiver = await self.connect()
        rev = (await self.request("import", text=TICKET))["rev"]
        self.native["time-pos"] = 5
        self.b.replay.wake()
        callback, args = await self.next_job()
        await self.request("unload", rev=rev)
        receiver.writer.messages.clear()
        await callback(*args)
        self.assertFalse(receiver.writer.messages)
        self.native["time-pos"] = 2
        await self.request("import", text=TICKET)
        receiver.writer.messages.clear()
        await callback(*args)
        self.assertFalse(receiver.writer.messages)
        self.assertIsNone(self.b.replay._probe)

    async def test_delivery_drops_changed_entry_and_new_live_status(self):
        for changed in ("entry", "live"):
            self.b.entry = 8
            self.b.live_window.live = False
            self.native["time-pos"] = 0
            await self.request("import", text=TICKET)
            self.native["time-pos"] = 5
            self.b.replay.wake()
            callback, args = await self.next_job()
            if changed == "entry":
                self.b.entry = 9
            else:
                self.b.live_window.live = True
            await callback(*args)
            self.assertFalse(self.b.replay.state()["loaded"])
            self.assertIsNone(self.b.replay._probe)


if __name__ == "__main__":
    unittest.main()
