"""Keep ordinary local IPC, room fanout and large playlist pages bounded."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import control
from yqk.common import MAX_LINE, encode, now
from yqk.plugins.room_api import RoomApi
from yqk.server import Conn, Room, Member, Server


def videos(count):
    return [{"id": i+1, "uri": "https://example.org/%d?" % i + "v" * 1800, "kind": "url",
             "title": "公开课" * 60, "by": "甲"} for i in range(count)]


class Limits(unittest.TestCase):
    def test_desktop_view_omits_signed_targets_without_affecting_older_clients(self):
        server = control.ControlServer(Mock())
        page = {"items": [dict(kind="url", id=1, title="课程", uri="https://a.example/a?private=key",
                               client_item_id="private-token", start_pos=28, played=True),
                          dict(kind="url", id=2, uri="https://b.example/b?private=key"),
                          dict(kind="file", id=3, name="#123", deleted_at=55)],
                "rev": 13, "total": 3, "offset": 0, "has_more": False}
        snap = {"queue": page, "playback": {"paused": False}}
        sessions = []
        for display in (True, False):
            writer = Mock()
            writer.transport.get_write_buffer_size.return_value = 0
            session = control.Session(writer)
            payload = {"token": server.token}
            if display:
                payload["queue_view"] = "display"
            hello = dict(kind="req", type="hello", v=control.PROTOCOL, id=1, payload=payload)
            self.assertTrue(server._accept(session, control.frame(hello)))
            session.topics = {"queue", "plugins"}
            session.result(1, "hello", {"snapshot": snap})
            session.result(2, "queue.list", page)
            session.result(3, "queue.trash.list", page)
            session.result(4, "queue.trash.restore", page)
            server.sessions.append(session)
            sessions.append(session)
        server.broadcast("queue.updated", page)
        server.broadcast("state.snapshot", snap)
        for session in sessions:
            self.assertEqual(session.writer.write.call_count, 6)
            for call in session.writer.write.call_args_list:
                frame = json.loads(call.args[0])
                data = frame.get("payload") or frame["data"]
                if "snapshot" in data:
                    data = data["snapshot"]
                rows = data.get("queue", data)["items"]
                if session is sessions[0]:
                    self.assertNotIn("private", json.dumps(data))
                    self.assertNotIn("uri", rows[0])
                    self.assertEqual((rows[0]["host"], rows[0]["title"]), ("a.example", "课程"))
                    self.assertEqual((rows[0]["start_pos"], rows[0]["played"]), (28, True))
                    self.assertEqual(rows[1]["title"], "b.example")
                    self.assertEqual(rows[2], page["items"][2])
                else:
                    self.assertEqual(rows, page["items"])
        self.assertIn("private", page["items"][0]["uri"])

    def test_snapshot_compacts_paginated_fields_only_when_needed(self):
        writer = Mock()
        writer.transport.get_write_buffer_size.return_value = 0
        session = control.Session(writer)
        queue = dict(items=videos(16), has_more=False, total=16, offset=0)
        history = {"items": [dict(id="h_" + str(i), title="🎬" * 200, pos=i, dur=1000) for i in range(20)], "enabled": True}
        room = {"members": [{"name": "🎬" * 31 + str(i), "ready": True, "status": "watching"} for i in range(50)],
                "current": videos(1)[0], "title": "云" * 200}
        snap = {"queue": queue, "history": history, "plugins": [{"plugin_id": "sync", "ui": room}],
                "playback": {"title": "当前视频", "pos": 202}}
        self.assertGreater(len(control.frame(snap)), MAX_LINE)
        session.send(control.answer(1, {"snapshot": snap}))
        session.event("state.snapshot", snap)
        self.assertEqual(writer.write.call_count, 2)
        for call in writer.write.call_args_list:
            blob = call.args[0]
            self.assertLessEqual(len(blob), MAX_LINE)
            data = json.loads(blob)
            view = data["payload"] if data["kind"] == "evt" else data["data"]["snapshot"]
            self.assertEqual(view["plugins"], snap["plugins"])
            self.assertEqual(view["playback"], snap["playback"])
            self.assertEqual(view["history"]["items"][0], history["items"][0])
            page = view["queue"]
            self.assertEqual(page["total"], 16)
            self.assertTrue(page["has_more"])
            self.assertGreater(len(page["items"]), 0)
            self.assertEqual(page["items"], videos(len(page["items"])))
        self.assertEqual(len(queue["items"]), 16)
        self.assertFalse(queue["has_more"])

    def test_shared_broadcast_is_one_immutable_frame(self):
        server, room = Server(), Room("local")
        for name in ("a", "b", "c"):
            room.members[name] = Member(Conn(None, Mock()), name, name)
        event = dict(t="playlist", items=videos(64))
        server._broadcast(room, event)
        sent = [m.conn.queue.get_nowait() for m in room.members.values()]
        event["items"].clear()
        self.assertEqual(len(json.loads(sent[0])["items"]), 64)
        self.assertTrue(all(data is sent[0] for data in sent))

    def test_late_join_after_many_long_urls(self):
        server, room = Server(), Room("long")
        m = Member(Conn(None, Mock()), "me", "me")
        m.room = room
        room.members[m.name] = m
        failures = []
        items = videos(1000)
        for start in range(0, len(items), 20):
            msg = {"items": items[start:start+20], "queue_only": True}
            self.assertLess(len(encode(msg)), MAX_LINE)
            before = len(room.items)
            server._on_pl_add(m, msg)
            while not m.conn.queue.empty():
                blob = m.conn.queue.get_nowait()
                m.conn.queued_bytes -= len(blob)
                payload = json.loads(blob)
                if payload["t"] == "error":
                    failures.append(payload["code"])
                    self.assertEqual(len(room.items), before)
            self.assertLessEqual(len(encode(room.snapshot(now()))), MAX_LINE * 16)
            if failures:
                break
        self.assertTrue(failures)
        self.assertGreater(len(room.items), 200)
        self.assertFalse(m.conn.closed)

    def test_slow_connection_cannot_hold_an_unbounded_number_of_large_lists(self):
        slow = Conn(None, Mock())
        chunk = b" " * (700 * 1024)
        for _ in range(8):
            slow.send(chunk)
        self.assertTrue(slow.closed)
        self.assertLessEqual(slow.queued_bytes, 4 * 1024 * 1024)
        slow.writer.close.assert_called()

    def test_capacity_failure_leaves_trash_and_revision_intact(self):
        server, room = Server(), Room("full")
        room.items = videos(65)
        cut = videos(66)[-1]
        room.trash = [(2, cut)]
        m = Member(Conn(None, Mock()), "me", "me")
        room.members[m.name] = m
        m.room = room
        room.owner = m
        room.fits = lambda items: False
        server._on_trash(m, {"op": "restore", "id": 66})
        self.assertEqual((room.trash, len(room.items), room.plrev), ([(2, cut)], 65, 0))
        self.assertEqual(json.loads(m.conn.queue.get_nowait())["code"], "playlist_full")

    def test_room_pages_retain_all_ids(self):
        s = RoomApi()
        s.mpv = s.bridge = None
        s._api_init()
        s.items = videos(120)
        s.my_name = "me"
        s.current = 63
        page = s._playlist_page()
        self.assertLessEqual(len(control.frame(page)), MAX_LINE)
        self.assertTrue(page["has_more"])
        self.assertLess(len(page["items"]), 50)
        ids = []
        while True:
            ids.extend(item["id"] for item in page["items"])
            if not page["has_more"]:
                break
            page = s._playlist_page(len(ids))
        self.assertEqual(ids, list(range(1, 121)))
        s.ctx = Mock()
        s.items.reverse()
        s._list_changed()
        events = s.ctx.emit_plugin_event.call_args_list
        self.assertEqual(events[-1].args[1]["rev"], page["rev"] + 1)
        self.assertEqual(s._playlist_page(30)["rev"], events[-1].args[1]["rev"])
        s._set_trash([{"id": 123}])
        s._set_trash([])
        self.assertEqual(s._trash_page({})["rev"], events[-2].args[1]["rev"] + 1)


if __name__ == "__main__":
    unittest.main()

