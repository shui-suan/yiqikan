"""Declarative package format, lifecycle, local privacy and runtime isolation."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.common import BridgeError, MAX_LINE
from yqk.control import frame
from yqk.market import schema as s
from yqk.market.catalog import INDEX_URL, download
from yqk.market.runtime import Runtime, WatchClock
from yqk.market.service import Market
from yqk.market.state import LATEST_FORMAT, active
from yqk.plugin import PluginContext

REST = "yiqikan.break"
STYLE = "yiqikan.danmaku"
THEMES = ("yiqikan.night", "yiqikan.matcha", "yiqikan.sakura", "yiqikan.ink", "yiqikan.velvet")
# Listed on their own, outside the grouped theme card.
LATER_THEMES = {"yiqikan.amber-lounge", "yiqikan.midnight-jazz"}
INDEX = (ROOT / "market/index.v3.json").read_bytes()
CATALOG = s.parse_index(INDEX)


def custom(pid="movie.break", version="1.0.0", **kw):
    obj = dict(CATALOG[REST]["1.0.0"], id=pid, version=version)
    return dict(obj, **kw)


def as_file(obj):
    return json.dumps(obj, ensure_ascii=False)


def reviewed(info, **extra):
    item = info["manifest"]
    return dict(id=item["id"], version=item["version"], grants=item["permissions"],
                sha256=info["sha256"], revision=info["revision"], **extra)


class SchemaTests(unittest.TestCase):
    def test_generator_deterministic(self):
        packages = [s.package(p.read_bytes()) for p in
                    sorted((ROOT / "market/packages").rglob("*.json"), reverse=True)]
        self.assertEqual(s.build_index(packages), INDEX.replace(b"\r\n", b"\n"))
        for template in (ROOT / "market/templates").glob("*.json"):
            s.require_compatible(s.package(template.read_bytes()))

    def test_non_demonstrated_code_or_privilege_rejected(self):
        for change in (dict(script="anything.py"), dict(id="../history"), dict(id="builtin"),
                       dict(version="-1.0.0"), dict(schema=True), dict(name="a\u202eb"), dict(author="<tag>"),
                       dict(description="\ud800"), dict(kind=[]), dict(changes=" " * 15),
                       dict(api={"min": 1.0, "max": 1}), dict(permissions=["network"]),
                       dict(permissions=[[]]), dict(permissions=["ui.notice", "ui.notice"]),
                       dict(defaults={"minutes": True}), dict(defaults={"minutes": 180.1}),
                       dict(defaults={"minutes": float("nan")}), dict(defaults={"minutes": 12, "target": "x"})):
            with self.subTest(change=change), self.assertRaises(BridgeError):
                s.manifest(custom(**change))

    def test_bad_encodings_duplicate_or_huge(self):
        tricky = {"text": '[{]"\\' * 40}
        self.assertEqual(s.loads(as_file(tricky)), tricky)
        for raw in (b"", b"\x80", None, '{"id":"a","id":"b"}', b" " * 8193,
                    '["x",Infinity]', "[" * 1600 + "0" + "]" * 1600):
            with self.subTest(raw=str(raw)[:40]), self.assertRaises(BridgeError):
                s.loads(raw)

    def test_structural_scan_ignores_escaped_json_text_but_counts_adjacent_arrays(self):
        for count in (0, 1, 2, 3, 16, 63):
            value = "汉字" + "\\" * count + '"{' * 30 + "\\" * count
            data = as_file(value)
            self.assertEqual(s.loads(data), value)
            self.assertTrue(s.loads("[" * 12 + data + "]" * 12))
            with self.assertRaises(BridgeError) as exc:
                s.loads("[" * 13 + data + "]" * 13)
            self.assertIn("层级", exc.exception.message)
            with self.assertRaises(BridgeError):
                s.loads('{"name":' + data + ',"name":"two"}')

    def test_index_fails_closed(self):
        for items in ([custom(), custom()], [custom(), custom(version="2.0.0", author="changed")],
                      [custom(version="0.1.0-rc.1")], []):
            with self.assertRaises(BridgeError):
                s.build_index(items)
        with self.assertRaises(BridgeError):
            s.parse_index(INDEX.replace(b"1.0.0", b"1.0.1"))

    def test_future_parameter_changes_only_skip_unreadable_feed_versions(self):
        future = custom(version="2.0.0", api=dict(min=2, max=2), defaults={"seconds": 15})
        row = dict(manifest=future, sha256=s.digest(future))
        known = custom(version="1.1.0", api=dict(min=2, max=2))
        feed = [s.release(custom()), row, s.release(known)]
        self.assertEqual(set(s.catalog(feed, skip_unknown=True)["movie.break"]), {"1.0.0", "1.1.0"})
        with self.assertRaises(BridgeError):
            s.catalog(feed)
        with self.assertRaises(BridgeError):
            s.check_release(row)
        with self.assertRaises(BridgeError):
            s.package(as_file(future))
        for change in (dict(api=dict(min=1, max=2)), dict(author="conflict"),
                       dict(version="1.0.0"), dict(permissions="bad")):
            obj = dict(future, **change)
            with self.subTest(change=change), self.assertRaises(BridgeError):
                s.catalog([feed[0], dict(manifest=obj, sha256=s.digest(obj))], skip_unknown=True)
        with self.assertRaises(BridgeError):
            s.catalog([feed[0], dict(row, sha256="0" * 64)], skip_unknown=True)
        with self.assertRaises(BridgeError):
            s.catalog([row], skip_unknown=True)

    def test_network_is_fixed_and_bounded(self):
        from email.message import Message
        response = Mock(status=200)
        response.headers = Message()
        response.geturl.return_value = INDEX_URL
        cm = Mock()
        cm.__enter__ = Mock(return_value=response)
        cm.__exit__ = Mock(return_value=False)
        with patch("urllib.request.build_opener") as opener:
            op = opener.return_value.open
            op.return_value = cm
            response.read1.side_effect = [INDEX, b""]
            self.assertEqual(download(), INDEX)
            req = op.call_args.args[0]
            self.assertEqual(req.full_url, INDEX_URL)
            self.assertIsNone(req.data)
            self.assertEqual({k.lower() for k, _ in req.header_items()}, {"accept", "user-agent"})
            response.read1.side_effect = None
            response.read1.return_value = b"1" * 32768
            with self.assertRaises(BridgeError):
                download()
            response.geturl.return_value = "https://invalid.example/feed"
            with self.assertRaises(BridgeError):
                download()

    def test_facets_versions_and_bounds(self):
        self.assertGreater(s.version("1.10.2"), s.version("1.9.11"))
        for value in (0, 1.1, False, "0.5"):
            with self.assertRaises(BridgeError):
                s.settings("danmaku", dict(CATALOG[STYLE]["1.0.0"]["defaults"], area=value))


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.market = Market(self.root)

    def cmd(self, action, **kwargs):
        return self.market.dispatch(action, kwargs)[0]

    def install(self, pid=REST, ver="1.1.0", action="install", package=None):
        kw = {"id": pid, "version": ver}
        if package:
            info = self.cmd("inspect", package=package)
            kw["package"] = package
        else:
            info = self.cmd("detail", **kw)
        return self.cmd(action, grants=info["manifest"]["permissions"], sha256=info["sha256"], **kw)

    def enabled(self):
        return active(self.market.local.load()[0])

    def test_activate_switches_slot_and_recovers_grants_in_one_write(self):
        self.assertTrue(self.cmd("list")["can_activate"])
        self.install(THEMES[0], "1.0.0")
        pid = THEMES[1]
        info = self.cmd("detail", id=pid)
        self.assertTrue(info["can_activate"])
        result = self.cmd("activate", **reviewed(info))
        self.assertEqual(result, dict(id=pid, enabled=True, added=True, revision=2))
        self.assertFalse(self.cmd("detail", id=THEMES[0])["enabled"])
        values = dict(info["settings"], hue=77)
        self.cmd("configure", id=pid, revision=2, settings=values, grants=[])
        self.cmd("toggle", id=THEMES[0], enabled=True)
        pending = reviewed(self.cmd("detail", id=pid))
        self.assertEqual(self.cmd("activate", **pending),
                         dict(id=pid, enabled=True, added=False, revision=5))
        self.assertEqual(self.enabled()["theme"], values)
        self.assertFalse(self.cmd("detail", id=THEMES[0])["enabled"])

    def test_activate_rechecks_consent_and_prevents_implicit_upgrade(self):
        self.install(REST, "1.0.0")
        self.cmd("permissions", id=REST, grants=[])
        before = self.market.local.path.read_bytes()
        pending = reviewed(self.cmd("detail", id=REST))
        for changes in (dict(grants=[]), dict(grants=["playback.clock"]),
                        dict(grants=["ui.notice"] * 2), dict(grants=["admin"]), dict(revision=None),
                        dict(revision=True), dict(revision=1), dict(sha256="0" * 64), dict(url="x"),
                        dict(package=as_file(custom())), dict(enabled=False),
                        reviewed(self.cmd("detail", id=REST, version="1.1.0"))):
            with self.subTest(changes=changes), self.assertRaises(BridgeError):
                self.cmd("activate", **dict(pending, **changes))
        for field in pending:
            with self.subTest(field=field), self.assertRaises(BridgeError):
                self.cmd("activate", **{k: v for k, v in pending.items() if k != field})
        self.assertEqual(self.market.local.path.read_bytes(), before)
        self.cmd("activate", **pending)
        self.assertEqual(self.cmd("detail", id=REST)["installed"], "1.0.0")
        with self.assertRaises(BridgeError) as exc:
            self.cmd("activate", **pending)
        self.assertEqual(exc.exception.code, "STALE")

    def test_activate_offline_requires_exact_review_and_preserves_previous(self):
        initial = custom()
        local = as_file(initial)
        info = self.cmd("inspect", package=local)
        self.assertTrue(info["can_activate"])
        payload = reviewed(info, package=local)
        with self.assertRaises(BridgeError):
            self.cmd("activate", **dict(payload, package=as_file(dict(initial, name="changed"))))
        self.assertFalse(self.market.local.path.exists())
        self.cmd("activate", **payload)
        self.cmd("permissions", id=initial["id"], grants=[])
        updated = as_file(dict(initial, version="1.1.0"))
        self.install(initial["id"], "1.1.0", "update", updated)
        latest = reviewed(self.cmd("inspect", package=updated), package=updated)
        with self.assertRaises(BridgeError):
            self.cmd("activate", **dict(latest, package=local))
        self.assertFalse(self.cmd("activate", **latest)["added"])
        self.cmd("rollback", id=initial["id"])
        self.assertEqual(self.cmd("detail", id=initial["id"])["installed"], initial["version"])

    def test_list_settings_are_opt_in_and_match_detail(self):
        for invalid in (1, 0, "yes", None, {}, []):
            with self.assertRaises(BridgeError):
                self.cmd("list", settings=invalid)
        self.install(THEMES[0], "1.0.0")
        chosen = dict(self.cmd("detail", id=THEMES[0])["settings"], hue=42)
        self.cmd("settings", id=THEMES[0], settings=chosen)
        self.cmd("toggle", id=THEMES[0], enabled=False)
        local = custom(defaults={"minutes": 13})
        self.install(local["id"], local["version"], package=as_file(local))
        seen = {}
        for offset in range(0, len(CATALOG) + 1, self.cmd("list")["page_size"]):
            page = self.cmd("list", settings=True, thumbnails=True, offset=offset)
            self.assertLess(len(frame(page)), MAX_LINE - 1024)
            for item in page["items"]:
                self.assertEqual(item["settings"], self.cmd("detail", id=item["id"])["settings"])
                seen[item["id"]] = item["settings"]
                self.assertNotIn("png", item)
        self.assertEqual(seen[THEMES[0]], chosen)
        self.assertEqual(seen[local["id"]], {"minutes": 13})
        self.assertEqual(len(seen), len(CATALOG) + 1)
        for flag in ({}, {"settings": False}):
            self.assertNotIn("settings", as_file(self.cmd("list", **flag)))
        rows = self.cmd("list", category="theme", group_themes=True, settings=True)["items"]
        card, = [row for row in rows if "presets" in row]
        self.assertEqual(card["settings"], chosen)
        self.assertEqual(card["presets"][0]["settings"], chosen)
        seen[THEMES[1]].clear()
        fresh = self.cmd("list", settings=True, query=THEMES[1])
        self.assertEqual(fresh["items"][0]["settings"], self.cmd("detail", id=THEMES[1])["settings"])

    def test_sections_and_slots_track_global_state_across_filters(self):
        self.assertEqual(s.PLACEMENT.keys(), s.PERMISSIONS.keys())
        for key in ("section", "slot", "activation"):
            with self.assertRaises(BridgeError):
                self.cmd("inspect", package=as_file(custom(**{key: "avatars"})))
        for bad in ([], "avatar", 0, None):
            with self.assertRaises(BridgeError):
                self.cmd("list", section=bad)
        self.install(ver="1.0.0")
        for name in ("night", "hunter", "wilds", "conductor", "toffee"):
            self.install("yiqikan." + name, "1.0.0")
        full = self.cmd("list")
        self.assertEqual(full["total"], len(CATALOG))
        self.assertEqual(full["sections"]["features"], dict(total=1, installed=1, enabled=1, updates=1))
        self.assertEqual(full["sections"]["avatars"], dict(total=15, installed=2, enabled=2, updates=0))
        self.assertEqual(full["sections"]["appearance"], dict(total=22, installed=3, enabled=2, updates=0))
        self.assertEqual(set(full["slots"]), {"theme", "break", "seekbar"})
        self.assertEqual(full["slots"]["seekbar"]["id"], "yiqikan.wilds")
        self.assertEqual(full["slots"]["seekbar"]["name"], full["active"]["wavebar"])
        self.assertEqual(full["capacity"]["plugins"]["used"], 4)
        self.assertEqual(full["capacity"]["avatars"]["used"], 2)
        self.assertEqual(self.cmd("list", section="appearance", group_themes=True)["total"], 18)
        bars = self.cmd("list", section="appearance", category="seekbar")
        self.assertEqual(bars["total"], 5)
        self.assertTrue(all((x["slot"], x["activation"]) == ("seekbar", "slot") for x in bars["items"]))
        subset = self.cmd("list", section="avatars", query="no-match", offset=12)
        self.assertEqual(subset["items"], [])
        for field in ("slots", "sections", "capacity", "active", "updates"):
            self.assertEqual(subset[field], full[field])
        info = self.cmd("detail", id="yiqikan.toffee")
        self.assertEqual(info["activation"], "collection")
        self.assertIsNone(info["slot"])
        self.assertIsNone(info["active_other"])
        self.cmd("toggle", id="yiqikan.hunter", enabled=True)
        self.cmd("toggle", id="yiqikan.toffee", enabled=False)
        after = self.cmd("list", section="avatars", filter="enabled")
        self.assertEqual(after["slots"]["seekbar"]["id"], "yiqikan.hunter")
        self.assertEqual([r["id"] for r in after["items"]], ["yiqikan.conductor"])
        self.assertNotIn('"png"', as_file(after))

    def test_warm_cinema_collection_from_search_to_reopened_wardrobe(self):
        page = self.cmd("list", section="avatars", thumbnails=True, query="暖光四小只")
        self.assertCountEqual([item["name"] for item in page["items"]], ["团子", "绒球", "枫糖", "蜜熊"])
        self.assertLess(len(frame(page)), MAX_LINE - 1024)
        expected = {}
        for item in page["items"]:
            self.assertNotIn("png", item)
            self.assertTrue(item["thumbnail"])
            pid, version = item["id"], item["version"]
            self.install(pid, version)
            expected[pid] = CATALOG[pid][version]["png"]
        self.market = Market(self.root)
        outfits = self.cmd("avatars")["items"]
        self.assertCountEqual([item["id"] for item in outfits], expected.keys())
        for pid, png in expected.items():
            self.assertEqual(self.cmd("avatar", id=pid)["png"], png)

    def test_separate_capacity_old_reader_guard_and_downgrade(self):
        def add(obj):
            self.install(obj["id"], obj["version"], package=as_file(obj))

        def check_limit(obj):
            before = path.read_bytes()
            with self.assertRaises(BridgeError) as exc:
                add(obj)
            self.assertEqual(exc.exception.code, "LIMIT")
            self.assertEqual(path.read_bytes(), before)

        path = self.market.local.path
        coat = CATALOG["yiqikan.conductor"]["1.0.0"]
        for n in range(s.MAX_INSTALLED):
            add(custom("custom.timer%d" % n))
        check_limit(custom("custom.extra"))
        self.assertEqual(self.market.local.load()[0]["schema"], 1)
        add(dict(coat, id="custom.coat"))
        previous = path.read_bytes()
        self.assertEqual(json.loads(previous)["schema"], 6)
        with patch("yqk.market.state.LATEST_FORMAT", 5):
            self.assertEqual(self.cmd("list")["issue"], "NEWER_FORMAT")
            with self.assertRaises(BridgeError) as exc:
                self.cmd("repair", confirm=True)
            self.assertEqual(exc.exception.code, "NEWER_FORMAT")
            self.assertEqual(path.read_bytes(), previous)
        self.cmd("uninstall", id="custom.timer0")
        self.assertEqual(self.market.local.load()[0]["schema"], 5)
        add(custom("custom.timer0"))
        for n in range(1, s.MAX_AVATARS):
            add(dict(coat, id="custom.coat%d" % n))
        check_limit(dict(coat, id="custom.extra"))
        check_limit(custom("custom.extra"))
        page = self.cmd("list", section="avatars", filter="installed", offset=12)
        self.assertEqual(page["installed"], s.MAX_AVATARS + s.MAX_INSTALLED)
        self.assertEqual(page["total"], s.MAX_AVATARS)
        self.assertEqual(len(page["items"]), page["page_size"])
        self.assertIsNone(page["issue"])
        for pool in page["capacity"].values():
            self.assertEqual(pool["used"], pool["limit"])
        self.assertLess(len(frame(page)), MAX_LINE - 500)
        self.assertLess(len(frame(self.cmd("avatars"))), MAX_LINE - 500)
        self.assertLess(path.stat().st_size, s.MAX_STATE)

    def test_save_settings_and_revocation_together(self):
        self.install()
        before = self.cmd("detail", id=REST)
        self.assertFalse(self.cmd("list", filter="installed")["items"][0]["needs_grant"])
        self.cmd("configure", id=REST, revision=before["revision"], settings={"minutes": 88},
                 grants=["ui.notice"])
        after = self.cmd("detail", id=REST)
        self.assertEqual(after["revision"], before["revision"] + 1)
        self.assertEqual(after["settings"], {"minutes": 88})
        self.assertEqual(after["grants"], ["ui.notice"])
        self.assertFalse(self.enabled())
        self.assertTrue(self.cmd("list", filter="installed")["items"][0]["needs_grant"])
        with self.assertRaises(BridgeError) as stale:
            self.cmd("configure", id=REST, revision=before["revision"], settings={"minutes": 99},
                     grants=before["grants"])
        self.assertEqual(stale.exception.code, "STALE")
        self.assertEqual(self.cmd("detail", id=REST), after)

    def test_invalid_combined_edit_changes_nothing(self):
        self.install()
        before = self.cmd("detail", id=REST)
        for payload in ({"settings": {"minutes": 500}, "grants": []},
                        {"settings": {"minutes": 18}, "grants": ["unknown"]},
                        {"settings": {"minutes": 18}}, {"grants": []}):
            with self.assertRaises(BridgeError):
                self.cmd("configure", id=REST, revision=before["revision"], **payload)
            self.assertEqual(self.cmd("detail", id=REST), before)
        with self.assertRaises(BridgeError):
            self.cmd("configure", id=REST, settings={"minutes": 12}, grants=[])
        self.assertEqual(self.cmd("detail", id=REST), before)

    def test_offline_install_restart_revoke(self):
        obj = custom()
        with patch("yqk.market.catalog.download", side_effect=AssertionError("no automatic network")):
            self.install(obj["id"], obj["version"], package=as_file(obj))
            self.assertEqual(self.cmd("list", filter="enabled")["items"][0]["source"], "local")
            self.market = Market(self.root)
            self.assertEqual(self.enabled(), {"break": {"minutes": 30}})
            self.cmd("permissions", id=obj["id"], grants=["playback.clock"])
            self.assertEqual(self.enabled(), {})
            with self.assertRaises(BridgeError):
                self.cmd("toggle", id=obj["id"], enabled=True)
            self.cmd("permissions", id=obj["id"], grants=obj["permissions"])
            self.assertEqual(self.enabled(), {})
            self.cmd("toggle", id=obj["id"], enabled=True)
            self.cmd("uninstall", id=obj["id"])
            self.assertEqual(self.cmd("list", filter="installed")["total"], 0)
            self.assertNotIn(obj["id"], self.market.local.path.read_text(encoding="utf-8"))

    def test_no_implicit_grant_or_digest_drift(self):
        p = custom()
        for detail in (dict(grants=[]), dict(grants=p["permissions"] + ["network"]),
                       dict(sha256="f" * 64), dict(package=as_file(dict(p, author="Someone")))):
            args = dict(id=p["id"], version=p["version"], sha256=s.digest(p),
                        package=as_file(p), grants=p["permissions"])
            with self.assertRaises(BridgeError):
                self.cmd("install", **dict(args, **detail))
        self.assertFalse(self.market.local.path.exists())

    def test_upgrade_rollback_and_privilege(self):
        self.install(STYLE, "1.0.0")
        self.assertEqual(self.cmd("list", filter="updates")["items"][0]["id"], STYLE)
        self.cmd("settings", id=STYLE, settings=dict(self.enabled()["danmaku"], size=73))
        self.install(STYLE, action="update")
        self.assertEqual(self.enabled()["danmaku"]["size"], 73)
        self.assertEqual(self.enabled()["danmaku"]["area"], .4)
        self.cmd("permissions", id=STYLE, grants=[])
        self.cmd("rollback", id=STYLE)
        info = self.cmd("detail", id=STYLE)
        self.assertEqual(info["grants"], [])
        self.assertFalse(info["enabled"])
        self.assertEqual(info["installed"], "1.0.0")
        self.assertEqual(info["settings"]["area"], .5)
        self.assertEqual(info["settings"]["size"], 73)
        with self.assertRaises(BridgeError):
            self.cmd("rollback", id=STYLE)

    def test_local_upgrade_is_reversible(self):
        for ver, action in (("1.0.0", "install"), ("1.10.0", "update")):
            obj = custom(version=ver)
            self.install(obj["id"], ver, action, as_file(obj))
        self.assertEqual(self.cmd("detail", id=obj["id"])["previous"], "1.0.0")
        self.cmd("rollback", id=obj["id"])
        self.assertEqual(self.cmd("detail", id=obj["id"])["installed"], "1.0.0")

    def test_offline_preview_cannot_relabel_installed_or_rollback_package(self):
        one = custom()
        two = custom(version="1.1.0", defaults=dict(minutes=90))
        self.install(one["id"], one["version"], package=as_file(one))
        self.install(two["id"], two["version"], "update", as_file(two))
        for obj in (one, two):
            with self.subTest(version=obj["version"]):
                with self.assertRaises(BridgeError) as fail:
                    self.cmd("inspect", package=as_file(dict(obj, changes="different")))
                self.assertEqual(fail.exception.code, "CONFLICT")
                self.assertEqual(self.cmd("inspect", package=as_file(obj))["manifest"], obj)

    def test_offline_revision_selector_previews_effective_settings(self):
        one = custom()
        two = custom(version="1.1.0", defaults=dict(minutes=90))
        pid = one["id"]
        self.install(pid, one["version"], package=as_file(one))
        self.assertEqual(self.cmd("inspect", package=as_file(two))["settings"], {"minutes": 90})
        self.assertEqual(self.cmd("inspect", package=as_file(two))["installed_settings"], {"minutes": 30})
        self.cmd("settings", id=pid, settings={"minutes": 23})
        self.assertEqual(self.cmd("inspect", package=as_file(two))["settings"], {"minutes": 23})
        self.install(pid, two["version"], "update", as_file(two))
        self.cmd("settings", id=pid, settings={"minutes": 53})
        previous = self.cmd("detail", id=pid, version="1.0.0")
        self.assertEqual(previous["manifest"], one)
        self.assertEqual(previous["settings"], {"minutes": 23})
        self.assertEqual(previous["source"], "local")
        self.assertEqual([r["version"] for r in previous["releases"]], ["1.1.0", "1.0.0"])
        self.cmd("rollback", id=pid)
        self.assertEqual(self.cmd("detail", id=pid)["settings"], previous["settings"])

    def test_exclusivity_offline_and_search(self):
        self.install()
        self.install(STYLE)
        obj = custom()
        self.install(obj["id"], obj["version"], package=as_file(obj))
        self.assertFalse(self.cmd("detail", id=REST)["enabled"])
        self.assertEqual(self.cmd("list", query="弹幕", filter="enabled")["items"][0]["id"], STYLE)
        self.assertEqual(self.cmd("list", category="break")["total"], 2)
        self.assertEqual(self.cmd("list", query="MOVIE.", filter="installed")["total"], 1)
        self.assertEqual(self.cmd("list", filter="disabled")["total"], 1)
        self.cmd("toggle", id=REST, enabled=True)
        self.assertFalse(self.cmd("detail", id=obj["id"])["enabled"])
        self.assertEqual(self.cmd("list", filter="enabled")["total"], 2)

    def test_search_matches_multiple_fields_and_normalizes_only_for_search(self):
        item = custom(name="七日 · Ｔｅａ 计划", author="小满", description="观影中途歇一会")
        self.install(item["id"], item["version"], package=as_file(item))
        for query in ("小满   Tea", "ｍＯＶＩＥ．ｂｒｅａｋ　歇", "计划 tea"):
            found = self.cmd("list", query=query, filter="installed", category="break")
            self.assertEqual([r["name"] for r in found["items"]], [item["name"]])
        self.assertEqual(self.cmd("list", query="一起看  舒适")["items"][0]["id"], STYLE)
        self.assertEqual(self.cmd("list", query=" 一起看 计时 ")["items"][0]["id"], REST)
        self.assertEqual(self.cmd("list", query="一起看  舒适", category="break")["total"], 0)
        self.assertEqual(self.cmd("list", query="计划 未命中")["total"], 0)
        self.assertEqual(self.cmd("list", query="　 ")["total"], len(CATALOG) + 1)
        with self.assertRaises(BridgeError):
            self.cmd("list", query="a" * 129)

    def test_version_comparison_tracks_overrides_and_saved_rollback_values(self):
        self.assertIsNone(self.cmd("detail", id=STYLE)["installed_settings"])
        self.install(STYLE, "1.0.0")
        older = dict(CATALOG[STYLE]["1.0.0"]["defaults"], size=43)
        self.cmd("settings", id=STYLE, settings=older)
        comparison = self.cmd("detail", id=STYLE, version="1.1.0")
        self.assertEqual(comparison["installed_settings"], older)
        self.assertIsNone(comparison["previous_settings"])
        self.assertEqual(comparison["settings"]["size"], older["size"])
        self.assertNotEqual(comparison["settings"]["area"], older["area"])
        self.install(STYLE, "1.1.0", action="update")
        changed = dict(comparison["settings"], area=.8, size=41)
        self.cmd("settings", id=STYLE, settings=changed)
        review = self.cmd("detail", id=STYLE)
        self.assertEqual(review["installed_settings"], changed)
        self.assertEqual(review["previous_settings"], older)
        review["previous_settings"]["size"] = 1
        self.cmd("rollback", id=STYLE)
        after = self.cmd("detail", id=STYLE)
        self.assertEqual(after["installed_settings"], older)
        self.assertIsNone(after["previous_settings"])

    def test_bad_param_or_stale_request_never_changes_settings(self):
        rev = self.install()["revision"]
        self.cmd("toggle", id=REST, enabled=False, revision=rev)
        for action, kwargs in [("toggle", dict(enabled=True, revision=rev)),
                               ("toggle", dict(enabled=1)), ("permissions", dict(grants=["fs"])),
                               ("load_script", {}), ("settings", dict(settings={"minutes": .2}))]:
            with self.assertRaises(BridgeError):
                self.cmd(action, id=REST, **kwargs)
        self.assertFalse(self.cmd("detail", id=REST)["enabled"])

    def test_one_damaged_plugin_others_keep_working(self):
        self.install()
        self.install(STYLE)
        path = self.market.local.path
        data = json.loads(path.read_bytes())
        data["installed"][STYLE]["overrides"]["size"] = -1
        path.write_text(as_file(data), encoding="utf8")
        self.assertEqual(self.enabled(), {"break": {"minutes": 45}})
        self.assertTrue(self.cmd("list")["damaged"])
        with self.assertRaises(BridgeError):
            self.cmd("toggle", id=REST, enabled=False)
        original = path.read_bytes()
        self.cmd("repair", confirm=True)
        backup = next(path.parent.glob("*.bak"))
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.cmd("list", filter="enabled")["total"], 1)

    def test_future_schema_is_read_only_even_after_confirmed_repair(self):
        self.install()
        path = self.market.local.path
        future = as_file(dict(schema=LATEST_FORMAT + 1, installed={}, unknown="leave intact")).encode()
        path.write_bytes(future)
        page = self.cmd("list")
        self.assertTrue(page["damaged"])
        self.assertIn("新版", page["blocked"])
        with self.assertRaises(BridgeError) as failure:
            self.cmd("repair", confirm=True)
        self.assertEqual(failure.exception.code, "NEWER_FORMAT")
        self.assertEqual(path.read_bytes(), future)
        self.assertFalse(list(path.parent.glob("*.bak")))

    def test_io_error_does_not_offer_to_erase_installed_data(self):
        self.install()
        path = self.market.local.path
        previous = path.read_bytes()
        read = s.read_file

        def locked(p, limit):
            if p == path:
                raise PermissionError("private example folder")
            return read(p, limit)

        with patch.object(s, "read_file", locked):
            page = self.cmd("list")
            self.assertIn("重试", page["blocked"])
            self.assertNotIn("private example", as_file(page))
            with self.assertRaises(BridgeError) as failure:
                self.cmd("repair", confirm=True)
            self.assertEqual(failure.exception.code, "STORAGE_ERROR")
        self.assertEqual(path.read_bytes(), previous)
        self.assertFalse(list(path.parent.glob("*.bak")))
        self.assertEqual(self.cmd("list", filter="enabled")["total"], 1)

    def test_corrupt_save_and_interrupted_write(self):
        self.install()
        path = self.market.local.path
        with patch("yqk.queue_store.os.replace", side_effect=OSError("full")), self.assertRaises(OSError):
            self.cmd("uninstall", id=REST)
        self.assertTrue(self.cmd("detail", id=REST)["enabled"])
        path.write_bytes(b"!")
        self.assertTrue(self.cmd("list")["damaged"])
        self.assertEqual(self.enabled(), {})
        self.cmd("repair", confirm=True)
        self.assertFalse(self.cmd("list")["damaged"])

    def test_offline_install_when_embedded_index_missing(self):
        self.market = Market(self.root, self.root / "missing")
        self.assertTrue(self.cmd("list")["warnings"])
        self.install(package=as_file(CATALOG[REST]["1.1.0"]))
        self.assertEqual(self.cmd("list")["total"], 1)

    def test_compatibility_and_conflicting_local_id(self):
        obj = custom(api={"min": 2, "max": 3})
        self.assertFalse(self.cmd("inspect", package=as_file(obj))["compatible"])
        with self.assertRaises(BridgeError):
            self.install(obj["id"], obj["version"], package=as_file(obj))
        with self.assertRaises(BridgeError):
            self.cmd("inspect", package=as_file(custom(pid=REST, name="shadow")))

    def test_network_failure_and_immutable_offline_cache(self):
        good = s.build_index([custom()])
        with patch("yqk.market.catalog.download", return_value=good):
            self.cmd("refresh")
        self.assertEqual(self.cmd("list")["total"], len(CATALOG) + 1)
        for raw in (b"broken", s.build_index([custom(name="mutated")])):
            with patch("yqk.market.catalog.download", return_value=raw), self.assertRaises(BridgeError):
                self.cmd("refresh")
            self.assertEqual(self.market.catalog.cache.read_bytes(), good)

    def test_partial_or_older_feed_does_not_remove_last_good_versions(self):
        one = custom()
        two = custom(version="1.1.0")
        other = custom(pid="movie.pause")
        good = s.build_index([one, two, other])
        with patch("yqk.market.catalog.download", return_value=good):
            self.cmd("refresh")
        for subset in ([one, other], [two, other], [one, two]):
            # Valid JSON and digests, but missing a previously published record.
            with patch("yqk.market.catalog.download", return_value=s.build_index(subset)):
                with self.assertRaises(BridgeError):
                    self.cmd("refresh")
            self.assertEqual(self.market.catalog.cache.read_bytes(), good)
            self.assertEqual(self.cmd("detail", id=one["id"])["manifest"]["version"], "1.1.0")
        with patch("yqk.market.catalog.download", return_value=s.build_index([one, two, other, custom(version="1.2.0")])):
            self.cmd("refresh")
        self.assertEqual(self.cmd("detail", id=one["id"])["manifest"]["version"], "1.2.0")

    def test_repair_bad_cache_from_full_feed(self):
        good = s.build_index([custom()])
        cache = self.market.catalog.cache
        cache.parent.mkdir()
        cache.write_bytes(b"broken")
        with patch("yqk.market.catalog.download", return_value=good):
            self.cmd("refresh")
        self.assertEqual(cache.read_bytes(), good)
        self.assertFalse(self.cmd("list")["warnings"])

    def test_index_replacement_same_mtime_size_and_invalid_digest(self):
        cache = self.market.catalog.cache
        cache.parent.mkdir()
        first = s.build_index([custom(name="甲甲")])
        other = s.build_index([custom(name="乙乙")])
        self.assertEqual(len(first), len(other))
        cache.write_bytes(first)
        stamp = cache.stat().st_mtime_ns
        self.assertEqual(self.cmd("list", query="甲甲")["total"], 1)
        cache.write_bytes(other)
        os.utime(cache, ns=(stamp, stamp))
        self.assertEqual(self.cmd("list", query="乙乙")["total"], 1)
        cache.write_bytes(other.replace("乙乙".encode(), "丙丙".encode()))
        os.utime(cache, ns=(stamp, stamp))
        broken = self.cmd("list")
        self.assertEqual(broken["total"], len(CATALOG))
        self.assertTrue(broken["warnings"])
        cache.unlink()
        self.assertFalse(self.cmd("list")["warnings"])

    def test_dispatch_results_cannot_mutate_cached_manifests(self):
        detail = self.cmd("detail", id=REST)
        detail["manifest"]["defaults"]["minutes"] = -1
        detail["manifest"]["permissions"].clear()
        self.cmd("list")["items"][0]["permissions"].clear()
        self.assertTrue(self.cmd("list")["items"][0]["permissions"])
        self.install()
        self.assertEqual(self.enabled()["break"]["minutes"], 45)

    def test_only_identical_verified_reads_skip_work_and_never_share_mutable_grants(self):
        self.install()
        local = self.market.local
        with patch.object(s, "check_release", wraps=s.check_release) as validate:
            info, state = self.market.dispatch("detail", {"id": REST})
            self.assertTrue(validate.called)
            validate.reset_mock()
            state["installed"][REST]["grants"].clear()
            state["installed"][REST]["release"]["manifest"]["defaults"]["minutes"] = -1
            again, changed = self.market.dispatch("detail", {"id": REST})
            self.assertEqual(again, info)
            self.assertEqual(active(changed)["break"]["minutes"], 45)
            self.assertTrue(changed["installed"][REST]["grants"])
            validate.assert_not_called()
            self.market.release_cache()
            self.assertIsNone(local._verified)
            self.cmd("list")
            self.assertTrue(validate.called)
            validate.reset_mock()
            self.cmd("toggle", id=REST, enabled=False)
            self.assertGreaterEqual(validate.call_count, 2)  # before and after modification
            self.assertIsNone(local._verified)

    def test_recheck_same_size_revision_and_mtime_and_never_reuse_damaged_records(self):
        self.install()
        path = self.market.local.path
        length, stamp = path.stat().st_size, path.stat().st_mtime_ns
        saved = json.loads(path.read_bytes())
        row = saved["installed"][REST]

        def replace():
            raw = s.encode(saved)
            self.assertLess(len(raw), length)
            path.write_bytes(raw.ljust(length))
            os.utime(path, ns=(stamp, stamp))
            self.assertEqual((path.stat().st_size, path.stat().st_mtime_ns), (length, stamp))

        self.assertTrue(self.cmd("detail", id=REST)["enabled"])
        row.update(enabled=False, grants=[])
        replace()
        self.assertEqual(self.cmd("list")["slots"], {})
        self.assertEqual(self.cmd("detail", id=REST)["grants"], [])
        row["release"]["manifest"]["defaults"]["minutes"] += 1
        replace()
        for _ in range(2):
            self.assertEqual(self.cmd("list")["issue"], "DAMAGED")
            self.assertIsNone(self.market.local._verified)
        row["release"]["manifest"]["defaults"]["minutes"] -= 1
        replace()
        self.assertFalse(self.cmd("list")["damaged"])
        path.unlink()
        self.assertEqual(self.cmd("list")["installed"], 0)
        self.assertIsNone(self.market.local._verified)

    def test_theme_card_search_is_opt_in_and_does_not_mutate_summaries(self):
        plain = self.cmd("list", category="theme")
        self.assertEqual({row["id"] for row in plain["items"]}, LATER_THEMES.union(THEMES))
        for query in ("主题", "配色", "内置主题", "主题配色"):
            grouped = self.cmd("list", category="theme", group_themes=True, query=query)
            self.assertEqual(grouped["total"], 1)
            card, = grouped["items"]
            self.assertEqual(card["id"], THEMES[0])
            self.assertEqual(tuple(p["id"] for p in card["presets"]), THEMES)
            for item in card["presets"]:
                self.assertEqual(item["settings"], self.cmd("detail", id=item["id"])["settings"])
                item["settings"].clear()
        match, = self.cmd("list", group_themes=True, query="主题　抹茶")["items"]
        self.assertEqual(match["id"], THEMES[1])
        self.assertEqual([row["name"] for row in match["presets"]], ["抹茶"])
        self.assertEqual(self.cmd("list", query="内置主题")["total"], 0)
        self.assertEqual(self.cmd("list", category="theme", group_themes=False), plain)
        self.assertEqual(self.cmd("list", category="seekbar", group_themes=True),
                         self.cmd("list", category="seekbar"))
        with self.assertRaises(BridgeError):
            self.cmd("list", group_themes=1)

    def test_theme_card_preserves_per_package_state_and_filters(self):
        matcha, pink = THEMES[1:3]
        self.install(matcha, "1.0.0")
        colors = dict(self.cmd("detail", id=matcha)["settings"], hue=20, wash=0)
        self.cmd("settings", id=matcha, settings=colors)
        self.install(pink, "1.0.0")
        self.market.catalog.cache.write_bytes(s.build_index([
            dict(CATALOG[matcha]["1.0.0"], version="1.1.0")]))

        def show(only):
            page = self.cmd("list", group_themes=True, filter=only)
            self.assertEqual((page["total"], page["installed"], page["updates"]), (1, 2, 1))
            return page["items"][0]

        card = show("installed")
        self.assertEqual(card["id"], pink)
        self.assertEqual([r["id"] for r in card["presets"]], [matcha, pink])
        self.assertEqual(card["presets"][0]["settings"], colors)
        self.assertEqual([r["id"] for r in show("enabled")["presets"]], [pink])
        self.assertEqual([r["id"] for r in show("disabled")["presets"]], [matcha])
        self.assertEqual(show("updates")["id"], matcha)
        self.cmd("permissions", id=pink, grants=[])
        rows = self.cmd("list", group_themes=True, category="theme")["items"]
        card, = [row for row in rows if "presets" in row]
        self.assertEqual(card["id"], matcha)
        self.assertTrue(card["presets"][2]["needs_grant"])
        self.assertEqual(self.cmd("list", group_themes=True, filter="enabled")["total"], 0)

    def test_theme_card_does_not_claim_offline_lookalikes(self):
        night = THEMES[0]
        template = CATALOG[night]["1.0.0"]
        self.market = Market(self.root, bundled=ROOT / "market/index.json")
        for pid in (night, "studio.night"):
            obj = dict(template, id=pid, changes="offline copy")
            self.install(pid, "1.0.0", package=as_file(obj))
        self.market = Market(self.root)
        rows = self.cmd("list", category="theme", group_themes=True)["items"]
        self.assertEqual({r["id"] for r in rows if "presets" not in r}, {night, "studio.night"} | LATER_THEMES)
        card, = [r for r in rows if "presets" in r]
        self.assertEqual(tuple(r["id"] for r in card["presets"]), THEMES[1:])

    def test_theme_card_does_not_split_across_pages(self):
        # Put one preset in the last slot and the remaining presets on the next page.
        prefix = sorted(CATALOG).index(min(THEMES))
        size = self.cmd("list")["page_size"]
        # Pad to the next boundary, even if the catalog already spans a page.
        count = size - (prefix + 1) % size
        offset = prefix + count + 1 - size
        extra = [custom(pid="series.entry%d" % i) for i in range(count)]
        self.market.catalog.cache.parent.mkdir()
        self.market.catalog.cache.write_bytes(s.build_index(extra))
        first = self.cmd("list", group_themes=True, offset=offset)
        self.assertEqual(first["total"], count + len(CATALOG) - len(THEMES) + 1)
        self.assertEqual(len(first["items"][-1]["presets"]), len(THEMES))
        self.assertLess(len(frame(first)), MAX_LINE - 500)
        self.install(THEMES[2], "1.0.0")
        self.assertEqual(self.cmd("list", group_themes=True, offset=offset)["items"][-1]["id"], THEMES[2])
        rest = [pid for pid in sorted(CATALOG) if pid > min(THEMES) and pid not in THEMES]
        later = [self.cmd("list", group_themes=True, offset=i)
                 for i in range(offset + size, first["total"], size)]
        self.assertEqual([row["id"] for page in later for row in page["items"]], rest)

    def test_pagination_does_not_exhaust_ipc_frame(self):
        big = [custom(pid="series.entry%d" % i, name="片" * 40, author="云" * 48, description="💡" * 240)
               for i in range(90)]
        self.market.catalog.cache.parent.mkdir()
        self.market.catalog.cache.write_bytes(s.build_index(big))
        seen = set()
        for offset in range(0, len(big) + len(CATALOG), 12):
            result = self.cmd("list", offset=offset)
            self.assertLess(len(frame(result)), MAX_LINE - 500)
            seen.update(obj["id"] for obj in result["items"])
        self.assertEqual(len(seen), len(big) + len(CATALOG))


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_activate_failed_save_keeps_previous_effect_and_emits_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Mock()
            bridge.store.dir = tmp
            runtime = Runtime(bridge)
            first = reviewed(await runtime.request("detail", {"id": THEMES[0]}))
            second = reviewed(await runtime.request("detail", {"id": THEMES[1]}))
            bridge.emit_entry.reset_mock()
            self.assertTrue((await runtime.request("activate", first))["added"])
            self.assertCountEqual([call.args[0] for call in bridge.emit_entry.call_args_list],
                                  ["appearance.updated", "plugin.event"])
            previous = runtime.service.local.path.read_bytes()
            visible = runtime.appearance()
            bridge.emit_entry.reset_mock()
            self.assertEqual((await runtime.request("activate", second)).code, "STALE")
            second = reviewed(await runtime.request("detail", {"id": THEMES[1]}))
            with patch("yqk.queue_store.os.replace", side_effect=OSError("full")):
                self.assertEqual((await runtime.request("activate", second)).code, "STORAGE_ERROR")
            self.assertEqual(runtime.service.local.path.read_bytes(), previous)
            self.assertEqual(runtime.appearance(), visible)
            bridge.emit_entry.assert_not_called()

    async def test_clock_readout_is_local_resettable_and_does_not_change_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Mock()
            bridge.store.dir = tmp
            runtime = Runtime(bridge)
            info = await runtime.request("detail", {"id": REST})
            self.assertEqual(info["clock"], {})
            obj = info["manifest"]
            saved = await runtime.request("install", dict(id=REST, version=obj["version"],
                                                         grants=obj["permissions"], sha256=info["sha256"]))
            revision = saved["revision"]
            before = runtime.service.local.path.read_bytes()
            runtime.clock.sample(1, True, 100)
            runtime.clock.sample(3, True, 103)
            bridge.emit_entry.reset_mock()
            with patch.object(s, "read_file", side_effect=AssertionError):
                tick = await runtime.request("clock", {})
                self.assertEqual(tick, dict(id=REST, elapsed=2, period=60*obj["defaults"]["minutes"],
                                            counting=True))
                runtime.clock.sample(4, False, 103)
                self.assertFalse((await runtime.request("clock", {}))["counting"])
                args = dict(id=REST, revision=revision - 1)
                self.assertEqual((await runtime.request("reset_clock", args)).code, "STALE")
                self.assertEqual(runtime.clock.elapsed, 2)
                args["revision"] = revision
                self.assertEqual((await runtime.request("reset_clock", args))["elapsed"], 0)
            bridge.emit_entry.assert_not_called()
            self.assertEqual(runtime.service.local.path.read_bytes(), before)
            await runtime.request("permissions", dict(id=REST, grants=[]))
            self.assertEqual(await runtime.request("clock", {}), {})
            self.assertEqual((await runtime.request("reset_clock", args)).code, "STALE")

    async def test_write_with_unreadable_permission_store_suspends_existing_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Mock()
            bridge.store.dir = tmp
            runtime = Runtime(bridge)
            info = await runtime.request("detail", {"id": REST})
            obj = info["manifest"]
            await runtime.request("install", dict(id=REST, version=obj["version"],
                                                  grants=obj["permissions"], sha256=info["sha256"]))
            self.assertIsNotNone(runtime.clock)
            with patch.object(s, "read_file", side_effect=PermissionError):
                error = await runtime.request("toggle", dict(id=REST, enabled=False))
            self.assertEqual(error.code, "STORAGE_ERROR")
            self.assertIsNone(runtime.clock)
            self.assertIsNotNone(runtime.retry_at)
            await runtime.request("_startup", {})
            self.assertIsNotNone(runtime.clock)
            self.assertIsNone(runtime.retry_at)

    async def test_cache_expires_without_disabling_the_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Mock()
            bridge.store.dir = tmp
            runtime = Runtime(bridge)
            info = await runtime.request("detail", {"id": REST})
            obj = info["manifest"]
            await runtime.request("install", dict(id=REST, version=obj["version"],
                                                  grants=obj["permissions"], sha256=info["sha256"]))
            self.assertTrue(runtime.service.catalog.snapshot)
            self.assertIsNotNone(runtime.clock)
            await runtime.request("list", {})
            self.assertIsNotNone(runtime.service.local._verified)
            bridge.frame_ready = False
            with patch("yqk.market.runtime.now", return_value=runtime.last_query + 46):
                runtime.tick()
            self.assertIsNone(runtime.service.catalog.snapshot)
            self.assertIsNone(runtime.service.local._verified)
            self.assertIsNotNone(runtime.clock)
            self.assertEqual((await runtime.request("list", {"filter":"enabled"}))["total"], 1)

    def test_count_play_time_only(self):
        clock = WatchClock(1)
        for i in range(60):
            self.assertFalse(clock.sample(i, True, .5 * i))
        for i, playing, pos in ((60, False, 30), (61, True, 31), (62, True, 31),
                                (121, True, 61), (122, True, 444), (123, True, 28)):
            self.assertFalse(clock.sample(i, playing, pos))
        self.assertTrue(clock.sample(124, True, 28.5))
        self.assertFalse(clock.sample(125, True, 29))

    def test_old_plugin_callback_cannot_reappear(self):
        bridge = Mock(plugins={"dm": object()})
        ctx = PluginContext(bridge, "dm")
        ctx.post(None)
        bridge.plugins["dm"] = object()
        ctx.post(None)
        bridge.plugins.clear()
        ctx.post(None)
        bridge.post_for.assert_called_once()

    async def test_isolation_and_nonblocking_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Mock()
            bridge.store.dir = tmp
            runtime = Runtime(bridge)
            waiting = threading.Event()
            def download_wait():
                waiting.wait(3)
                return INDEX
            with patch("yqk.market.catalog.download", side_effect=download_wait):
                refresh = runtime.request("refresh", {})
                try:
                    with self.assertRaises(BridgeError):
                        runtime.request("refresh", {})
                    result = await asyncio.wait_for(runtime.request("list", {}), 1)
                    self.assertEqual(result["total"], len(CATALOG))
                    self.assertFalse(refresh.done())
                    event = bridge.emit_entry.call_args[0][1]
                    self.assertEqual(event["data"]["reason"], "state")
                finally:
                    waiting.set()
                await refresh
                catalog = bridge.emit_entry.call_args[0][1]["data"]
                self.assertEqual(catalog, dict(reason="catalog", revision=result["revision"], issue=None))
            with patch.object(runtime.service, "dispatch", side_effect=RuntimeError("private")):
                error = await runtime.request("list", {})
                self.assertEqual(error.code, "UNAVAILABLE")
                self.assertNotIn("private", error.message)
            self.assertEqual((await runtime.request("list", {}))["total"], len(CATALOG))


if __name__ == "__main__":
    unittest.main(verbosity=2)
