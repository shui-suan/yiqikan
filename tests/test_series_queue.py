"""Desktop collection previews, opaque selection and room boundaries."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError, MAX_LINE, encode
from yqk.config import Config
from yqk.plugins.room_api import RoomApi
from yqk.collections_api import Collections, TTL
from yqk.public_list import loads
from yqk.queue_store import make_item

URL = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
LINK = URL + "?p=6"
DOC = json.dumps(dict(format="yiqikan.list", version=1, items=[dict(title="推荐", url=URL)]))
DESKTOP = "entry:desktop"


class Cases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        b = self.b = Bridge("yiqikan-desktop-private", Config({}), data_dir=tmp.name)
        b._lists = Collections(b)
        self.addCleanup(b._lists.close)
        self.source = b._lists.resolver = Mock()
        self.rows = [dict(url=URL if i == 1 else URL + "?p=%d" % i, title="分集%d" % i, duration=i,
                          headers={"Cookie": "never"}, remote="C:/private") for i in range(1, 201)]
        self.source.resolve = AsyncMock(return_value=self.rows)
        self.room = RoomApi()
        self.room._in_room = lambda: True
        self.room._room_session = "session"
        self.room._tell = Mock()
        b.plugins["sync"] = self.room
        b.mpv.command = AsyncMock()
        b.emit_entry = Mock()

    async def request(self, kind, **args):
        result = await self.b.command(kind, args, DESKTOP)
        if asyncio.isfuture(result):
            result = await result
        if isinstance(result, BridgeError):
            raise result
        return result

    async def rejected(self, code, kind, **args):
        with self.assertRaises(BridgeError) as caught:
            await self.request(kind, **args)
        self.assertEqual(caught.exception.code, code)

    async def asyncTearDown(self):
        self.b.mpv.command.assert_not_awaited()

    async def test_paste_preview_is_inert_personal_add_is_atomic_and_url_only(self):
        with patch.object(self.b, "defer_link", side_effect=AssertionError("no redirects")):
            preview = await self.request("link.preview", text="私聊 b23.tv/abc?auth=PRIVATE\n" + LINK +
                                         "&t=90 https://evil.test/x " + URL)
            self.assertEqual((preview["count"], preview["skipped"]), (3, 1))
            self.assertNotIn("PRIVATE", str(preview))
            self.assertFalse(preview["items"][0]["trusted"])
            self.assertEqual(self.b.store.page()["total"], 0)
            payload = dict(target="personal", indices=[2, 1], token=preview["token"])
            for indices in ([1, 0], [True], [1, 1], [4], []):
                await self.rejected("BAD_REQUEST", "link.add", **dict(payload, indices=indices))
            await self.rejected("BAD_REQUEST", "link.add", **payload, items=self.rows)
            await self.rejected("STALE_LIST", "series.add", **payload)
            with self.assertRaises(BridgeError) as err:
                await self.b.command("link.add", payload, "entry:browser-ext")
            self.assertEqual(err.exception.code, "FORBIDDEN")
            for n in [2, 0]:
                self.assertEqual((await self.request("link.add", **payload))["added"], n)
            items = self.b.store.load()["items"]
            self.assertEqual([(r["uri"], r["start_pos"]) for r in items], [("https://b23.tv/abc", 0), (LINK, 90)])
            self.assertNotIn("PRIVATE", repr(items))
            self.room._tell.assert_not_called()
            self.source.resolve.assert_not_awaited()
            self.b.emit_entry.assert_called_once()
            with patch("yqk.collections_api.now", return_value=10**12):
                await self.rejected("STALE_LIST", "link.add", **payload)

    async def test_paste_room_permission_and_start_not_applied_until_selected(self):
        from yqk.server import Server, Room, Member
        preview = await self.request("link.preview", text="私聊 " + LINK + "&t=45 https://b23.tv/other")
        payload = dict(token=preview["token"], target="room", indices=[1], room_session="session")
        self.room.owner, self.room.my_name, self.room.control_mode = "owner", "friend", "host"
        await self.rejected("FORBIDDEN", "link.add", **payload)
        self.room.control_mode = "free"
        await self.rejected("STALE_ROOM", "link.add", **dict(payload, room_session="other"))
        self.room._tell.assert_not_called()
        self.assertEqual((await self.request("link.add", **payload))["submitted"], 1)
        msg = self.room._tell.call_args.args[0]
        self.assertTrue(msg["queue_only"] and not msg["select"])
        self.assertEqual(msg["items"], [dict(uri=LINK, kind="url", start_pos=45)])
        server, room, member = Server(), Room("room"), Member(Mock(), "owner", "a")
        member.room = room
        room.members[member.name] = room.owner = member
        server._on_pl_add(member, msg)
        self.assertIsNone(room.current)
        server._on_pl_select(member, {"id": room.items[0]["id"]})
        self.assertEqual(room.pos, 45)
        self.room._room_session = "other"
        await self.rejected("STALE_ROOM", "link.add", **payload)
        self.assertEqual(self.b.store.page()["total"], 0)

    async def test_bounded_pages_and_safe_selection(self):
        for row in self.rows:
            row["title"] = "🍿"*200
        page = await self.request("series.resolve", url=LINK)
        indices = []
        while True:
            self.assertLess(len(encode(page)), MAX_LINE)
            self.assertNotIn("never", str(page))
            self.assertEqual(page["offset"], len(indices))
            indices.extend(row["index"] for row in page["items"])
            if not page["has_more"]:
                break
            page = await self.request("series.page", token=page["token"], offset=len(indices))
        self.assertEqual(indices, list(range(1, 201)))
        self.assertEqual(self.b.store.page()["total"], 0)
        selected = dict(token=page["token"], indices=indices[::-1], target="room", room_session="session")
        self.assertEqual(await self.request("series.add", **selected), {"submitted": 200})
        message = self.room._tell.call_args.args[0]
        self.assertLessEqual(len(encode(message)), MAX_LINE)
        self.assertTrue(message["queue_only"] and not message["select"])
        self.assertEqual([item["uri"] for item in message["items"]], [r["url"] for r in self.rows])
        for secret in ("never", "Cookie", "private", page["token"], "session"):
            self.assertNotIn(secret, str(message))

    async def test_blocking_metadata_never_owns_the_playback_queue(self):
        wait = asyncio.Event()

        async def slow(url):
            await wait.wait()
            return self.rows

        self.source.resolve.side_effect = slow
        tasks = [await self.b.command("series.resolve", {"url": URL}, DESKTOP) for _ in range(4)]
        await self.rejected("BUSY", "series.resolve", url=URL)
        self.assertEqual((await self.request("queue.list"))["total"], 0)
        self.room._room_session = "other"
        wait.set()
        for preview in await asyncio.gather(*tasks):
            self.assertEqual(preview["room_session"], "session")
            for session in ("session", "other"):
                await self.rejected("STALE_ROOM", "series.add", token=preview["token"],
                                    indices=[1], target="room", room_session=session)
        self.room._tell.assert_not_called()

    async def test_host_only_and_no_untrusted_rows(self):
        for kind in ("series.resolve", "series.add", "queue.labels", "queue.public.import",
                     "queue.public.export", "queue.public.add"):
            with self.assertRaises(BridgeError) as error:
                await self.b.command(kind, {}, "entry:browser")
            self.assertEqual(error.exception.code, "FORBIDDEN")
        self.rows[-1]["url"] = "http://127.0.0.1/secret"
        await self.rejected("INVALID_LIST", "series.resolve", url=URL)
        self.assertFalse(self.b._lists._previews)
        self.b.capabilities["series"] = False
        await self.rejected("PLAYER_UNSUPPORTED", "series.resolve", url=LINK)
        await self.rejected("BAD_REQUEST", "queue.public.import", path=LINK)
        await self.rejected("BAD_REQUEST", "queue.public.export", ids=None)
        await self.rejected("BAD_REQUEST", "queue.public.export", path="local")

    async def test_preview_expiry_cross_use_and_hostile_indices(self):
        preview = await self.request("series.resolve", url=URL)
        file = await self.request("queue.public.import", text=DOC)
        t = preview["token"]
        for indices in ([], [0], [-1], [1,1], [201], [1.0], [True], [None], [[1]], "1", None):
            await self.rejected("BAD_REQUEST", "series.add", token=t, indices=indices, target="personal")
        await self.rejected("BAD_REQUEST", "series.page", token=t, offset=True)
        await self.rejected("BAD_REQUEST", "series.add", token=t, indices=[1], target="room",
                            room_session="session", group="不要发送")
        await self.rejected("STALE_LIST", "series.add", token=file["token"], indices=[1],
                            target="room", room_session="session")
        await self.rejected("STALE_LIST", "queue.public.add", token=t, indices=[1])
        await self.rejected("BAD_REQUEST", "queue.public.add", token=file["token"], indices=[1], target="room")
        with patch("yqk.collections_api.now", return_value=self.b._lists._previews[t]["expires"] + TTL):
            await self.rejected("STALE_LIST", "series.page", token=t, offset=0)
        self.assertFalse(self.b._lists._previews)
        self.assertEqual(self.b.store.page()["total"], 0)
        self.room._tell.assert_not_called()

    async def test_private_labels_do_not_enter_events_or_public_file(self):
        file = await self.request("queue.public.import", text=DOC)
        one = await self.request("queue.public.add", token=file["token"], indices=[1], group="周末")
        self.assertEqual(one["added"], 1)
        await self.request("queue.labels", ids=one["ids"], tags=["私有"], rev=one["rev"])
        row, = (await self.request("queue.labels", ids=one["ids"]))["items"]
        self.assertEqual((row["tags"], row["group"]), (["私有"], "周末"))
        found = await self.request("queue.library", query="私有", labels=True)
        self.assertEqual(found["total"], 1)
        doc = await self.request("queue.public.export", ids=one["ids"])
        self.assertEqual(loads(doc["text"]), [dict(url=URL, title="推荐")])
        for private in ("周末", "私有"):
            self.assertNotIn(private, str(self.b.emit_entry.call_args_list))
        self.room._tell.assert_not_called()

    async def test_short_link_cannot_lose_original_privacy_boundary(self):
        item = make_item({"input": "https://b23.tv/short"})
        self.b._play_target = AsyncMock(return_value={"status":"loaded"})
        with patch.object(self.b, "defer_link", side_effect=lambda _, use, **kw: asyncio.create_task(use(LINK))):
            await (await self.b.play(item, DESKTOP))
        resolved = self.b._play_target.call_args.args[0]
        self.assertEqual(resolved["uri"], LINK)
        self.b.store.add_playing(resolved)
        await self.rejected("INVALID_LIST", "queue.public.export")


if __name__ == "__main__":
    unittest.main()
