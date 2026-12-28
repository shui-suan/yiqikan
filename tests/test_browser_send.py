"""Native Messaging through a real local control pipe. No player, registry or network."""
import asyncio
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_host
from test_native_host import Browser, code
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.queue_store import QueueStore


BV = "https://www.bilibili.com/video/BV17Ky6zqETA/"
LIVE = "https://live.bilibili.com/123"
YT = "https://www.youtube.com/playlist?list=PL1234567890abcdef"
SESSION = "a" * 24
ROWS = [dict(url=BV + ("?p=%d" % i if i > 1 else ""), title="第%d集" % i,
             duration=i, headers={"Cookie": "private"}, stream="secret") for i in range(1, 57)]


class BrowserBridge(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bridge = self.bridge = Bridge("yiqikan-desktop-test", Config({}), data_dir=tmp.name, control=True)
        bridge.queue = asyncio.Queue()
        bridge.mpv.get = AsyncMock(return_value=1234)
        bridge.mpv.command = AsyncMock()
        await bridge.enable_plugin("sync")
        room = self.room = bridge.plugins["sync"]
        room.net = Mock(connected=True)
        room.joined = True
        room._room_session = SESSION
        room.room_name = "周末"
        consumer = asyncio.create_task(bridge._consume())
        self.addCleanup(consumer.cancel)
        await bridge.control.start()
        self.addAsyncCleanup(bridge.control.stop)
        b = self.browser = await Browser(native_host.__file__, tmp.name).open()
        self.addAsyncCleanup(b.close)
        payload = (await b.ask("hello"))["data"]["snapshot"]
        ui = next(p["ui"] for p in payload["plugins"] if p["plugin_id"] == "sync")
        self.assertEqual((ui["room_session"], ui["room"]), (SESSION, "周末"))
        await b.ask("subscribe", topics=["queue", "plugins"])
        self.assertEqual(bridge.store.page()["total"], 0)

    async def asyncTearDown(self):
        self.bridge.mpv.command.assert_not_awaited()
        self.assertIsNone(self.bridge.item_id)
        self.assertIsNone(self.room.current)
        if getattr(self.bridge, "_browser_lists", None):
            self.bridge._browser_lists.close()

    async def test_single_is_queue_only_and_session_bound(self):
        ask = self.browser.ask
        pages = (LIVE, BV + "?p=7", "https://www.bilibili.com/bangumi/play/ep123",
                 "https://www.youtube.com/watch?v=abcdefghijk", "https://www.youtube.com/@%E7%8C%AB/live",
                 "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv/live",
                 "https://www.twitch.tv/sample_channel", "https://www.twitch.tv/videos/123456")
        for url in pages:
            result = await ask("browser.room.add", url=url, room_session=SESSION)
            self.assertTrue(result["ok"], result)
            msg = self.room.net.send.call_args.args[0]
            self.assertEqual((msg["t"], msg["select"], msg["queue_only"]), ("pl_add", False, True))
            self.assertEqual(msg["items"][0]["uri"], url)
            self.assertNotIn(SESSION, str(msg))
        self.room._room_session = "b" * 24
        self.assertEqual(code(await ask("browser.room.add", url=LIVE, room_session=SESSION)), "STALE_ROOM")
        self.assertEqual(self.room.net.send.call_count, len(pages))
        self.assertEqual(self.bridge.store.page()["total"], 0)
        self.room.net.send.return_value = False
        self.assertEqual(code(await ask("browser.room.add", url=BV, room_session="b" * 24)), "NOT_IN_ROOM")
        self.assertEqual(self.bridge.store.page()["total"], 0)

    async def test_rejects_extra_fields_and_private_urls_before_room_send(self):
        ask = self.browser.ask
        for url in ("https://www.twitch.tv/settings", "https://www.twitch.tv/user/clip/secret",
                    "https://www.twitch.tv/channel?token=secret", "https://www.twitch.tv/videos/123#secret",
                    "https://www.twitch.tv/Sample", "https://m.twitch.tv/sample", "https://b23.tv/abc",
                    "https://www.youtube.com/@name/live?auth=secret", "https://www.youtube.com/@name%2Flive",
                    "https://www.youtube.com/user/../live", "https://www.youtube.com/@name/%6Cive",
                    "https://www.youtube.com/@name/live/", "https://www.youtube.com/@name/live#private"):
            self.assertEqual(code(await ask("browser.room.add", url=url, room_session=SESSION)), "INVALID_MEDIA", url)
        for payload in [dict(url=BV + "?token=secret"), dict(url="https://u:p@live.bilibili.com/123"),
                        dict(url="file:///C:/secret"), dict(url="https://127.0.0.1/a.m3u8"),
                        dict(url=LIVE, play=True), dict(url=LIVE, title="private"), dict(url=LIVE, headers={})]:
            self.assertEqual(code(await ask("browser.room.add", room_session=SESSION, **payload)), "INVALID_MEDIA")
        for kind in ("series.resolve", "series.add", "queue.public.import", "queue.public.export"):
            self.assertEqual(code(await ask(kind)), "FORBIDDEN")
        for url in (YT + "&auth=secret", BV + "?auth=secret", "https://youtu.be/abcdefghijk", "file:///C:/x"):
            self.assertEqual(code(await ask("browser.series.resolve", url=url)), "SERIES_URL")
        self.room.net.send.assert_not_called()

    async def test_browser_tabs_validated_as_one_room_message_without_select(self):
        ask = self.browser.ask
        urls = [BV + "?p=2", LIVE, "https://www.youtube.com/watch?v=abcdefghijk",
                "https://www.twitch.tv/videos/12345", "https://www.youtube.com/@%E7%8C%AB/live",
                "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv/live", "https://www.twitch.tv/sample"]
        for bad in ([], [BV, BV], [BV, None], [BV, {}], [BV, YT], [BV, LIVE + "?auth=private"],
                    [BV, "https://user:pw@live.bilibili.com/123"], [BV, "https://www.twitch.tv/settings"],
                    [BV, "https://www.youtube.com/@name/live/"], [BV, "https://www.twitch.tv/sample/"],
                    [BV, "https://example.org/file.mp4"], [BV, "file:///C:/secret"],
                    [LIVE + str(i) for i in range(51)]):
            self.assertFalse((await ask("browser.series.tabs", urls=bad, room_session=SESSION))["ok"], bad)
        for extra in (dict(play=True), dict(select=True), dict(headers={}), dict(title="private")):
            result = await ask("browser.series.tabs", urls=urls, room_session=SESSION, **extra)
            self.assertEqual(code(result), "BAD_REQUEST")
        result = await ask("browser.series.tabs", urls=urls, room_session="other")
        self.assertEqual(code(result), "STALE_ROOM")
        self.room.net.send.assert_not_called()
        self.room.owner = "host"
        self.room.control_mode = "host"
        self.assertFalse(self.room._can_control())
        result = await ask("browser.series.tabs", urls=urls, room_session=SESSION)
        self.assertEqual(result["data"], {"submitted": len(urls)})
        self.room.net.send.assert_called_once()
        msg = self.room.net.send.call_args.args[0]
        self.assertEqual((msg["t"], msg["select"], msg["queue_only"]), ("pl_add", False, True))
        self.assertEqual([item["uri"] for item in msg["items"]], urls)
        self.assertNotIn(SESSION, str(msg))
        self.assertEqual(self.bridge.store.page()["total"], 0)
        self.room.net.send.return_value = False
        result = await ask("browser.series.tabs", urls=urls, room_session=SESSION)
        self.assertEqual(code(result), "NOT_IN_ROOM")
        self.assertEqual(self.bridge.store.page()["total"], 0)

    async def test_preview_isolated_no_secrets_one_room_message_then_stale(self):
        ask = self.browser.ask
        with patch("yqk.series.SeriesResolver.resolve", new=AsyncMock(return_value=ROWS)):
            page = (await ask("browser.series.resolve", url=YT))["data"]
        self.assertEqual((page["count"], page["room_session"]), (56, SESSION))
        self.assertNotIn("private", str(page))
        token = page["token"]
        last = (await ask("browser.series.page", token=token, offset=len(page["items"])))["data"]
        self.assertEqual(last["items"][-1]["index"], 56)
        self.assertIsNone(self.bridge._lists)
        target = dict(target="room", token=token, room_session=SESSION)
        for invalid in ([0], [1, 1], [True], [57], []):
            self.assertEqual(code(await ask("browser.series.add", **target, indices=invalid)), "BAD_REQUEST")
        self.assertEqual(code(await ask("browser.series.add", **target, indices=[1], items=ROWS)), "BAD_REQUEST")
        self.room.net.send.assert_not_called()
        result = await ask("browser.series.add", **target, indices=[56, 2])
        self.assertEqual(result["data"], {"submitted": 2})
        self.room.net.send.assert_called_once()
        msg = self.room.net.send.call_args.args[0]
        self.assertTrue(msg["queue_only"] and not msg["select"])
        self.assertEqual([it["uri"] for it in msg["items"]], [BV + "?p=2", BV + "?p=56"])
        self.assertEqual(self.bridge.store.page()["total"], 0)
        for key in ("private", "secret", "Cookie", token, SESSION, YT):
            self.assertNotIn(key, str(msg))
        self.room._room_session = "other"
        for session in (SESSION, "other"):
            result = await ask("browser.series.add", target="room", token=token,
                               room_session=session, indices=[1])
            self.assertEqual(code(result), "STALE_ROOM")
        self.room.net.send.assert_called_once()
        personal = dict(target="personal", token=token, indices=[2, 1])
        for expected in (2, 0):
            self.assertEqual((await ask("browser.series.add", **personal))["data"]["added"], expected)
        self.assertEqual(self.bridge.store.page()["total"], 2)
        self.room.net.send.assert_called_once()


class Standby(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.host = native_host.Host(io.BytesIO(), Config({}), QueueStore(str(self.root / "data")))
        self.host.send = Mock()

    async def ask(self, kind, **payload):
        await self.host.handle(dict(v=1, kind="req", type=kind, origin="entry:browser-ext", id="ext", payload=payload))
        return self.host.send.call_args.args[0]

    async def test_channel_recognition_does_not_grant_playback_trust(self):
        with patch.object(self.host, "_start", new=AsyncMock()) as start:
            result = await self.ask("open", input="https://www.twitch.tv/sample_channel", trust_once=False)
            self.assertEqual(code(result), "UNTRUSTED_DOMAIN")
            start.assert_not_awaited()

    async def test_standby_preview_and_personal_only_never_launch(self):
        with patch.object(self.host, "_start", new=AsyncMock()) as start, \
                patch("yqk.series.SeriesResolver.resolve", new=AsyncMock(return_value=ROWS)):
            result = await self.ask("browser.series.tabs", urls=[BV, LIVE], room_session=SESSION)
            self.assertEqual(code(result), "STALE_ROOM")
            result = await self.ask("browser.series.resolve", url="https://space.bilibili.com/123/lists/4?type=season")
            token = result["data"]["token"]
            self.assertIsNone(result["data"]["room_session"])
            self.assertEqual(self.host.store.page()["total"], 0)
            response = await self.ask("browser.series.add", target="room", room_session=SESSION, token=token, indices=[1])
            self.assertEqual(code(response), "STALE_ROOM")
            result = await self.ask("browser.series.add", target="personal", token=token, indices=[2, 1])
            self.assertEqual(result["data"]["added"], 2)
            self.assertEqual([it["uri"] for it in self.host.store.load()["items"]], [BV, BV + "?p=2"])
            self.assertNotIn("private", json.dumps(self.host.store.load()))
            self.host.standby_lists._browser_lists.close()
            start.assert_not_awaited()

    async def test_portable_start_uses_only_registered_installation(self):
        here = self.root / "app/portable_config/scripts/yiqikan"
        here.mkdir(parents=True)
        exe = self.root / "Yiqikan.exe"
        with patch.dict(os.environ, YQK_BROWSER_PORTABLE="1"), patch.object(native_host, "HERE", str(here)), \
                patch.object(native_host.winapi, "spawn_detached") as spawn, \
                patch.object(self.host, "mpv_path", side_effect=AssertionError("bare mpv")), \
                patch.object(self.host, "connect", new=AsyncMock(return_value={"mode": "live"})):
            with self.assertRaises(BridgeError) as caught:
                await self.host._start()
            self.assertEqual(caught.exception.code, "PLAYER_UNAVAILABLE")
            spawn.assert_not_called()
            exe.touch()
            self.assertEqual(await self.host._start(), {"mode": "live"})
            spawn.assert_called_once_with([str(exe.resolve())])


if __name__ == "__main__":
    unittest.main(verbosity=2)
