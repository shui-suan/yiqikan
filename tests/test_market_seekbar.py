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
MARQUEE = "yiqikan.marquee"
WHISPER = "yiqikan.whisper"
WILDS = "yiqikan.wilds"
TIDE = "yiqikan.tide"
SLANT = "yiqikan.slant"
NIGHT = "yiqikan.night"
VELVET = "yiqikan.velvet"
MATCHA = "yiqikan.matcha"
INDEX = (ROOT / "market/index.v3.json").read_bytes()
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

    def check_bar(self, obj, bounds):
        self.assertEqual(obj["permissions"], ["ui.seekbar"])
        self.assertEqual(s.LIMITS[obj["kind"]], bounds)
        for key, (lo, hi) in bounds.items():
            for value in (lo, hi):
                s.manifest(dict(obj, defaults=dict(obj["defaults"], **{key: value})))
            for value in (lo - .01, hi + .01, False, None, "red", float("inf")):
                with self.subTest(key=key, value=value), self.assertRaises(BridgeError):
                    s.manifest(dict(obj, defaults=dict(obj["defaults"], **{key: value})))
            with self.assertRaises(BridgeError):
                s.manifest(dict(obj, defaults={k: v for k, v in obj["defaults"].items() if k != key}))
        for edit in (dict(permissions=[]), dict(permissions=["ui.seekbar", "playback.clock"]),
                     dict(defaults=dict(obj["defaults"], css="color: red")), dict(script="x.js")):
            with self.assertRaises(BridgeError):
                s.manifest(dict(obj, **edit))

    def test_parameters_require_the_exact_fields_and_permission(self):
        self.check_bar(SKIN, dict(hue=(0, 360), mine=(0, 360), tint=(0, 1),
                                  height=(4, 10), slant=(0, 45), trail=(0, 1.5)))

    def test_wavebar_is_a_separate_bounded_language(self):
        wilds = PACKAGES[WILDS]["1.0.0"]
        self.assertEqual(wilds["kind"], "wavebar")
        self.assertEqual(wilds["defaults"], dict(hue=146, mine=48, tint=1, sway=.95,
                                                speed=1, tangle=.6, trail=1))
        self.check_bar(wilds, dict(hue=(0, 360), mine=(0, 360), tint=(0, 1), sway=(0, 1),
                                   speed=(.2, 2.5), tangle=(0, 1), trail=(0, 1.5)))
        for obj, kind in ((wilds, "seekbar"), (SKIN, "wavebar")):
            with self.assertRaises(BridgeError):
                s.manifest(dict(obj, kind=kind))

    def test_reading_catalog_without_wave_support_preserves_old_kinds(self):
        known = {k: v for k, v in s.PERMISSIONS.items() if k != "wavebar"}
        with patch.object(s, "PERMISSIONS", known):
            old = s.parse_index(INDEX, skip_unknown=True)
            self.assertEqual(old, {k: v for k, v in PACKAGES.items() if k not in (WILDS, TIDE)})

    def test_declarative_releases_match_across_compatible_feeds(self):
        v1 = s.parse_index(OLD_INDEX)
        v2 = s.parse_index((ROOT / "market/index.v2.json").read_bytes())
        self.assertEqual(v1[WHISPER], PACKAGES[WHISPER])
        self.assertNotIn(MARQUEE, v1)
        for pid, kind, permission in ((VELVET, "theme", "ui.theme"), (TIDE, "wavebar", "ui.seekbar"),
                                      (MARQUEE, "seekbar", "ui.seekbar"), (WHISPER, "danmaku", "danmaku.style")):
            with self.subTest(pid=pid):
                package = s.package((ROOT / "market/packages" / pid / "1.0.0.yqk.json").read_bytes())
                self.assertEqual(package, PACKAGES[pid]["1.0.0"])
                self.assertEqual(v2[pid], PACKAGES[pid])
                self.assertEqual(package["kind"], kind)
                self.assertEqual(package["permissions"], [permission])
                self.assertTrue(s.compatible(package))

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

    async def verify(self, expected, changed=True, *, theme=None, wavebar=None):
        payload = {"seekbar": expected, "wavebar": wavebar, "theme": theme}
        emitted = [ev["payload"] for ev in self.events if ev["type"] == "appearance.updated"]
        self.assertEqual(emitted, [payload] if changed else [])
        hello = await self.bridge.command("hello", {}, "entry:desktop")
        self.assertEqual(hello["snapshot"]["appearance"], payload)
        self.events.clear()

    async def test_new_session_and_one_effect_at_a_time(self):
        await self.verify(None, False)
        self.assertIsNone(self.bridge.market)
        found = await self.request("list", category="seekbar")
        self.assertEqual({row["id"] for row in found["items"]}, {SLANT, HUNTER, WILDS, TIDE, MARQUEE})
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

    async def test_whisper_and_marquee_switch_and_revoke_independently_at_minimum_format(self):
        whisper = await self.install(WHISPER)
        self.assertEqual(whisper, dict(size=34, duration=12, area=.22, opacity=.56))
        self.assertEqual(self.bridge.market.style, whisper)
        store = self.bridge.market.service.local
        self.assertEqual(store.load()[0]["schema"], 1)
        marquee = await self.install(MARQUEE)
        self.assertEqual(marquee, dict(hue=44, mine=192, tint=1, height=6, slant=0, trail=.25))
        await self.verify(marquee)
        self.assertEqual(store.load()[0]["schema"], 2)

        other = await self.install("yiqikan.danmaku")
        self.assertEqual(self.bridge.market.style, other)
        self.assertFalse((await self.request("detail", id=WHISPER))["enabled"])
        await self.verify(marquee, False)
        await self.request("toggle", id=WHISPER, enabled=True)
        hunter = await self.install(HUNTER)
        await self.verify(hunter)
        self.assertFalse((await self.request("detail", id=MARQUEE))["enabled"])
        self.assertEqual(self.bridge.market.style, whisper)
        await self.request("toggle", id=MARQUEE, enabled=True)
        await self.verify(marquee)

        await self.request("permissions", id=WHISPER, grants=[])
        self.assertIsNone(self.bridge.market.style)
        await self.verify(marquee, False)
        await self.request("permissions", id=MARQUEE, grants=[])
        await self.verify(None)
        for pid in (WHISPER, MARQUEE):
            with self.assertRaises(BridgeError) as denied:
                await self.request("toggle", id=pid, enabled=True)
            self.assertEqual(denied.exception.code, "PERMISSION_REQUIRED")
        await self.request("uninstall", id=HUNTER)
        self.assertEqual(store.load()[0]["schema"], 2)
        await self.request("uninstall", id=MARQUEE)
        self.assertEqual(store.load()[0]["schema"], 1)

    async def test_wavebar_switch_restart_revoke_and_downgrade(self):
        single = await self.request("list", category="wavebar")
        self.assertEqual([r["id"] for r in single["items"]], [TIDE, WILDS])
        night = await self.install(NIGHT)
        await self.verify(None, theme=night)
        hunter = await self.install(HUNTER)
        await self.verify(hunter, theme=night)
        self.assertEqual((await self.request("detail", id=WILDS))["active_other"], SKIN["name"])
        wave = await self.install(WILDS)
        await self.verify(None, wavebar=wave, theme=night)
        self.assertEqual((await self.request("detail", id=HUNTER))["active_other"], "荒野血条")
        current = await self.request("list", category="seekbar", filter="enabled")
        self.assertEqual([r["id"] for r in current["items"]], [WILDS])
        self.bridge.snapshot()["appearance"]["wavebar"].clear()
        with self.assertRaises(BridgeError):
            await self.request("settings", id=WILDS, settings=dict(wave, speed=0))
        await self.verify(None, False, wavebar=wave, theme=night)
        custom = dict(wave, speed=2.5, tangle=0, trail=0)
        await self.request("settings", id=WILDS, settings=custom)
        await self.verify(None, wavebar=custom, theme=night)
        self.restart()
        await self.bridge._market().request("_startup", {})
        await self.verify(None, wavebar=custom, theme=night)
        await self.request("toggle", id=HUNTER, enabled=True)
        await self.verify(hunter, theme=night)
        await self.request("permissions", id=WILDS, grants=[])
        with self.assertRaises(BridgeError):
            await self.request("toggle", id=WILDS, enabled=True)
        await self.verify(hunter, False, theme=night)
        store = self.bridge.market.service.local
        self.assertEqual(store.load()[0]["schema"], 4)
        before = store.path.read_bytes()
        with patch("yqk.market.state.LATEST_FORMAT", 3):
            self.assertEqual(store.load()[1], "NEWER_FORMAT")
            with self.assertRaises(BridgeError):
                store.transaction(lambda _: None, repair=True)
        self.assertEqual(store.path.read_bytes(), before)
        await self.request("uninstall", id=WILDS)
        self.assertEqual(store.load()[0]["schema"], 3)
        await self.verify(hunter, False, theme=night)

    async def test_tide_replaces_wilds_without_resetting_velvet_or_upgrading_storage(self):
        theme = await self.install(VELVET)
        self.assertEqual(theme, dict(hue=84, vivid=.78, base=297, wash=1))
        await self.verify(None, theme=theme)
        wilds = await self.install(WILDS)
        await self.verify(None, theme=theme, wavebar=wilds)
        tide = await self.install(TIDE)
        self.assertEqual(tide, dict(hue=190, mine=32, tint=1, sway=.68, speed=.5, tangle=0, trail=.6))
        await self.verify(None, theme=theme, wavebar=tide)
        self.assertFalse((await self.request("detail", id=WILDS))["enabled"])
        self.assertEqual(self.bridge.market.service.local.load()[0]["schema"], 4)
        self.restart()
        await self.bridge._market().request("_startup", {})
        await self.verify(None, theme=theme, wavebar=tide)
        await self.request("toggle", id=WILDS, enabled=True)
        await self.verify(None, theme=theme, wavebar=wilds)
        await self.request("toggle", id=VELVET, enabled=False)
        await self.verify(None, wavebar=wilds)

    async def test_conflicting_enabled_bars_in_storage_are_isolated(self):
        hunter = await self.install(HUNTER)
        await self.verify(hunter)
        self.assertTrue(await self.install(WILDS))
        await self.verify(None, wavebar=PACKAGES[WILDS]["1.0.0"]["defaults"])
        store = self.bridge.market.service.local
        data = json.loads(store.path.read_bytes())
        data["installed"][HUNTER]["enabled"] = True
        data["installed"] = {k: data["installed"][k] for k in (HUNTER, WILDS)}
        raw = s.encode(data)
        store.path.write_bytes(raw)
        self.assertEqual((await self.request("list"))["issue"], "DAMAGED")
        await self.verify(hunter)
        self.assertEqual(store.path.read_bytes(), raw)

    async def test_themes_share_events_with_bars_but_not_activation_or_permissions(self):
        themes = await self.request("list", category="theme")
        self.assertEqual({r["name"] for r in themes["items"]},
                         {"夜航", "抹茶", "樱粉", "墨白", "暮金剧院", "暖橘复古客厅", "午夜蓝调胶片"})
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

    async def test_desktop_only_activation_regrants_and_switches_without_intermediate_state(self):
        skin = await self.install(HUNTER, action="activate")
        await self.verify(skin)
        await self.request("permissions", id=HUNTER, grants=[])
        await self.verify(None)
        await self.verify(await self.install(SLANT))
        info = await self.request("detail", id=HUNTER)
        consent = dict(id=HUNTER, version=info["manifest"]["version"],
                       grants=info["manifest"]["permissions"], sha256=info["sha256"], revision=info["revision"])
        with self.assertRaises(BridgeError):
            await self.bridge.command("market.activate", consent, "entry:browser")
        self.assertFalse(self.events)
        activated = await self.request("activate", **consent)
        self.assertFalse(activated["added"])
        self.assertEqual(activated["revision"], info["revision"] + 1)
        await self.verify(skin)
        self.restart()
        await self.bridge._market().request("_startup", {})
        await self.verify(skin)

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
