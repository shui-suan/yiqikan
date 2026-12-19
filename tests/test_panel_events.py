"""Legacy panel lifecycle and navigation. No external browser or account is needed."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"
sys.path.insert(0, str(SOURCE))
from yqk.config import Config
from yqk.cdp import CDP, CDPError
from yqk.panel import Panel, PanelWindow
from yqk.plugins.panel import PanelPlugin


class Events(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mpv = Mock()
        self.mpv.set = AsyncMock()
        self.web = web = Panel(Config({}), str(SOURCE), self.mpv, Mock(), Mock())
        web.cdp = Mock()
        web.cdp.send = AsyncMock()
        web.room.target_id = "one"
        web.started = True
        web.browse = PanelWindow(web, "browse", "stub")
        web.browse.alive = True
        web.browse.target_id = "two"

    async def test_cancelled_call_releases_pending_event(self):
        cdp = CDP()
        with self.assertRaises(CDPError):
            await cdp.send("Page.navigate")
        self.assertFalse(cdp._pending)
        cdp._send_frame = Mock()
        task = asyncio.create_task(cdp.send("Page.navigate"))
        await asyncio.sleep(0)
        self.assertEqual(len(cdp._pending), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(cdp._pending)

    async def test_later_navigation_supersedes_one_still_loading(self):
        web = self.web
        seen = []

        async def navigate(url):
            seen.append(url)
            if len(seen) == 1:
                await asyncio.Event().wait()

        web.browse.navigate = navigate
        web.request_open("comments", "https://media.example/a")
        await asyncio.sleep(0)
        first = web._navigation
        web.request_open("comments", "https://media.example/b")
        web.request_open("comments", "https://media.example/c")
        await asyncio.wait_for(web._navigation, 1)
        self.assertTrue(first.cancelled())
        self.assertTrue(web.follow)
        self.assertEqual(seen, ["https://media.example/a#yqk-comments", "https://media.example/c#yqk-comments"])
        web._on_event("Target.targetDestroyed", {"targetId": "two"}, None)
        self.assertFalse(web.follow)
        self.assertIsNone(web.browse)

    async def test_navigation_errors_do_not_disclose_targets(self):
        web = self.web
        url = "https://media.example/a?signature=not-for-logging"
        web.on_toast = Mock()
        web.cdp.send.side_effect = [CDPError(url), {"errorText": url}, {"errorText": "net::ERR_NAME_NOT_RESOLVED"}]
        with self.assertLogs("yiqikan.panel", "WARNING") as records:
            for _ in range(3):
                self.assertFalse(await web.browse.navigate(url))
        self.assertIn("ERR_NAME_NOT_RESOLVED", str(records.output))
        self.assertNotIn("signature", str(records.output) + str(web.on_toast.call_args_list))

    async def test_stop_preserves_other_pages_and_resets_margin(self):
        web = self.web
        web._margin = .36
        web.cdp.send.return_value = {"targetInfos": [{"targetId": "other", "type": "page"}]}
        await web.stop()
        await web.stop()
        self.mpv.set.assert_awaited_once_with("video-margin-ratio-right", 0.0)
        calls = web.cdp.send.await_args_list
        self.assertFalse(any(call.args[0] == "Browser.close" for call in calls))
        self.assertCountEqual([call.args[1]["targetId"] for call in calls if call.args[0] == "Target.closeTarget"],
                              ["one", "two"])

    async def test_opening_is_background_work_and_duplicate_requests_share_the_start(self):
        plugin = PanelPlugin()
        ctx = Mock()
        ctx.bridge.script_dir = str(SOURCE)
        ctx.bridge.plugins = {"sync": Mock()}
        ctx.bridge.cfg = Config({})
        start, close = asyncio.Event(), asyncio.Event()

        async def delay(web):
            start.set()
            await close.wait()
            web.started = True

        with patch.object(Panel, "start", delay):
            await plugin.on_enable(ctx)
            try:
                await asyncio.wait_for(plugin._panel_toggle(), 1)
                await asyncio.wait_for(start.wait(), 1)
                web = plugin.web
                await plugin._panel_toggle()
                self.assertIs(web, plugin.web)
                self.assertFalse(web.started)
                close.set()
                await plugin._starter
                self.assertTrue(web.started)
            finally:
                close.set()
                await plugin.on_disable()
            self.assertFalse(web.started)

    async def test_follow_stops_on_untrusted_media_and_room_change(self):
        plugin = PanelPlugin()
        plugin.web = self.web
        plugin.bridge = Mock()
        plugin.bridge.trusted.return_value = False
        plugin.sync = Mock(current=2, private=False, waiting=False, _room_session="first")
        plugin.sync._current_item.return_value = {"kind": "url", "uri": "https://media.example/a"}
        plugin._current = ("first", 1)
        self.web.follow = True
        self.web.request_open = Mock()
        await plugin.on_event("tick.1s", {})
        self.web.request_open.assert_called_once_with("room")
        plugin.bridge.trusted.return_value = True
        plugin.sync._room_session = "second"
        self.web.request_open.reset_mock()
        await plugin.on_event("tick.1s", {})
        self.web.request_open.assert_called_once_with("room")


if __name__ == "__main__":
    unittest.main(verbosity=2)
