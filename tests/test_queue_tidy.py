"""Personal play-next and reversible, snapshot-bound queue tidying."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_store as Q
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.plugins.room_api import RoomApi


def url(name):
    return Q.make_item({"input": "https://example.org/" + name})


class Tidy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = Q.QueueStore(tmp.name)
        self.path = Path(self.q.path)

    def add(self, names):
        return self.q.add([url(name) for name in names])["ids"]

    def ids(self):
        return [row["id"] for row in self.q.load()["items"]]

    def preview(self, current=None):
        return self.q.tidy(dict(op="preview"), current)[0]

    def apply(self, preview, mode="played", current=None):
        return self.q.tidy(dict(op="apply", mode=mode, token=preview["token"]), current)[0]

    def undo(self, applied):
        return self.q.tidy(dict(op="undo", undo=applied["undo"]), None)[0]

    def test_next_from_either_side_head_and_noop(self):
        a, b, c, d = self.add("abcd")
        self.q.set_current(b)

        def move(uid, current):
            return self.q.play_next(dict(id=uid, current_id=current), current)

        self.assertEqual(move(a, b)["to"], 1)
        self.assertEqual(self.ids(), [b, a, c, d])
        self.assertEqual(move(d, b)["to"], 1)
        self.assertEqual(self.ids(), [b, d, a, c])
        self.assertEqual(self.q.load()["current_id"], b)
        before = self.path.read_bytes()
        for uid, current in [(b, b), (d, b), ("gone", b), (a, "gone"), (b, None)]:
            with self.assertRaises(BridgeError):
                move(uid, current)
        for payload in ({"id": a}, dict(id=a, current_id=None), dict(id=a, current_id=b, to=3)):
            with self.assertRaises(BridgeError):
                self.q.play_next(payload, b)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(move(c, None)["to"], 0)  # stopped, stale disk selection
        self.assertEqual(self.ids(), [c, b, d, a])

    def test_group_identity_keep_current_and_restore_gaps(self):
        ids = self.add("abcdacbc")
        a, b, c, d, a2, c2, current, c3 = ids
        self.q.remove(d)
        self.q.update(c2, start_pos=123, local_group="片单", title="从中间看")
        self.q.update(current, played=True)
        self.q.set_current(current)
        original = self.q.load()
        plan = self.preview(current)
        self.assertEqual((plan["groups"], plan["duplicates"], plan["played"]), (3, 4, 0))
        applied = self.apply(plan, "duplicates", current)
        self.assertEqual(applied["count"], 4)
        self.assertEqual(self.ids(), [a, c, current])
        self.assertEqual(self.q.load()["current_id"], current)
        self.q.update(a, title="后到的片名")
        self.assertEqual(self.undo(applied)["count"], 4)
        original["items"][0]["title"] = "后到的片名"
        self.assertEqual(self.q.load()["items"], original["items"])
        self.q.trash("queue.trash.restore", dict(id=d))
        self.assertEqual(self.ids(), ids)
        with self.assertRaises(BridgeError):
            self.undo(applied)

    def test_preview_bound_to_source_order_current_and_store(self):
        a, b, c = self.add("aba")
        preview = self.preview()
        with self.assertRaises(BridgeError):
            self.apply(preview, "duplicates", a)
        other = Q.QueueStore(self.q.dir)
        with self.assertRaises(BridgeError):
            other.tidy(dict(op="apply", mode="duplicates", token=preview["token"]), None)
        data = self.q.load()
        data["items"].reverse()
        Q.write_json(self.q.path, data)  # replacement with the same revision
        with self.assertRaises(BridgeError):
            self.apply(preview, "duplicates")
        self.assertEqual(self.ids(), [c, b, a])
        applied = self.apply(self.preview(), "duplicates")
        other.trash("queue.trash.purge", dict(id=a))
        with self.assertRaises(BridgeError):
            self.undo(applied)
        self.assertEqual(self.ids(), [c, b])

    def test_distinct_parts_and_same_source_with_different_start_positions(self):
        url_base = "https://www.bilibili.com/video/BV17Ky6zqETA/?p="
        rows = [Q.make_item(dict(input=url_base + part, start_pos=seconds))
                for part, seconds in (("2", 0), ("3", 0), ("2", 42))]
        self.assertFalse(Q.same_media(rows[0], rows[1]))
        self.assertTrue(Q.same_media(rows[0], rows[2]))
        self.q.add(rows)
        plan = self.preview()
        self.assertEqual((plan["groups"], plan["duplicates"]), (1, 1))
        applied = self.apply(plan, "duplicates")
        self.assertEqual(self.q.load()["items"], rows[:2])
        self.undo(applied)
        self.assertEqual(self.q.load()["items"], rows)

    def test_bad_inputs_failed_writes_and_damaged_queue(self):
        a, b = self.add("aa")
        plan = self.preview()
        before = self.path.read_bytes()
        for payload in (None, {}, dict(op="preview", id=a), dict(op=[]), dict(op="undo", undo=4),
                        dict(op="apply", mode=["played"], token=plan["token"]),
                        dict(op="apply", mode="duplicates", token=[], ids=[b]),
                        dict(op="undo", undo="00ff" + "0" * 32)):
            with self.assertRaises(BridgeError):
                self.q.tidy(payload, None)
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(BridgeError):
            self.apply(plan, "duplicates")
        self.assertEqual(self.path.read_bytes(), before)
        applied = self.apply(plan, "duplicates")
        with patch.object(Q, "write_json", side_effect=OSError), self.assertRaises(BridgeError):
            self.undo(applied)
        self.assertEqual(self.ids(), [a])
        self.undo(applied)
        self.path.write_bytes(b'{"items": [')
        with self.assertRaises(BridgeError):
            self.preview()
        with self.assertRaises(BridgeError):
            self.apply(plan, "duplicates")
        self.assertEqual(self.path.read_bytes(), b'{"items": [')

    def test_old_evictions_announced_and_new_batch_never_truncated(self):
        a, b, c, d = self.add("abcd")
        self.q.remove(b)
        with patch.object(Q, "TRASH_LIMIT", 2):
            for uid in (a, c, d):
                self.q.mark_played(uid)
            before = self.path.read_bytes()
            with self.assertRaises(BridgeError):
                self.apply(self.preview())
            self.assertEqual(self.path.read_bytes(), before)
            plan = self.preview(c)
            self.assertEqual((plan["played"], plan["played_evict"]), (2, 1))
            applied = self.apply(plan, current=c)
            self.assertEqual(self.ids(), [c])
            self.undo(applied)
            self.assertEqual(self.ids(), [a, c, d])

    def test_clear_estimate_matches_actual_old_record_eviction(self):
        a, b, c, d, e = self.add("abcde")
        self.q.remove(a)
        self.q.remove(b)
        with patch.object(Q, "TRASH_LIMIT", 4):
            plan = self.preview()
            self.assertEqual(plan["clear_evict"], 1)
            self.assertEqual(plan["played_evict"], 0)
            self.q.clear()
            trash = self.q.trash("queue.trash.list", {})
            self.assertEqual([it["id"] for it in trash["items"]], [c, d, e, b])

    def test_private_projection_and_disconnect(self):
        a = self.add("a")[0]
        private = self.q.add_private([dict(id=f"{n:032x}", name=f"秘密{n}.mkv")
                                      for n in (1, 2)])["ids"]
        b = self.add("b")[0]
        for uid in (a, *private, b):
            self.q.mark_played(uid)
        with patch.object(Q, "TRASH_LIMIT", 2):
            plan = self.preview()
            self.assertEqual((plan["duplicates"], plan["played"], plan["played_evict"]), (0, 4, 0))
            applied = self.apply(plan)
            self.assertEqual(self.ids(), [])
            self.undo(applied)
            self.assertEqual(self.ids(), [a, *private, b])
            applied = self.apply(self.preview())
            self.q.forget_private()
            with self.assertRaises(BridgeError):
                self.undo(applied)
        for text in (json.dumps([plan, applied], ensure_ascii=False), self.path.read_text("utf8")):
            for forbidden in ("秘密", "_dav", ":dav:", *private):
                self.assertNotIn(forbidden, text)
        self.assertEqual(self.q.trash("queue.trash.list", {})["total"], 2)

    def test_full_list_in_one_undo_with_bounded_reply(self):
        rows = [dict(url(str(i % 17)), played=True) for i in range(Q.MAX_ITEMS)]
        self.q.add(rows)
        plan = self.preview()
        self.assertEqual(plan["duplicates"], Q.MAX_ITEMS - 17)
        applied = self.apply(plan)
        self.assertEqual(applied["count"], Q.MAX_ITEMS)
        self.assertLess(len(json.dumps([plan, applied])), 512)
        self.assertEqual(self.ids(), [])
        self.undo(applied)
        self.assertEqual(self.q.load()["items"], rows)


class DesktopTidy(unittest.IsolatedAsyncioTestCase):
    async def test_draw_from_unloaded_tail_without_side_effects(self):
        with tempfile.TemporaryDirectory() as root:
            b = Bridge("yiqikan-desktop-test", Config(), data_dir=root)
            rows = [dict(url(str(i)), played=i < 997) for i in range(1000)]
            now, a, c = b.store.add(rows)["ids"][-3:]
            b.item_id = now
            before = Path(b.store.path).read_bytes()
            page = await b.command("queue.list", {}, "entry:desktop")
            self.assertEqual(page["waiting_sample"], [now, a, c])
            self.assertTrue(all(it["played"] for it in page["items"]))
            for previous, winner, is_next in [(a, c, False), (c, a, True)]:
                req = {"roll": dict(current=now, previous=previous)}
                got = await b.command("queue.list", req, "entry:desktop")
                self.assertEqual(got["roll"], {"count": 2, "next": is_next})
                self.assertEqual([it["id"] for it in got["items"]], [winner])
                self.assertEqual(got["rev"], page["rev"])
            self.assertEqual(Path(b.store.path).read_bytes(), before)
            self.assertEqual(b.item_id, now)
            for roll in [True, {}, {"current": 1, "previous": None}, {"current": None, "previous": "../x"}]:
                with self.assertRaises(BridgeError):
                    b.store.page(roll=roll)
            with self.assertRaises(BridgeError):
                Q.roll_offset(rows[:-1], dict(current=now, previous=None))

    async def test_room_draw_reads_only_local_snapshot_and_requires_same_session(self):
        room = RoomApi.__new__(RoomApi)
        room._room_session = "session"
        room._in_room = lambda: True
        room.my_name, room.current, room._playlist_rev = "a", 85, 4
        room.items = [dict(url(str(i)), id=i, played=i < 85) for i in range(1, 88)]
        args = dict(room_session="session", roll={"current": "85", "previous": "86"})
        got = await room._do_playlist(args)
        self.assertEqual(got["waiting_sample"], ["85", "86", "87"])
        self.assertEqual(got["roll"], {"count": 2, "next": False})
        self.assertEqual([row["id"] for row in got["items"]], [87])
        self.assertEqual([row["id"] for row in room.items], list(range(1, 88)))
        self.assertEqual(room.current, 85)
        with self.assertRaises(BridgeError):
            await room._do_playlist(dict(args, room_session="expired"))
        room.current = 86
        with self.assertRaises(BridgeError):
            await room._do_playlist(args)

    async def test_desktop_only_and_pending_selection_invalidated(self):
        with tempfile.TemporaryDirectory() as root:
            b = Bridge("yiqikan-desktop-test", Config(), data_dir=root)
            a, now, c = b.store.add([url("repeat"), url("repeat"), url("last")])["ids"]
            b.item_id = now
            b.pending_trust = (b.store.get(a), None, a)
            origin = "entry:desktop"
            foreign = Bridge("other", Config(), data_dir=root)
            for kind, req in [("queue.tidy", dict(op="preview")),
                              ("queue.play_next", dict(id=a, current_id=now))]:
                for bridge, sender in ((b, "entry:addon"), (foreign, origin)):
                    with self.assertRaises(BridgeError) as error:
                        await bridge.command(kind, req, sender)
                    self.assertEqual(error.exception.code, "FORBIDDEN")
            await b.command("queue.play_next", dict(id=a, current_id=now), origin)
            preview = await b.command("queue.tidy", dict(op="preview"), origin)
            result = await b.command("queue.tidy", dict(op="apply", mode="duplicates",
                                                        token=preview["token"]), origin)
            self.assertIsNone(b.pending_trust)
            self.assertEqual(b.item_id, now)
            self.assertEqual([it["id"] for it in b.store.load()["items"]], [now, c])
            await b.command("queue.tidy", dict(op="undo", undo=result["undo"]), origin)
            self.assertEqual([it["id"] for it in b.store.load()["items"]], [now, a, c])


if __name__ == "__main__":
    unittest.main()
