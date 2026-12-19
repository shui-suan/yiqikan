"""Legacy plugin, profile and danmaku settings: safe local edits and startup."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import plugin
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.plugins.room_api import RoomApi


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "plugins.json"

    def test_preserves_other_switches_and_unrecognized_metadata(self):
        self.file.write_text('{"sync":false,"unregistered":true,"extra":{"value":12}}', encoding="utf-8-sig")
        self.assertEqual(plugin.choices(self.root), {"sync": False, "unregistered": True})
        plugin.remember(self.root, "danmaku", True)
        self.assertEqual(json.loads(self.file.read_bytes()), dict(sync=False, unregistered=True,
                                                                danmaku=True, extra={"value": 12}))

    def test_damaged_file_untouched_until_edit_then_backed_up(self):
        blob = b'{"sync":false, "broken": '
        self.file.write_bytes(blob)
        self.assertEqual(plugin.choices(self.root), {})
        self.assertEqual(self.file.read_bytes(), blob)
        plugin.remember(self.root, "sync", True)
        self.assertEqual(plugin.choices(self.root), {"sync": True})
        self.assertEqual([p.read_bytes() for p in self.root.glob("plugins.broken-*.json")], [blob])

    def test_access_failure_keeps_original_and_hides_path(self):
        self.file.write_bytes(b'{"sync":false}')
        with patch("builtins.open", side_effect=PermissionError("private-path")):
            with self.assertRaises(BridgeError) as raised:
                plugin.remember(self.root, "danmaku", True)
        self.assertEqual(raised.exception.code, "STORAGE_ERROR")
        self.assertNotIn("private-path", str(raised.exception))
        self.assertEqual(self.file.read_bytes(), b'{"sync":false}')

    def test_unsupported_schema_or_large_file_blocks_write(self):
        for blob in (b'{"schema":2,"data":{}}', b'{"data":"' + b'a'*68000 + b'"}'):
            with self.subTest(length=len(blob)):
                self.file.write_bytes(blob)
                with self.assertRaises(BridgeError):
                    plugin.remember(self.root, "sync", True)
                self.assertEqual(self.file.read_bytes(), blob)

    def test_renaming_does_not_destroy_other_profile_fields(self):
        room = RoomApi()
        room._desktop = True
        room.ctx = Mock(data_dir=str(self.root))
        path = self.root / "profile.json"
        path.write_bytes(b'{"name":"a","future":12}')
        room._rename("小明")
        self.assertEqual(json.loads(path.read_bytes()), {"name": "小明", "future": 12})
        path.write_bytes(b"bad")
        room._rename("归来")
        self.assertEqual(room.my_name, "归来")
        self.assertEqual([p.read_bytes() for p in self.root.glob("profile.broken-*.json")], [b"bad"])


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bridge = Bridge("", Config({}), script_dir=str(self.root / "scripts" / "yiqikan"),
                             data_dir=folder.name)
        self.bridge.toast = Mock()

    async def test_rejects_malformed_boolean(self):
        for enabled in ("false", 1, None, {}, []):
            with self.subTest(enabled=enabled):
                with self.assertRaises(BridgeError):
                    await self.bridge.command("plugin.toggle", {"enabled": enabled, "plugin_id": "danmaku"},
                                              "entry:desktop")
        self.assertEqual(self.bridge.plugins, {})
        self.assertFalse((self.root / "plugins.json").exists())

    async def test_failed_start_releases_resources_and_does_not_autoenable(self):
        class Failing(plugin.BridgePlugin):
            plugin_id = "probe"
            name = "probe"
            cleaned = False
            async def on_enable(self, ctx):
                self.ctx = ctx
                raise RuntimeError("deliberate failure")
            async def on_disable(self):
                self.cleaned = True

        item = Failing()
        with patch.dict(plugin.BUILTIN, probe=("", "", "probe")), patch.object(plugin, "create", return_value=item):
            with self.assertLogs("yiqikan", level="ERROR"), self.assertRaises(BridgeError):
                await self.bridge.enable_plugin("probe", remember=True)
        self.assertNotIn("probe", self.bridge.plugins)
        self.assertFalse(plugin.choices(self.root).get("probe"))
        self.assertTrue(item.cleaned)

    async def test_disable_still_revokes_local_effect_if_storage_is_locked(self):
        await self.bridge.enable_plugin("danmaku")
        with patch.object(plugin, "remember", side_effect=BridgeError("STORAGE_ERROR", "busy")):
            await self.bridge.disable_plugin("danmaku", remember=True)
        self.assertNotIn("danmaku", self.bridge.plugins)
        self.bridge.toast.assert_called_once()

    async def test_enable_is_undone_when_settings_cannot_be_saved(self):
        with patch.object(plugin, "remember", side_effect=BridgeError("STORAGE_ERROR", "busy")):
            with self.assertRaises(BridgeError):
                await self.bridge.enable_plugin("danmaku", remember=True)
        self.assertNotIn("danmaku", self.bridge.plugins)
        self.assertFalse((self.root / "plugins.json").exists())

    async def test_two_danmaku_editors_preserve_separate_fields(self):
        config = self.root / "plugins/danmaku/settings.json"
        config.parent.mkdir(parents=True)
        config.write_bytes(b'{"area":0.4,"size":43,"duration":-1,"newkey":"unchanged"}')
        other = Bridge("", Config({}), script_dir=self.bridge.script_dir, data_dir=str(self.root))
        for app in (self.bridge, other):
            await app.enable_plugin("danmaku")
            self.assertEqual(app.plugins["danmaku"].options["size"], 43)
        await self.bridge.plugins["danmaku"].on_call("settings", {"size": 45})
        await other.plugins["danmaku"].on_call("settings", {"opacity": .25})
        final = json.loads(config.read_bytes())
        self.assertEqual(final["newkey"], "unchanged")
        self.assertEqual((final["size"], final["area"], final["opacity"]), (45, .4, .25))
        self.assertTrue(4 <= final["duration"] <= 20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
