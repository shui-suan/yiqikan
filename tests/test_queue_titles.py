"""Local initiation, serialized writes, privacy and stale room/queue results."""
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_titles
from yqk.bridge import Bridge
from yqk.config import Config
from yqk.media import normalize_url

VIDEO = "https://www.bilibili.com/video/BV1qW4y1a7fU/"
SECOND = VIDEO + "?p=2"


class Lookup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-titles-")
        self.addCleanup(tmp.cleanup)
        self.bridge = b = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name)
        self.lookup = b._titles
        self.addCleanup(self.lookup.close)
        b.control = None
        b.emit_entry = Mock()
        b.queue = asyncio.Queue()
        self.store = b.store
        self.room = b.plugins["sync"] = SimpleNamespace(
            my_name="自己", _room_session="session", _in_room=lambda: True,
            items=[dict(id=42, kind="url", uri=VIDEO, by="自己")], net=Mock())
        self.enterContext(patch.multiple(queue_titles, DEFER=0, INTERVAL=0))
        self.fetch = self.enterContext(patch.object(queue_titles.public_titles, "fetch_title", return_value="示例"))
        self.cover = self.enterContext(patch.object(queue_titles.public_posters, "fetch"))
        self.enterContext(patch.object(queue_titles, "LIMIT", 5))

    async def add(self, url=VIDEO, **data):
        response = await self.bridge.command("queue.add", {"items": [dict(input=url, **data)]}, "entry:desktop")
        return response["ids"][0]

    async def drain(self):
        if self.lookup.task:
            await asyncio.wait_for(self.lookup.task, 2)
        while not self.bridge.queue.empty():
            _, fn, args = self.bridge.queue.get_nowait()
            await fn(*args)

    def submit(self):
        self.lookup.submitted(self.room, VIDEO)
        self.lookup.accepted(self.room)

    async def test_local_and_room_share_one_request_and_cache(self):
        item = await self.add()
        self.submit()
        self.fetch.assert_not_called()
        self.assertFalse(self.store.get(item).get("title"))
        await self.drain()
        self.assertEqual(self.store.get(item)["title"], "示例")
        self.assertEqual(self.bridge.emit_entry.call_args.args[1]["title_update"], dict(id=item, title="示例"))
        self.room.net.send.assert_called_once_with(dict(t="pl_title", id=42, title="示例"))
        second = await self.add()
        await self.drain()
        self.fetch.assert_called_once_with(VIDEO)
        self.assertEqual(self.store.get(second)["title"], "示例")

    async def test_cover_prefetch_only_after_local_title_commit(self):
        url = "https://www.youtube.com/watch?v=aB2_-CD333D"
        self.room.items[0]["uri"] = url
        self.lookup.accepted(self.room)
        await self.drain()
        self.cover.assert_not_called()
        await self.add(url + "&token=private")
        await self.add(url, title="已有")
        await self.drain()
        self.cover.assert_not_called()
        item = await self.add(url)
        await self.drain()
        self.assertEqual(self.store.get(item)["title"], "示例")
        await asyncio.wait_for(self.lookup.cover_task, 2)
        self.cover.assert_called_once_with(url)

    async def test_room_cover_requires_unchanged_session_and_trust(self):
        url = "https://www.youtube.com/watch?v=aB2_-CD333D"
        self.room.items[0]["uri"] = url
        for why in ("session", "trust", "closed"):
            self.bridge.trusted = lambda uri: True
            self.lookup.submitted(self.room, url)
            self.lookup.accepted(self.room)
            await self.drain()
            if why == "session":
                self.room._room_session = "new"
            elif why == "trust":
                self.bridge.trusted = lambda uri: False
            else:
                self.lookup.close()
            await asyncio.gather(self.lookup.cover_task, return_exceptions=True)
            self.cover.assert_not_called()
        self.assertFalse(self.lookup.covers)

    async def test_deferred_result_cannot_replace_new_title_or_revive(self):
        first = await self.add()
        second = await self.add()
        self.submit()
        await self.lookup.task
        self.store.fill_title(first, "先到的标题")
        self.store.remove(second)
        self.room.items[0]["title"] = "房主已补齐"
        await self.drain()
        self.assertEqual(self.store.get(first)["title"], "先到的标题")
        self.assertIsNone(self.store.get(second))
        self.room.net.send.assert_not_called()

    async def test_session_change_discards_reply(self):
        self.submit()
        await self.lookup.task
        self.room._room_session = "different"
        await self.drain()
        self.room.net.send.assert_not_called()

    async def test_legacy_first_part_does_not_claim_new_row(self):
        self.room.items.insert(0, dict(id=1, kind="url", uri=VIDEO + "?p=1", by="自己"))
        self.submit()
        await self.drain()
        self.room.net.send.assert_called_once_with(dict(t="pl_title", id=42, title="示例"))

    async def test_twitch_requires_trust_and_matches_exact_published_vod_url(self):
        uri = "http://m.twitch.tv/videos/335921245/"
        key = "https://www.twitch.tv/videos/335921245"
        await self.add(uri)
        await self.drain()
        self.fetch.assert_not_called()
        self.bridge.session_trusted.add("twitch.tv")
        personal = await self.add(uri)
        self.lookup.submitted(self.room, uri)
        self.room.items = [dict(id=10, kind="url", uri=key, by="自己"),
                           dict(id=11, kind="url", uri=normalize_url(uri), by="自己")]
        self.lookup.accepted(self.room)
        await self.drain()
        self.fetch.assert_called_once_with(key)
        self.assertEqual(self.store.get(personal)["title"], "示例")
        self.room.net.send.assert_called_once_with(dict(t="pl_title", id=11, title="示例"))

    async def test_episode_and_channel_unchanged_while_trust_revoked(self):
        self.bridge.session_trusted.add("twitch.tv")
        urls = ["https://m.bilibili.com/bangumi/play/ep279768/", "https://www.twitch.tv/TwitchDev/"]
        personal = []
        self.room.items.clear()
        for i, uri in enumerate(urls, 1):
            personal.append(await self.add(uri))
            self.lookup.submitted(self.room, uri)
            self.room.items.append(dict(id=i, kind="url", uri=normalize_url(uri), by="自己"))
        self.lookup.accepted(self.room)
        await self.lookup.task
        self.assertEqual(self.fetch.call_count, 2)
        self.bridge.session_trusted.clear()
        await self.drain()
        self.assertEqual(self.store.get(personal[0])["title"], "示例")
        self.assertFalse(self.store.get(personal[1]).get("title"))
        self.room.net.send.assert_called_once_with(dict(t="pl_title", id=1, title="示例"))

    async def test_no_request_for_received_playlist_or_stale_add(self):
        self.lookup.accepted(self.room)
        self.lookup.submitted(self.room, VIDEO)
        self.room.items[0]["by"] = "别人"
        self.lookup.accepted(self.room)
        self.room.items[0]["by"] = self.room.my_name
        self.room._room_session = "new"
        self.lookup.accepted(self.room)
        await self.drain()
        self.fetch.assert_not_called()

    async def test_room_queries_require_explicit_local_submitter(self):
        self.room.on_call = AsyncMock(return_value={"label": "已加入"})
        request = dict(plugin_id="sync", action="room.add", args=dict(input=VIDEO))
        for origin in ("entry:unknown", "entry:desktop"):
            await self.bridge.command("plugin.call", request, origin)
            self.lookup.accepted(self.room)
            await self.drain()
            self.assertEqual(self.fetch.call_count, int(origin == "entry:desktop"))

    async def test_room_share_does_not_recover_private_url_after_normalization(self):
        item = await self.add(VIDEO + "?token=private")
        self.room.on_call = AsyncMock(return_value={})
        request = dict(plugin_id="sync", action="room.share", args=dict(item_id=item))
        await self.bridge.command("plugin.call", request, "entry:desktop")
        self.lookup.accepted(self.room)
        await self.drain()
        self.fetch.assert_not_called()

    async def test_no_private_or_untrusted_requests(self):
        await self.add(VIDEO, title="手填")
        await self.add(VIDEO + "?token=private")
        await self.add("https://example.invalid/video")
        await self.add("https://b23.tv/example")
        self.bridge.trusted = lambda uri: False
        await self.add(SECOND)
        self.submit()
        await self.drain()
        self.fetch.assert_not_called()

    async def test_same_id_different_page_and_write_lock_guard(self):
        item = await self.add(VIDEO, client_item_id="reused", title="已有")
        self.assertEqual(await self.add(SECOND, client_item_id="reused"), item)
        await self.drain()
        self.fetch.assert_not_called()
        other = await self.add()
        self.assertFalse(self.store.fill_title(other, "错误", expected_uri=SECOND))
        self.lookup.close()

    async def test_failure_is_silent_and_negative_cached(self):
        self.fetch.return_value = ""
        item = await self.add()
        await self.drain()
        await self.add()
        await self.drain()
        self.fetch.assert_called_once_with(VIDEO)
        self.assertFalse(self.store.get(item).get("title"))
        self.assertEqual([x.args[0] for x in self.bridge.emit_entry.call_args_list], ["queue.updated"] * 2)

    async def test_bounded_backlog_and_close(self):
        for n in range(2, 12):
            await self.add(VIDEO + f"?p={n}")
        self.assertLessEqual(len(self.lookup.pending), 5)
        self.lookup.close()
        self.assertFalse(self.lookup.pending)
        self.fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
