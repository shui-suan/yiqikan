"""Play Next uses pl_move and guards the room/session on both sides."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.plugins.sync import SyncPlugin
from yqk.server import Conn, Member, Room, Server


class NextInRoom(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = Server()
        self.room = Room("room")
        for name in ("owner", "friend"):
            m = Member(Conn(None, Mock()), name, name)
            m.room = self.room
            self.room.members[name] = m
        self.owner = self.room.owner = self.room.members["owner"]
        self.friend = self.room.members["friend"]
        self.room.items = [dict(id=i, kind="file", name=f"{i}.mkv")
                           for i in range(1, 6)]
        self.room.next_id = 6
        self.room.current = 2
        self.plugin = p = SyncPlugin()
        p.net = Mock(connected=True)
        p.joined = True
        p.my_name, p.owner = "friend", "owner"
        p.control_mode = self.room.control_mode = "free"
        p._room_session = "this-session"
        p.items = self.room.items.copy()
        p.current = self.room.current

    def ids(self):
        return [x["id"] for x in self.room.items]

    async def send(self, **args):
        self.plugin.net.send.reset_mock()
        await self.plugin._do_move(dict(room_session="this-session", **args))
        self.plugin.net.send.assert_called_once()
        return self.plugin.net.send.call_args.args[0]

    @staticmethod
    def receive(member):
        return json.loads(member.conn.queue.get_nowait())

    async def test_guest_moves_in_free_room_both_sides_see_order_not_a_load(self):
        packet = await self.send(id=1, after_current="2")
        self.assertEqual(packet, dict(t="pl_move", id=1, to=1, after_current=2))
        rev = self.room.rev
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.ids(), [2, 1, 3, 4, 5])
        for m in (self.owner, self.friend):
            update = self.receive(m)
            self.assertEqual((update["t"], update["current"], update["cause"]),
                             ("playlist", 2, "move"))
            self.assertEqual([x["id"] for x in update["items"]], self.ids())
            self.assertTrue(m.conn.queue.empty())
        self.assertEqual(self.room.rev, rev)
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.room.plrev, 1)  # idempotent replay

    async def test_insert_between_click_and_dispatch_recomputes_destination(self):
        packet = await self.send(id=5, after_current="2")
        self.assertEqual(packet["to"], 2)
        self.server._on_pl_move(self.owner, dict(id=4, to=0))
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.ids(), [4, 1, 2, 5, 3])
        self.assertEqual(self.room.current, 2)

    async def test_stale_switch_or_removal_rejected_instead_of_moving_by_index(self):
        packet = await self.send(id=4, after_current="2")
        for current in (None, 1, 3, 5):
            self.room.current = current
            self.server._on_pl_move(self.friend, packet)
            self.assertEqual(self.receive(self.friend)["code"], "stale_playlist")
        self.room.current = 2
        self.room.items.pop(3)
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.receive(self.friend)["code"], "stale_playlist")
        self.assertEqual(self.ids(), [1, 2, 3, 5])
        self.assertEqual(self.room.plrev, 0)

    async def test_idle_moves_to_head_or_refuses_a_changed_anchor(self):
        self.room.current = self.plugin.current = None
        packet = await self.send(id=4, after_current=None)
        self.assertEqual(packet, dict(t="pl_move", id=4, to=0, after_current=None))
        self.room.current = 2
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.receive(self.friend)["code"], "stale_playlist")
        self.room.current = None
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.ids(), [4, 1, 2, 3, 5])
        self.assertIsNone(self.room.current)

    async def test_control_rechecked_on_dispatch_and_owner_allowed(self):
        packet = await self.send(id=4, after_current="2")
        self.room.control_mode = self.plugin.control_mode = "host"
        with self.assertRaises(BridgeError) as error:
            await self.send(id=4, after_current="2")
        self.assertEqual(error.exception.code, "FORBIDDEN")
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.receive(self.friend)["code"], "forbidden")
        self.assertEqual(self.room.plrev, 0)
        self.server._on_pl_move(self.owner, packet)
        self.assertEqual(self.ids(), [1, 2, 4, 3, 5])

    async def test_reject_stale_session_bad_current_active_and_adjacent(self):
        p = self.plugin
        good = dict(room_session="this-session", id=4, after_current="2")
        for change in [dict(id=2), dict(id=3), dict(id=6), dict(to=2),
                       dict(room_session=None), dict(room_session="previous"),
                       *[dict(after_current=a) for a in ("1", None, True, 2, [])]]:
            with self.assertRaises(BridgeError):
                await p._do_move({**good, **change})
        p.net.send.assert_not_called()
        self.room.current = 1
        for anchor in (True, "1", 1.0, {}, []):
            self.server._on_pl_move(self.owner, dict(id=4, to=1, after_current=anchor))
        self.server._on_pl_move(self.owner, dict(id=1, to=2, after_current=1))
        self.server._on_pl_move(self.owner, dict(id=3, after_current=1))
        self.assertEqual(self.room.plrev, 0)
        p.current = self.room.current = None
        self.room.items = p.items = []
        with self.assertRaises(BridgeError):
            await self.send(id=4, after_current=None)
        self.server._on_pl_move(self.owner, dict(id=4, to=0, after_current=None))
        self.assertEqual(self.ids(), [])

    async def test_legacy_peers_see_the_same_absolute_zero_based_index(self):
        packet = await self.send(id=5, after_current="2")
        packet.pop("after_current")
        self.server._on_pl_move(self.friend, packet)
        self.assertEqual(self.ids(), [1, 2, 5, 3, 4])
        manual = await self.send(id=2, to=0)
        self.assertEqual(manual, dict(t="pl_move", id=2, to=0))
        self.server._on_pl_move(self.friend, manual)
        self.assertEqual(self.ids(), [2, 1, 5, 3, 4])
        self.assertEqual(self.room.current, 2)


if __name__ == "__main__":
    unittest.main()
