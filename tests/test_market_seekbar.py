"""Local seekbar and theme lifecycles. No display, mpv or network."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.control import Session
from yqk.market import schema as s
from yqk.market.service import Market

HUNTER = "yiqikan.hunter"
SLANT = "yiqikan.slant"
NIGHT = "yiqikan.night"
MATCHA = "yiqikan.matcha"
INDEX = (ROOT / "market/index.v2.json").read_bytes()
OLD_INDEX = (ROOT / "market/index.json").read_bytes()
PACKAGES = s.parse_index(INDEX)
SKIN = PACKAGES[HUNTER]["1.0.0"]


class CatalogTests(unittest.TestCase):
    def test_legacy_catalog_is_only_the_original_kinds(self):
        self.assertEqual(s.API, 1)
        old = s.parse_index(OLD_INDEX)
        legacy = {pid: versions for pid, versions in PACKAGES.items()
                  if next(iter(versions.values()))["kind"] in ("break", "danmaku")}
        self.assertEqual(old, legacy)
        self.assertEqual({item["kind"] for group in old.values() for item in group.values()},
                         {"break", "danmaku"})

    def test_parameters_require_the_exact_fields_and_permission(self):
        self.assertEqual(SKIN["permissions"], ["ui.seekbar"])
        for key, (lo, hi) in s.LIMITS["seekbar"].items():
            for value in (lo, hi):
                s.manifest(dict(SKIN, defaults=dict(SKIN["defaults"], **{key: value})))
            for value in (lo - .01, hi + .01, False, None, "red", float("inf")):
                with self.subTest(key=key, value=value), self.assertRaises(BridgeError):
                    s.manifest(dict(SKIN, defaults=dict(SKIN["defaults"], **{key: value})))
            with self.assertRaises(BridgeError):
                s.manifest(dict(SKIN, defaults={k: v for k, v in SKIN["defaults"].items() if k != key}))
        for edit in (dict(permissions=[]), dict(permissions=["ui.seekbar", "playback.clock"]),
                     dict(defaults=dict(SKIN["defaults"], css="color: red")), dict(script="x.js")):
            with self.assertRaises(BridgeError):
                s.manifest(dict(SKIN, **edit))

    def test_theme_only_accepts_four_bounded_numbers_and_one_permission(self):
        theme = PACKAGES[NIGHT]["1.0.0"]
        self.assertEqual(theme["permissions"], ["ui.theme"])
        for key, high in (("hue", 360), ("base", 360), ("vivid", 1), ("wash", 1)):
            for value in (0, .5, high):
                s.manifest(dict(theme, defaults=dict(theme["defaults"], **{key: value})))
            for value in (-.01, high + .01, True, None, "red", float("inf"), float("nan")):
                with self.subTest(key=key, value=value), self.assertRaises(BridgeError):
                    s.manifest(dict(theme, defaults=dict(theme["defaults"], **{key: value})))
            with self.assertRaises(BridgeError):
                s.manifest(dict(theme, defaults={k: v for k, v in theme["defaults"].items() if k != key}))
        for extra in (dict(permissions=[]), dict(permissions=["ui.seekbar"]),
                      dict(permissions=["ui.theme", "ui.seekbar"]), dict(script="color.js"),
                      dict(defaults=dict(theme["defaults"], css="color:red"))):
            with self.assertRaises(BridgeError):
                s.manifest(dict(theme, **extra))

    def test_future_kinds_are_skipped_only_for_readers(self):
        other = dict(SKIN, id="later.example", kind="later", permissions=["ui.later"])
        doc = json.loads(INDEX)
        entry = {"manifest": other, "sha256": s.digest(other)}
        doc["releases"].append(entry)
        raw = s.encode(doc)
        with self.assertRaises(BridgeError):
            s.parse_index(raw)
        with tempfile.TemporaryDirectory() as tmp:
            market = Market(tmp)
            with patch("yqk.market.catalog.download", return_value=raw):
                info, _ = market.dispatch("refresh", {})
            self.assertEqual(info["count"], len(PACKAGES))
            self.assertEqual(market.catalog.load(), (PACKAGES, []))
            with self.assertRaises(BridgeError):
                market.dispatch("inspect", {"package": s.encode(other)})
            for change in (dict(id=HUNTER), dict(kind="seekbar", defaults={}), dict(version="bad")):
                entry["manifest"] = dict(other, **change)
                entry["sha256"] = s.digest(entry["manifest"])
                with self.assertRaises(BridgeError):
                    s.parse_index(s.encode(doc), skip_unknown=True)
            entry.update(manifest=other, sha256="0" * 64)
            with patch("yqk.market.catalog.download", return_value=s.encode(doc)), self.assertRaises(BridgeError):
                market.dispatch("refresh", {})
            self.assertEqual(market.catalog.cache.read_bytes(), raw)

    def test_legacy_cache_survives_a_new_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "market/index.json"
            legacy.parent.mkdir()
            legacy.write_bytes(OLD_INDEX)
            # The bundled catalog can lag the cached one. Prove both are read.
            bundled = Path(tmp) / "bundle.json"
            bundled.write_bytes(s.build_index([PACKAGES["yiqikan.break"]["1.0.0"]]))
            market = Market(tmp, bundled=bundled)
            self.assertEqual(market.catalog.load()[0], s.parse_index(OLD_INDEX))
            with patch("yqk.market.catalog.download", return_value=INDEX):
                market.dispatch("refresh", {})
            self.assertEqual(market.catalog.load(), (PACKAGES, []))
            self.assertEqual(legacy.read_bytes(), OLD_INDEX)


class SeekbarTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.restart()

    def restart(self):
        self.bridge = Bridge("", Config(), data_dir=self.root, control=True)
        self.events = []
        writer = Mock()
        writer.transport.get_write_buffer_size.return_value = 0
        writer.write.side_effect = lambda raw: self.events.append(json.loads(raw))
        self.session = Session(writer)
        self.session.topics = {"plugins"}
        self.bridge.control.sessions.append(self.session)

    async def request(self, action, **payload):
        pending = await self.bridge.command("market." + action, payload, "entry:desktop")
        result = await pending
        if isinstance(result, BridgeError):
            raise result
        return result

    async def install(self, pid, obj=None, action="install"):
        extra = {}
        if obj:
            extra["package"] = s.encode(obj).decode()
            info = await self.request("inspect", **extra)
        else:
            info = await self.request("detail", id=pid)
        m = info["manifest"]
        await self.request(action, id=pid, version=m["version"], grants=m["permissions"],
                           sha256=info["sha256"], revision=info["revision"], **extra)
        return info["settings"]

    async def verify(self, expected, changed=True, *, theme=None):
        payload = {"seekbar": expected, "theme": theme}
        emitted = [ev["payload"] for ev in self.events if ev["type"] == "appearance.updated"]
        self.assertEqual(emitted, [payload] if changed else [])
        hello = await self.bridge.command("hello", {}, "entry:desktop")
        self.assertEqual(hello["snapshot"]["appearance"], payload)
        self.events.clear()

    async def test_new_session_and_one_effect_at_a_time(self):
        await self.verify(None, False)
        self.assertIsNone(self.bridge.market)
        found = await self.request("list", category="seekbar")
        self.assertEqual({row["id"] for row in found["items"]}, {SLANT, HUNTER})
        await self.install("yiqikan.break")
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 1)
        hunter = await self.install(HUNTER)
        await self.verify(hunter)
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 2)
        self.bridge.snapshot()["appearance"]["seekbar"].clear()
        await self.request("list")
        await self.verify(hunter, False)
        self.restart()
        await self.bridge._market().request("_startup", {})
        await self.verify(hunter)
        slant = await self.install(SLANT)
        await self.verify(slant)
        self.assertFalse((await self.request("detail", id=HUNTER))["enabled"])
        await self.request("permissions", id=SLANT, grants=[])
        await self.verify(None)
        with self.assertRaises(BridgeError):
            await self.request("toggle", id=SLANT, enabled=True)
        await self.request("toggle", id=HUNTER, enabled=True)
        await self.verify(hunter)
        await self.request("uninstall", id=HUNTER)
        await self.verify(None)
        await self.request("uninstall", id=SLANT)
        await self.verify(None, False)
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 1)
        self.assertTrue((await self.request("detail", id="yiqikan.break"))["enabled"])

    async def test_themes_share_events_with_bars_but_not_activation_or_permissions(self):
        themes = await self.request("list", category="theme")
        self.assertEqual({r["name"] for r in themes["items"]}, {"夜航", "抹茶", "樱粉", "墨白"})
        self.assertEqual((await self.request("list", category="theme", query="夜航"))["total"], 1)
        night = await self.install(NIGHT)
        await self.verify(None, theme=night)
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 3)
        hunter = await self.install(HUNTER)
        await self.verify(hunter, theme=night)
        green = await self.install(MATCHA)
        await self.verify(hunter, theme=green)
        self.assertFalse((await self.request("detail", id=NIGHT))["enabled"])
        self.bridge.snapshot()["appearance"]["theme"].clear()
        await self.verify(hunter, False, theme=green)
        self.restart()
        await self.bridge._market().request("_startup", {})
        await self.verify(hunter, theme=green)
        custom = dict(green, hue=0, vivid=0, wash=0)
        await self.request("settings", id=MATCHA, settings=custom)
        await self.verify(hunter, theme=custom)
        await self.request("toggle", id=HUNTER, enabled=False)
        await self.verify(None, theme=custom)
        await self.request("toggle", id=HUNTER, enabled=True)
        await self.verify(hunter, theme=custom)
        await self.request("permissions", id=MATCHA, grants=[])
        await self.verify(hunter)
        with self.assertRaises(BridgeError):
            await self.request("toggle", id=MATCHA, enabled=True)
        await self.request("uninstall", id=MATCHA)
        # Even an inactive theme must be protected from older readers.
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 3)
        await self.request("uninstall", id=NIGHT)
        await self.verify(hunter, False)
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 2)
        await self.request("uninstall", id=HUNTER)
        await self.verify(None)
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 1)

    async def test_local_theme_update_and_storage_failure(self):
        pid = "studio.ocean"
        obj = dict(PACKAGES[NIGHT]["1.0.0"], id=pid, author="Studio")
        slant = await self.install(SLANT)
        await self.verify(slant)
        theme = await self.install(pid, obj)
        await self.verify(slant, theme=theme)
        custom = dict(theme, wash=.25)
        await self.request("settings", id=pid, settings=custom)
        await self.verify(slant, theme=custom)
        with self.assertRaises(BridgeError):
            await self.request("settings", id=pid, settings=dict(custom, base="360"))
        await self.verify(slant, False, theme=custom)
        update = dict(obj, version="1.0.1", defaults=dict(theme, hue=15, wash=.1))
        await self.install(pid, update, "update")
        await self.verify(slant, theme=dict(custom, hue=15))
        await self.request("rollback", id=pid)
        await self.verify(slant, theme=custom)
        with patch.object(s, "read_file", side_effect=PermissionError):
            await self.bridge.market.request("_startup", {})
            await self.verify(None)
        await self.bridge.market.request("_startup", {})
        await self.verify(slant, theme=custom)
        await self.request("uninstall", id=pid)
        await self.verify(slant)

    async def test_local_update_rollback_and_bad_save(self):
        pid = "studio.custom"
        obj = dict(SKIN, id=pid, author="Studio")
        settings = await self.install(pid, obj)
        await self.verify(settings)
        custom = dict(settings, height=6, trail=0)
        await self.request("settings", id=pid, settings=custom)
        await self.verify(custom)
        with self.assertRaises(BridgeError):
            await self.request("settings", id=pid, settings=dict(custom, height=100))
        await self.verify(custom, False)
        new = dict(obj, version="1.0.1", defaults=dict(settings, mine=224, trail=.25))
        await self.install(pid, new, "update")
        await self.verify(dict(custom, mine=224))
        await self.request("rollback", id=pid)
        await self.verify(custom)
        self.bridge.market.service.local.path.write_bytes(b"bad")
        self.assertTrue((await self.request("list"))["damaged"])
        await self.verify(None)

    async def test_only_desktop_can_install_and_events_use_plugins_subscription(self):
        with self.assertRaises(BridgeError):
            await self.bridge.command("market.install", {}, "entry:browser")
        self.session.topics = {"playback"}
        await self.install(SLANT)
        self.assertFalse(self.events)
        self.session.topics = {"plugins"}
        await self.request("toggle", id=SLANT, enabled=False)
        await self.verify(None)

    async def test_unreadable_permissions_and_external_uninstall_restore_defaults(self):
        skin = await self.install(HUNTER)
        await self.verify(skin)
        runtime = self.bridge.market
        with patch.object(s, "read_file", side_effect=PermissionError):
            await runtime.request("_startup", {})
            await self.verify(None)
            self.assertEqual(runtime.issue, "STORAGE_ERROR")
        await runtime.request("_startup", {})
        await self.verify(skin)
        Market(self.root).dispatch("uninstall", {"id": HUNTER})
        await runtime.request("_startup", {})
        await self.verify(None)


if __name__ == "__main__":
    unittest.main()
