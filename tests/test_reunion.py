"""Private, event-driven suggestions while the room has no current item."""
import asyncio
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import history, queue_store, reunion
from yqk.common import BridgeError
from yqk.watch_journal import WatchJournal


class Returns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-reunion-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = []
        self.s = SimpleNamespace(_in_room=lambda: True, my_name="甲", members={"甲": {}, "乙": {}},
                                 current=None, _room_session="A")
        self.b = SimpleNamespace(plugins={"sync": self.s}, store=queue_store.QueueStore(self.root),
                                 history=history.History(self.root), _local_names=True,
                                 emit_entry=lambda event, value: self.events.append((event, value)))
        self.j = WatchJournal(self.b)
        self.lookup = self.j.reunion
        self.addCleanup(self.lookup.clear)
        self.file = self.root / "星旅 S02E02.mkv"
        self.file.write_bytes(b"local")
        self.item = queue_store.make_item(dict(input=str(self.file)))
        self.ticket()

    def ticket(self, title="星旅 S02E01.mkv", *, kind="file", peers=("乙",), number=1):
        self.j.store.archive(dict(id="d_%024x" % number, title=title, duration_s=30,
                                  kind=kind, peers=list(peers), ended_at=1700000000+number))

    def save_progress(self, item, done=False):
        recent = self.b.history
        recent.begin(item)
        recent.track(26, 100)
        self.assertTrue(recent.note(ended=done))
        return recent.load()[0]["id"]

    async def hint(self):
        answer = await self.lookup.request({})
        self.assertIsInstance(answer, dict)
        return answer["candidate"]

    async def test_only_the_previous_viewer_and_adjacent_episode(self):
        self.b.store.add([self.item])
        expected = await self.hint()
        self.assertEqual(expected["id"], self.item["id"])
        self.assertEqual(expected["episode"], 2)
        self.assertEqual(expected["source"], "queue")
        self.assertNotIn(str(self.root), str(expected))
        self.assertEqual(expected["next_title"], self.file.name)
        self.assertEqual(expected["by"], "乙")
        self.s.members = {"甲": {}, "丙": {}}
        self.assertIsNone(await self.hint())
        self.ticket(number=2, peers=("甲",))
        self.assertIsNone(await self.hint())
        self.s.members["乙"] = {}
        self.assertEqual(await self.hint(), expected)
        self.ticket(number=3, title="星旅 S02E03.mkv")
        self.assertIsNone(await self.hint())

    async def test_no_scan_hidden_names_offline_and_duplicate_versions(self):
        self.b.store.add([self.item])
        with patch("os.scandir", side_effect=AssertionError):
            self.assertIsNotNone(await self.hint())
        self.b._local_names = False
        self.assertIsNone(await self.hint())
        self.b._local_names = True
        other = self.root / "elsewhere" / self.file.name
        other.parent.mkdir()
        other.write_bytes(b"other")
        self.b.store.add([queue_store.make_item(dict(input=str(other)))])
        self.assertIsNone(await self.hint())
        other.unlink()
        self.assertIsNotNone(await self.hint())
        self.file.unlink()
        self.assertIsNone(await self.hint())

    async def test_history_only_and_already_played(self):
        hid = self.save_progress(self.item)
        self.assertEqual((await self.hint())["id"], hid)
        self.b.history.enabled = False
        self.assertIsNone(await self.hint())
        self.b.history.enabled = True
        self.b.store.add([self.item])
        self.assertEqual((await self.hint())["source"], "history")
        self.save_progress(self.item, done=True)
        self.assertIsNone(await self.hint())
        self.b.history.clear()
        self.b.store.mark_played(self.item["id"])
        self.assertIsNone(await self.hint())

    async def test_other_returning_peer_when_latest_title_is_missing(self):
        self.s.members["丙"] = {}
        self.ticket(number=2, peers=("丙",), title="春日 第1集.mkv")
        self.b.store.add([self.item])
        self.assertEqual((await self.hint())["by"], "乙")
        path = self.root / "春日 第2集.mkv"
        path.write_bytes(b"second title")
        self.b.store.add([queue_store.make_item(dict(input=str(path)))])
        self.assertEqual((await self.hint())["by"], "丙")

    async def test_queue_removed_during_file_check(self):
        self.b.store.add([self.item])
        def remove(path):
            self.b.store.remove(self.item["id"])
            return path
        with patch.object(reunion, "local_video", side_effect=remove):
            self.assertIsNone(await self.hint())

    async def test_automatic_query_silent_in_active_room_or_without_match(self):
        self.s.current = 5
        self.lookup.arrived()
        self.assertIsNone(self.lookup._notice)
        self.s.current = None
        self.lookup.arrived()
        await self.lookup._notice
        self.assertFalse(self.events)
        self.assertFalse(self.lookup.sent)

    async def test_no_guessing_on_labels_or_seasons(self):
        for label in ("S02E12", "EP01", "第2集", "合集 第1集至第2集", "预告 第1集",
                      "剧名 第2季", "2026", "第1季 第3集", "OVA 01", "E01—02"):
            self.assertIsNone(reunion._episode("file", label + ".mp4"), label)
        self.b.store.add([self.item])
        for title in ("星旅 S01E01.mkv", "星旅 S02E02.mkv", "星球 S02E01.mkv", "EP01.mkv", "本机影片"):
            self.ticket(title)
            self.assertIsNone(await self.hint(), title)

    async def test_public_title_only_never_send_or_resolve_uri(self):
        self.ticket("春日 第1集", kind="url")
        for uri in ("https://example.org/episode2", "https://www.bilibili.com/video/av1/?token=ab",
                    "https://www.youtube.com/watch?v=abcdefghijk"):
            self.b.store.clear()
            row = queue_store.make_item(dict(input=uri, title="春日 第2集"))
            self.b.store.add([row])
            with patch("socket.getaddrinfo", side_effect=AssertionError):
                suggestion = await self.hint()
            if "youtube" in uri:
                self.assertEqual(suggestion["id"], row["id"])
                self.assertNotIn("abcdefghijk", str(suggestion))
                self.assertNotIn("http", str(suggestion))
            else:
                self.assertIsNone(suggestion)

    async def test_private_only_no_arbitrary_peer_or_path(self):
        self.b.store.add([self.item])
        for payload in (None, dict(names=["乙"]), dict(folder=str(self.root)), dict(id="guest")):
            self.assertEqual((await self.lookup.request(payload)).code, "BAD_REQUEST")
        self.assertEqual((await self.lookup.request({"room_session": "old"})).code, "STALE_ROOM")
        self.s.current = 2
        self.assertIsNone(await self.hint())
        self.s.current = None
        self.s._in_room = lambda: False
        self.assertIsNone(await self.hint())
        self.s._in_room = lambda: True
        self.j.request("diary.prefs", {"enabled": False})
        self.assertIsNone(await self.hint())
        self.assertFalse([e for e in self.events if e[0] == "diary.reunion"])

    async def test_debounce_no_match_no_duplicate_then_leave(self):
        self.b.store.add([self.item])
        for _ in range(20):
            self.lookup.arrived()
        await self.lookup._notice
        self.assertEqual(len(self.events), 1)
        self.lookup.arrived()
        await self.lookup._notice
        self.assertEqual(len(self.events), 1)
        self.j.leave()
        self.s._room_session = "B"
        self.lookup.arrived()
        self.j.leave()
        await asyncio.sleep(.01)
        self.assertEqual(len(self.events), 1)

    async def test_stale_membership_session_deletion_and_opt_out(self):
        self.b.store.add([self.item])
        for reason in ("members", "session", "delete", "disable"):
            self.ticket()
            gate = threading.Event()
            ready = asyncio.Event()
            loop = asyncio.get_running_loop()
            find = reunion._find

            def pause(*args):
                loop.call_soon_threadsafe(ready.set)
                gate.wait(4)
                return find(*args)

            with patch.object(reunion, "_find", side_effect=pause) as stub:
                first = asyncio.create_task(self.hint())
                second = asyncio.create_task(self.hint())
                await asyncio.wait_for(ready.wait(), 2)
                if reason == "members":
                    self.s.members["新朋友"] = {}
                elif reason == "session":
                    self.s._room_session = "changed"
                elif reason == "disable":
                    self.j.request("diary.prefs", dict(enabled=False))
                else:
                    self.j.request("diary.delete", dict(id="d_%024x" % 1))
                    self.j = WatchJournal(self.b)
                gate.set()
                self.assertEqual(await asyncio.gather(first, second), [None, None])
                self.assertEqual(stub.call_count, 1)
                self.lookup = self.j.reunion

    async def test_damaged_sources_unchanged(self):
        self.b.store.add([self.item])
        for path in (self.b.store.path, self.b.history.path, self.j.store.path):
            file = Path(path)
            prior = file.read_bytes() if file.exists() else None
            file.write_bytes(b"{")
            reply = await self.lookup.request({})
            if isinstance(reply, BridgeError):
                self.assertEqual(reply.code, "STORAGE_ERROR")
            else:
                self.assertIsNone(reply["candidate"])
            self.assertEqual(file.read_bytes(), b"{")
            if prior:
                file.write_bytes(prior)
            else:
                file.unlink()


if __name__ == "__main__":
    unittest.main()
