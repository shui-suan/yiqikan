"""Co-watching state, transient heartbeats and private episode matching (protocol 1)."""
import asyncio
from contextlib import suppress
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk.common import MAX_LINE, PROTO_VERSION, decode, encode
from yqk.room_transport import context, new_key
from yqk.server import Conn, Member, Room, Server

FEATURES = dict(presence=True, pulse=True, episode_match=True)
TAP = dict(t="pulse", item=1, kind="tap")


def add(room, name, **flags):
    conn = Conn(None, Mock())
    for k, v in flags.items():
        setattr(conn, k, v)
    member = Member(conn, name, name + "-sid")
    conn.member = room.members[name] = member
    member.room = room
    return member


def pop(m):
    return decode(m.conn.queue.get_nowait())


class Reports(unittest.TestCase):
    def setUp(self):
        self.t = 500.
        server_clock = patch("yqk.server.now", side_effect=lambda: self.t)
        server_clock.start()
        self.addCleanup(server_clock.stop)
        self.s = Server()
        self.r = r = Room("test")
        self.a = r.owner = add(r, "甲", **FEATURES)
        self.b = add(r, "乙", **FEATURES)
        self.legacy = add(r, "旧")
        r.items = [dict(id=i, kind="file", name=f"#hidden{i}") for i in (1, 2)]
        r.current, r.next_id, r.rev, r.at, r.pos, r.paused = 1, 3, 3, self.t, 30, False

    def report(self, member=None, **kwargs):
        m = member or self.a
        self.s._on_report(m, dict(dict(item=1, rev=self.r.rev, paused=False), **kwargs))
        return m.public()

    def test_report_drives_labels_not_peer_text(self):
        for fields, state in (({}, "ready"), (dict(paused=True), "paused"),
                              (dict(buffering=True, paused=True), "buffering"),
                              (dict(loading=1), "loading"), (dict(missing=1), "missing"),
                              (dict(view="away", item=None, lag_s=-12), "rewinding")):
            out = self.report(activity="spoof", file={"name": "private"}, **fields)
            self.assertEqual(out["activity"], state)
            self.assertNotIn("private", repr(out))
            self.assertEqual(out.get("lag_s"), fields.get("lag_s"))
        self.r.paused = True
        self.assertEqual(self.report(paused=True)["activity"], "ready")
        self.assertNotIn("activity", self.report(self.legacy, lag_s=5))

    def test_private_clocks_do_not_drive_room_or_leak_to_legacy_peers(self):
        out = self.report(view="away", item=None, lag_s=42, pos=9000, file=dict(name="private"))
        self.assertEqual(out["lag_s"], 42)
        self.assertIsNone(self.a.report["pos"])
        self.assertIsNone(out["file"])
        self.s._broadcast(self.r, self.r.members_msg())
        self.assertEqual(pop(self.b)["members"][0], out)
        legacy = pop(self.legacy)["members"][0]
        self.assertNotIn("lag_s", legacy)
        self.assertNotIn("activity", legacy)
        self.assertEqual(legacy["view"], "away")
        self.r.members_dirty = False
        self.report(view="away", item=None, lag_s=43)
        self.assertTrue(self.r.members_dirty)
        self.s._sync_room(self.r, self.t + 4)
        self.assertNotIn("lag_s", self.a.public())
        self.assertNotIn("activity", self.a.public())
        self.assertEqual(self.a.public()["view"], "away")

    def test_offsets_only_on_current_vod_review(self):
        for kw in (dict(view="waiting"), dict(view="catching_up"), dict(view=None),
                   dict(item=2), dict(rev=2), dict(rev=4), dict(missing=1), dict(loading=1),
                   *[dict(lag_s=v) for v in (True, 3.0, -86401, 86401, "3", [], None)]):
            out = self.report(**dict(dict(view="away", item=None, lag_s=3), **kw))
            self.assertNotIn("lag_s", out)
        self.r.live = True
        self.assertNotIn("lag_s", self.report(view="away", item=None, lag_s=32))
        self.r.live = False
        self.report(view="away", item=None, lag_s=32)
        self.s._set_current(self.r, 2, self.a.name)
        self.assertNotIn("activity", self.a.public())
        self.assertNotIn("lag_s", self.report(view="away", item=None, lag_s=32, rev=3))

    def test_pulse_enum_seat_and_no_playback_mutation(self):
        before = self.r.snapshot(self.t)
        for changes in (dict(kind=[]), dict(kind="comment"), dict(by="乙"), dict(text="secret"),
                        dict(item=1.), dict(item=True), dict(item=2), dict(pos=7), dict(resonance=True),
                        *[dict(strength=k) for k in (False, True, None, -1, 0, 4, 2., "2", {}, [])]):
            self.s._on_pulse(self.a, dict(TAP, **changes))
        self.s._on_pulse(self.legacy, TAP)
        self.s._on_pulse(self.a, dict(t="pulse", kind="tap"))
        self.assertTrue(self.b.conn.queue.empty())
        self.s._on_pulse(self.a, TAP)
        self.assertEqual(pop(self.b), dict(TAP, by="甲", strength=1, resonance=False, pos=30))
        self.assertEqual(before, self.r.snapshot(self.t))

    def test_pairs_consume_two_presses_and_change_with_selection(self):
        self.s._on_pulse(self.a, TAP)
        self.assertFalse(pop(self.a)["resonance"])
        self.t += 0.4
        self.s._on_pulse(self.a, TAP)
        self.assertFalse(pop(self.a)["resonance"])
        self.t += 2.49
        self.s._on_pulse(self.b, dict(TAP, kind="hold", strength=3))
        self.assertEqual(pop(self.a), dict(t="pulse", item=1, kind="hold", strength=3, by="乙",
                                          pos=32.89, resonance=True, streak=1, peers=["甲", "乙"]))
        self.s._on_pulse(self.a, TAP)
        self.assertFalse(pop(self.a)["resonance"])
        self.t += .4
        self.s._on_pulse(self.b, TAP)
        self.assertEqual(pop(self.a)["streak"], 2)
        self.assertTrue(self.legacy.conn.queue.empty())
        self.t += .4
        self.s._on_pulse(self.a, TAP)
        pop(self.a)
        self.s._set_current(self.r, 2, self.a.name)
        self.s._on_pulse(self.b, dict(TAP, item=2))
        self.assertFalse(pop(self.a)["resonance"])
        self.assertEqual(self.r.streak, 0)

    def test_expiry_and_reconnect_never_credit_a_replacement_or_duplicate_seat(self):
        self.s._on_pulse(self.a, TAP)
        pop(self.a)
        self.t += 2.5
        self.s._on_pulse(self.b, TAP)
        self.assertFalse(pop(self.a)["resonance"])
        new = add(self.r, "乙", **FEATURES)
        self.s._on_pulse(self.b, TAP)
        self.assertTrue(self.a.conn.queue.empty())
        self.s._on_pulse(self.a, TAP)
        self.assertFalse(pop(self.a)["resonance"])
        new.sid = self.a.sid
        self.s._on_pulse(new, TAP)
        self.assertFalse(pop(self.a)["resonance"])

    def test_nonfollowers_do_not_send_or_arm_a_pair(self):
        for changes in (dict(view="away"), dict(view="waiting"), dict(view="catching_up"), dict(missing=1)):
            self.t += 1
            self.report(**changes)
            self.s._on_pulse(self.a, TAP)
            self.assertTrue(self.b.conn.queue.empty())
        self.report()
        self.s._on_pulse(self.a, TAP)
        pop(self.b)
        self.report(view="away")
        self.report()
        self.s._on_pulse(self.a, TAP)
        self.assertTrue(self.b.conn.queue.empty(), "cycling the view cannot reset the cooldown")
        self.s._on_pulse(self.b, TAP)
        self.assertFalse(pop(self.b)["resonance"])

    def test_room_and_per_sender_limits_and_backpressure(self):
        self.r.live = True
        self.a.conn.queued_bytes = MAX_LINE
        self.s._on_pulse(self.a, TAP)
        self.assertNotIn("pos", pop(self.b))
        self.assertTrue(self.a.conn.queue.empty())
        self.t += .29
        self.s._on_pulse(self.a, TAP)
        self.assertTrue(self.b.conn.queue.empty())
        self.r.pulses.tokens = 0
        self.r.pulses.at = self.t
        self.s._on_pulse(self.b, TAP)
        self.assertTrue(self.b.conn.queue.empty())
        self.t += .05
        self.s._on_pulse(self.a, TAP)
        self.assertEqual(pop(self.b)["by"], "甲")
        self.assertTrue(self.a.conn.queue.empty())

    def test_episode_alias_scoped_to_contributor_and_file_only(self):
        group = "ab" * 8
        def publish(who, n, key=group, episode=1):
            name = f"#{n}"
            self.s._on_pl_add(who, dict(items=[dict(kind="file", name=name, series_id=key, episode=episode)]))
            return self.r.items[-1]
        a = publish(self.a, 1)
        alias = a["series_id"]
        self.assertRegex(alias, r"^[a-f0-9]{16}$")
        self.assertNotEqual(alias, group)
        self.assertEqual(publish(self.a, 2, episode=2)["series_id"], alias)
        self.assertNotEqual(publish(self.b, 3)["series_id"], alias)
        self.assertNotEqual(publish(self.b, 4, alias)["series_id"], alias)
        self.assertNotIn("episode", publish(self.legacy, 5))
        for n, pair in enumerate(((group, True), (group, 1.), (group, 0), (group, 100000), (group, None),
                                  (group.upper(), 3), ("a" * 17, 5), (None, 10), ({}, 1)), 6):
            item = publish(self.a, n, *pair)
            self.assertNotIn("series_id", item)
            self.assertNotIn("episode", item)
        self.s._on_pl_add(self.b, dict(items=[dict(kind="url", uri="https://example.org/",
                                                    series_id=alias, episode=8)]))
        self.assertNotIn("series_id", self.r.items[-1])
        self.assertEqual(a["by"], "甲")


@unittest.skipUnless(getattr(ssl, "HAS_PSK", False) and ssl.HAS_TLSv1_3, "TLS-PSK required")
class MixedWire(unittest.IsolatedAsyncioTestCase):
    async def test_optional_frames_and_old_member_shape_over_tls(self):
        key = new_key()
        server = Server()
        await server.start("127.0.0.1", 0, context(key, server=True))
        self.addAsyncCleanup(server.stop)

        async def close(writer):
            writer.close()
            with suppress(OSError, asyncio.TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 2)

        async def receive(reader, typ, predicate=lambda _: True):
            async def read():
                while True:
                    msg = decode(await reader.readline())
                    self.assertNotEqual(msg["t"], "error")
                    if msg["t"] == typ and predicate(msg):
                        return msg
                    self.assertNotEqual(msg["t"], "pulse")
            return await asyncio.wait_for(read(), 5)

        async def join(who, **opts):
            r, w = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", server.port, ssl=context(key)), 5)
            self.addAsyncCleanup(close, w)
            welcome = await receive(r, "welcome")
            self.assertTrue(all(welcome[k] is True for k in FEATURES))
            w.write(encode(dict(t="hello", v=PROTO_VERSION, name=who, room="one", sid=who, **opts)))
            return r, w, await receive(r, "room")

        ar, aw, a = await join("A", **FEATURES)
        br, bw, b = await join("B", **FEATURES)
        self.assertTrue(all(s[k] is True for s in [a, b] for k in FEATURES))
        aw.write(encode(dict(t="pl_add", items=[dict(kind="file", name="#1234")], select=True)))
        state = await receive(ar, "state")
        bw.write(encode(dict(t="report", item=None, view="away", rev=state["rev"], lag_s=12)))
        fresh = lambda m: m["members"][1].get("view") == "away"
        self.assertEqual((await receive(ar, "members", fresh))["members"][1]["lag_s"], 12)
        oldr, oldw, snap = await join("legacy")
        self.assertFalse(set(snap) & set(FEATURES))
        self.assertNotIn("lag_s", snap["members"][1])
        old = await receive(oldr, "members", fresh)
        self.assertNotIn("activity", old["members"][1])
        bw.write(encode(dict(t="report", item=1, rev=state["rev"], paused=False)))
        await receive(ar, "members", lambda m: m["members"][1].get("activity") == "ready")
        aw.write(b" " * 256 + encode(dict(TAP, kind="hold")))
        aw.write(encode(TAP))
        self.assertEqual((await receive(br, "pulse"))["kind"], "tap")
        bw.write(encode(dict(TAP, kind="hold", strength=3)))
        self.assertFalse((await receive(ar, "pulse"))["resonance"])
        self.assertEqual((await receive(ar, "pulse"))["peers"], ["A", "B"])
        oldw.write(encode(dict(t="ping", c=9)))
        self.assertEqual((await receive(oldr, "pong"))["c"], 9)


if __name__ == "__main__":
    unittest.main()
