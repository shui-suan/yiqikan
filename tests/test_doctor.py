"""Offline tests with synthetic app and data roots, never the user's player or profile."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import doctor as d
sys.path.insert(0, str(ROOT / "tests"))
from test_public_posters import JPEG
from yqk import profile_backup as backup, queue_store
from yqk.market import schema, state


def row(name, enabled=False, custom_id=None):
    manifest = schema.package((ROOT / f"market/packages/yiqikan.{name}/1.0.0.yqk.json").read_bytes())
    manifest["name"] = "private-name"
    if custom_id is not None:
        manifest["id"] = custom_id
    grants = manifest["permissions"] if enabled else []
    return dict(state.make_release(manifest, "local"), enabled=enabled, grants=grants, previous=None)


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="private-install-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.file = self.data / d.MARKET

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def sample(self):
        retained = row("break", True)
        manifest = state.metadata(retained)
        retained["overrides"] = {"minutes": 17}
        retained["previous"] = state.make_release(dict(manifest, version="0.9.0"), "local")
        rows = [row("film"), row("quiet", True), row("captions"), row("vivid", True), retained, row("conductor")]
        obj = dict(schema=8, revision=27, installed={state.metadata(r)["id"]: r for r in rows})
        self.write(self.file, b"\xef\xbb\xbf  " + json.dumps(obj, indent=2).encode() + b"\r\n")
        self.write(self.data / "runtime.json", {"instances": [], "token": "private-token"})
        self.write(self.data / "queue.json", b"private-url")
        self.write(self.data / "player.json", {"engine": "mpv", "path": "private-password"})
        return obj

    def files(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def invoke(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = d.main([*args, "--root", str(self.root), "--json"])
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("private-", out.getvalue())
        self.assertNotIn(self.root.name, out.getvalue())
        self.assertEqual(status, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_no_file_no_creation(self):
        self.assertIsNone(self.invoke("preview", "--target", "5")["before"])
        self.assertFalse(self.invoke("downgrade", "--target", "5", "--confirm")["changed"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_playback_preferences_accept_legacy_and_reject_invalid_steps_or_flags(self):
        path = self.data / "playback-preferences.json"
        self.assertEqual(d.playback(self.data)["status"], "ok")
        self.assertFalse(path.exists())
        for fields, ok in (({}, True), (dict(seek_step=3, rewind_seen=True), True),
                           (dict(foley_enabled=False, foley_volume=100), True),
                           (dict(foley_enabled=1), False), (dict(foley_volume=-1), False),
                           (dict(foley_volume=101), False), (dict(foley_volume=True), False),
                           (dict(seek_step=12), False), (dict(rewind_seen="private-nickname"), False)):
            self.write(path, dict(v=1, hwdec="no", **fields))
            before = path.read_bytes()
            check = self.invoke("check", code=1)["checks"]["playback"]
            self.assertEqual(check["status"], "ok" if ok else "error")
            self.assertEqual(path.read_bytes(), before)

    def test_clips_validate_range_without_reading_or_emitting_notes(self):
        path = self.data / "bookmarks.json"
        self.assertEqual(d.bookmarks(self.data)["items"], 0)
        mark = dict(id="b_" + "1" * 24, media="2" * 64, ms=12_000, note="private-clip")
        for patch, ok in (({}, True), (dict(end_ms=12_100), True), (dict(end_ms=12_099), False),
                          (dict(end_ms=True), False), (dict(end_ms=10_000_000_001), False)):
            self.write(path, dict(v=1, items=[dict(mark, **patch)]))
            raw = path.read_bytes()
            check = self.invoke("check", code=1)["checks"]["bookmarks"]
            self.assertEqual(check["status"], "ok" if ok else "error")
            self.assertEqual(path.read_bytes(), raw)

    def test_diary_inventory_is_read_only_and_never_echoes_untrusted_fields(self):
        self.assertEqual(d.diary(self.data)["items"], 0)
        self.assertEqual(self.files(), {})
        store = backup.diary.Diary(self.data)
        store.archive(dict(id="d_" + "b" * 24, title="private-title", kind="url", peers=["private-name"],
                           room="private-room", duration_s=200, ended_at=1700000000))
        store.request("diary.prefs", {"enabled": False})
        original = self.files()
        report = self.invoke("check", code=1)["checks"]["diary"]
        self.assertEqual((report["status"], report["items"], report["enabled"]), ("ok", 1, False))
        self.assertEqual(self.files(), original)
        path = self.data / "diary.json"
        damaged = json.loads(path.read_bytes())
        damaged["items"][0]["title"] = "https://private-source.example/path"
        self.write(path, damaged)
        original = self.files()
        self.assertEqual(self.invoke("check", code=1)["checks"]["diary"]["status"], "error")
        self.assertEqual(self.files(), original)

    def test_diary_utc_minus_twelve_overnight_cutoff(self):
        stamp = datetime(2027, 1, 1, 16, 59, 59, tzinfo=timezone.utc).timestamp()
        backup.diary.Diary(self.data).archive(dict(id="d_" + "a"*24, title="午夜",
                                                  kind="url", duration_s=340, ended_at=stamp))
        path = self.data / backup.diary.FILENAME
        doc = json.loads(path.read_bytes())
        doc["items"][0]["date"] = "2026-12-31"
        self.write(path, doc)
        self.assertEqual(self.invoke("check", code=1)["checks"]["diary"]["status"], "ok")
        # 17:00 UTC is 05:00 even in the latest time zone, outside yesterday's window.
        doc["items"][0]["ended_at"] += 1
        self.write(path, doc)
        before = self.files()
        self.assertEqual(self.invoke("check", code=1)["checks"]["diary"]["status"], "error")
        self.assertEqual(before, self.files())

    def poster_sample(self):
        key = "d_" + "a" * 24
        backup.diary.Diary(self.data).archive(dict(id=key, title="private-title", kind="url",
                                                  duration_s=125, ended_at=1700000000))
        index = self.data / backup.diary.FILENAME
        obj = json.loads(index.read_bytes())
        obj["items"][0]["poster"] = True
        self.write(index, obj)
        folder = self.data / backup.diary_posters.DIR
        linked = folder / (key + ".jpg")
        orphan = folder / ("d_" + "b" * 24 + ".jpg")
        self.write(linked, JPEG)
        self.write(orphan, JPEG)
        self.write(folder / "private-name.jpg", b"other")
        return index, linked, orphan

    def test_posters_readonly_scan_confirmed_cleanup_and_missing_images(self):
        index, linked, orphan = self.poster_sample()
        original = self.files()
        inventory = self.invoke("check", code=1)["checks"]["diary"]
        self.assertEqual((inventory["posters"], inventory["missing_posters"], inventory["orphan_posters"],
                          inventory["ignored_files"]), (1, 0, 1, 1))
        plan = self.invoke("clean-posters")
        self.assertEqual(self.files(), original)
        for secret in (linked.stem, orphan.stem):
            self.assertNotIn(secret, json.dumps([plan, inventory]))
        self.invoke("clean-posters", "--conf", code=2)
        self.invoke("clean-posters", "--confirm", "--sha256", "0"*64, code=1)
        with queue_store.file_lock(str(index.with_suffix(".lock")), timeout=0):
            self.invoke("clean-posters", "--confirm", code=1)
        self.assertTrue(orphan.exists())
        report = self.invoke("clean-posters", "--confirm", "--sha256", plan["sha256"])
        self.assertEqual(report["removed"], 1)
        self.assertFalse(orphan.exists())
        self.assertEqual(linked.read_bytes(), JPEG)
        self.assertEqual((linked.parent / "private-name.jpg").read_bytes(), b"other")
        linked.unlink()
        self.assertEqual(d.diary(self.data)["missing_posters"], 1)
        self.assertEqual(index.read_bytes(), original[index.relative_to(self.root)])

    def test_posters_never_repair_untrusted_data_or_follow_links(self):
        index, linked, orphan = self.poster_sample()
        for image in (JPEG[:2] + b"\xff\xfe\x00\x05GPS" + JPEG[2:], b"invalid", bytes(32769)):
            self.write(linked, image)
            self.assertEqual(self.invoke("check", code=1)["checks"]["diary"]["status"], "error")
            self.invoke("clean-posters", "--confirm", code=1)
            self.assertTrue(orphan.exists())
        self.write(linked, JPEG)
        os.link(orphan, self.root / "private-name.jpg")
        self.invoke("clean-posters", "--confirm", code=1)
        (self.root / "private-name.jpg").unlink()
        self.write(index, b"{}")
        self.invoke("clean-posters", "--confirm", code=1)
        index.unlink()
        self.invoke("clean-posters", "--confirm", code=1)
        self.assertTrue(orphan.exists())

    def test_custom_data_never_follows_configuration_or_changes_old_default(self):
        self.sample()
        self.write(self.root / "desktop.json", {"data": r"\\private-server\share"})
        original = self.files()
        self.invoke("downgrade", "--target", "6", "--confirm", code=1)
        self.assertEqual(self.invoke("check", code=1)["checks"]["plugins"]["status"], "error")
        self.assertEqual(self.invoke("preview", "--target", "6", "--data-dir", str(self.data))["before"], 8)
        self.assertEqual(self.files(), original)

    def test_read_only_inventory_disabled_and_strict_confirmation(self):
        self.sample()
        before = self.files()
        with patch("subprocess.Popen", side_effect=AssertionError("must not launch")):
            plan = self.invoke("preview", "--target", "6")
            self.assertEqual(plan["remove"], {"video": 2, "audio": 1, "subtitle": 1})
            self.assertEqual((plan["disabled"], plan["remaining"], plan["before"], plan["after"]), (2, 2, 8, 5))
            self.assertEqual(plan["sha256"], hashlib.sha256(self.file.read_bytes()).hexdigest())
            self.assertFalse(self.invoke("downgrade", "--target", "6", code=1)["ok"])
            self.assertFalse(d.downgrade(self.data, 6, confirm=1)["ok"])
            self.assertFalse(self.invoke("downgrade", "--target", "6", "--confirm", "--sha256", "0"*64,
                                         code=1)["ok"])
            for args in (("downgrade", "--target", "6", "--conf"), ("preview", "--target", "5", "--confirm"),
                         ("downgrade", "--confirm"), ("downgrade", "--target", "4", "--confirm"),
                         ("check", "--confirm"), ("--private-password",), ("private-token",)):
                self.invoke(*args, code=2)
        self.assertEqual(before, self.files())

    def test_target_7_target_5_and_exact_recovery(self):
        initial = self.sample()
        before = self.files()
        self.assertFalse(self.invoke("downgrade", "--target", "8", "--confirm")["changed"])
        self.assertEqual(before, self.files())
        plan = self.invoke("preview", "--target", "7")
        first = self.invoke("downgrade", "--target", "7", "--confirm", "--sha256", plan["sha256"])
        self.assertEqual(first["remove"], {"video": 2, "audio": 0, "subtitle": 0})
        seven = self.file.read_bytes()
        current, issue = state.LocalState(self.file.parent).load()
        self.assertIsNone(issue)
        self.assertEqual((current["schema"], current["revision"]), (7, 28))
        self.assertEqual(current["installed"], {k: v for k, v in initial["installed"].items()
                                                if state.metadata(v)["kind"] != "video"})
        second = self.invoke("downgrade", "--target", "5", "--confirm")
        self.assertTrue(second["changed"])
        obj = json.loads(self.file.read_bytes())
        self.assertEqual((obj["schema"], obj["revision"]), (5, 29))
        self.assertEqual(list(obj["installed"]), ["yiqikan.break", "yiqikan.conductor"])
        for k, v in obj["installed"].items():
            self.assertEqual(v, initial["installed"][k])
        for name, raw in before.items():
            if self.root / name != self.file:
                self.assertEqual((self.root / name).read_bytes(), raw)
        archive = self.data / "backups" / first["backup"]
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(set(z.namelist()), {backup.MANIFEST, d.MARKET})
            self.assertEqual(z.read(d.MARKET), before[self.file.relative_to(self.root)])
        with self.assertRaises(backup.ProfileError):
            backup.restore(self.data, archive, confirm=True)  # would clobber a later change
        backup.restore(self.data, self.data / "backups" / second["backup"], confirm=True)
        self.assertEqual(self.file.read_bytes(), seven)
        self.assertEqual(backup.preview(self.data, archive)["actions"], {d.MARKET: "replace"})
        backup.restore(self.data, archive, confirm=True)
        self.assertEqual(self.file.read_bytes(), before[self.file.relative_to(self.root)])

    def test_format_6_split_limit_never_evicts_arbitrary_plugins(self):
        rows = [row("conductor", custom_id=f"test.coat{i}") for i in range(32)] + [row("film"), row("break")]
        obj = dict(schema=8, revision=2**52 - 1, installed={state.metadata(r)["id"]: r for r in rows})
        self.write(self.file, obj)
        before = self.files()
        self.assertEqual(self.invoke("preview", "--target", "5", code=1)["excess"], 1)
        self.assertFalse(self.invoke("downgrade", "--target", "5", "--confirm", code=1)["changed"])
        self.assertEqual(before, self.files())
        response = self.invoke("downgrade", "--target", "6", "--confirm")
        self.assertEqual((response["remaining"], response["after"]), (33, 6))
        self.assertEqual(json.loads(self.file.read_bytes())["revision"], 1)
        self.assertEqual(d.plugins(self.data)["schema"], 6)
        self.assertIn("32", d.plugins(self.data)["message"])
        self.assertFalse(self.invoke("downgrade", "--target", "5", "--confirm", code=1)["ok"])

    def test_damage_future_schema_and_inconsistent_floor_are_never_repaired(self):
        valid = self.sample()
        malformed = [dict(valid, schema=9), dict(valid, schema=7), dict(valid, revision=True), dict(valid, extra=1),
                     b"not-json-private-token", b'{"schema":8,"schema":8,"revision":0,"installed":{}}',
                     b"x" * (schema.MAX_STATE + 1), dict(valid, installed={"test.bad": {"name": "private-name"}})]
        damaged = json.loads(json.dumps(valid))
        damaged["installed"]["yiqikan.film"]["release"]["sha256"] = "0" * 64
        for value in malformed + [damaged]:
            self.write(self.file, value)
            before = self.files()
            self.assertFalse(self.invoke("preview", "--target", "6", code=1)["ok"])
            self.assertFalse(self.invoke("downgrade", "--target", "6", "--confirm", code=1)["ok"])
            self.assertEqual(before, self.files())

    def test_runtime_registration_and_both_writer_locks(self):
        self.sample()
        raw = self.file.read_bytes()
        for lock in (self.data / "runtime.lock", self.file.with_suffix(".lock")):
            with queue_store.file_lock(str(lock)):
                self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        for obj in ({"instances": [{"token": "private-secret"}]}, {"not_instances": []}, b"bad"):
            self.write(self.data / "runtime.json", obj)
            self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertFalse((self.data / "backups").exists())

    def test_stale_recheck_and_backup_failure(self):
        self.sample()
        raw = self.file.read_bytes()
        # Another writer changes bytes without updating the revision.
        with patch.object(backup, "_locked", side_effect=lambda *_: self.concurrent(raw + b"\n")):
            self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        self.assertEqual(self.file.read_bytes(), raw + b"\n")
        with patch.object(os, "fsync", side_effect=OSError("private-secret")):
            self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        self.assertEqual(self.file.read_bytes(), raw + b"\n")
        self.assertFalse(list(self.data.rglob("*.tmp")))
        self.assertFalse(list(self.data.rglob("*.zip")))

    def concurrent(self, raw):
        self.file.write_bytes(raw)
        return queue_store.file_lock(str(self.file.with_suffix(".lock")))

    def test_postcommit_verification_failure_rolls_back_exact_bytes(self):
        self.sample()
        raw = self.file.read_bytes()

        def fail(*args):
            self.assertEqual(json.loads(self.file.read_bytes())["schema"], 7)
            archive, = (self.data / "backups").glob("*.zip")
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read(d.MARKET), raw)
            raise OSError("private-secret")

        with patch.object(backup, "_snapshot", side_effect=fail) as snapshot:
            result = self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        snapshot.assert_called_once()
        self.assertFalse(result["changed"])
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertFalse(list(self.data.rglob("*.tmp")))

    def test_linked_market_or_backup_rejected(self):
        self.sample()
        target = self.root / "private-linked"
        target.mkdir()
        link = self.data / "backups"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        raw = self.file.read_bytes()
        self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(list(target.iterdir()), [])
        os.link(self.file, target / "private-state")
        self.invoke("downgrade", "--target", "7", "--confirm", code=1)
        self.assertEqual(self.file.read_bytes(), raw)

    def manifest(self):
        files = {}
        for name in d.REQUIRED | {"像素工坊.html", "tools/诊断与修复.cmd", "app/python/_socket.pyd"}:
            raw = b'{"data":"data"}' if name == "desktop.json" else b"private-address"
            self.write(self.root / name, raw)
            files[name] = hashlib.sha256(raw).hexdigest()
        doc = {"version": 1, "sha256": files}
        self.write(self.root / "tools/managed.json", doc)
        return doc

    def test_manifest_verified_independently_of_executable_trust(self):
        self.manifest()
        self.assertEqual(d.managed(self.root, False)["status"], "ok")
        self.write(self.root / "data/private-ignored", b"private-name")
        self.write(self.root / "interface/index.html", b"private-replaced")
        (self.root / "tools/backup_profile.py").unlink()
        os.link(self.root / "app/python/python.exe", self.root / "other.exe")
        with patch("subprocess.Popen") as run:
            checks = self.invoke("check", code=1)["checks"]
            run.assert_not_called()
        self.assertEqual(checks["player"]["ipc"], "skipped")
        self.assertEqual(checks["yt_dlp"]["status"], "error")
        self.assertEqual([checks["managed"][k] for k in ("missing", "changed", "unreadable")], [1, 1, 1])
        self.assertFalse((self.data / "runtime.lock").exists())

    def test_manifest_traversal_hidden_data_duplicate_case_and_missing_entries(self):
        doc = self.manifest()
        path = self.root / "tools/managed.json"
        for name in ("", "/private-name", r"app\..\private-name", "../private-name", "app/../private-name",
                     "app/foo:private-name", "app//private-name", "app/data/queue.json", "tools/managed.json",
                     "media/clip.mp4", "app/MPV.exe", "private-name/credentials"):
            self.write(path, {"version": 1, "sha256": {**doc["sha256"], name: "a" * 64}})
            with self.assertRaises((ValueError, backup.ProfileError)):
                d.managed(self.root, False)
        for malformed in ({"version": True, "sha256": doc["sha256"]}, {"version": 1, "sha256": {}},
                          b'{"version":1,"version":1,"sha256":{}}'):
            self.write(path, malformed)
            with self.assertRaises((ValueError, backup.ProfileError)):
                d.managed(self.root, False)

    def test_saved_engine_metadata_only_and_untrusted_argv(self):
        self.manifest()
        (self.root / "app/mpv.exe").unlink()
        external = self.root / "private-installed/vlc.exe"
        external.parent.mkdir()
        shutil.copyfile(sys.executable, external)
        with patch("subprocess.Popen") as run:
            self.write(self.data / "player.json", {"path": str(external), "engine": "vlc"})
            checks = self.invoke(code=1)["checks"]
            self.assertEqual(checks["player"]["engine"], "vlc")
            self.assertEqual(checks["player"]["ipc"], "unverified")
            self.assertEqual(checks["managed"]["skipped"], 1)
            for path in ("private-name", r"\\private-server\share\vlc.exe", str(self.root / "../vlc.exe"),
                         str(self.root / "app/mpv.exe")):
                self.write(self.data / "player.json", {"path": path, "engine": "vlc"})
                self.assertEqual(self.invoke(code=1)["checks"]["player"]["status"], "error")
            run.assert_not_called()
        cmd = [sys.executable, "-I", "-B", str(ROOT / "tools/doctor.py"), "--root", str(self.root),
               "--private-password", "--json"]
        p = subprocess.run(cmd, capture_output=True, encoding="utf-8", check=False)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(p.stderr, "")
        self.assertNotIn("private-", p.stdout)
        self.assertFalse(json.loads(p.stdout)["ok"])

    def test_pins_match_build_inputs_and_yt_dlp_is_never_started(self):
        pins = dict(row.split()[::-1] for row in (ROOT / "packaging/runtime.sha256").read_text("ascii").splitlines())
        self.assertEqual(pins["mpv.exe"], d.MPV)
        self.assertEqual(pins["yt-dlp.exe"], d.YTDLP)
        with patch.object(d, "_digest", return_value=d.YTDLP), patch("subprocess.Popen") as run:
            self.assertEqual(d.yt_dlp(self.root)["status"], "ok")
            run.assert_not_called()

    def test_check_is_static_and_deno_is_optional_but_must_match_pin(self):
        self.manifest()
        exe = self.root / "app/deno.exe"
        pin = hashlib.sha256(b"private-address").hexdigest()
        with patch.object(d, "MPV", pin), patch.object(d, "YTDLP", pin), \
                patch.object(d.components, "DENO_SHA", pin), patch("subprocess.Popen") as run, \
                patch.object(d, "webview2", return_value=d.result("ok", "ok")), \
                patch.object(d, "_registration", return_value="missing"):
            before = self.files()
            checks = self.invoke()["checks"]
            self.assertEqual(checks["player"]["ipc"], "skipped")
            self.assertEqual(checks["deno"]["status"], "warning")
            self.assertEqual(before, self.files())
            self.write(exe, b"private-address")
            self.assertEqual(self.invoke()["checks"]["deno"]["version"], "2.9.10")
            self.write(exe, b"private-corrupt")
            self.assertEqual(self.invoke(code=1)["checks"]["deno"]["status"], "error")
            exe.unlink()
            os.link(self.root / "app/yt-dlp.exe", exe)
            self.assertEqual(self.invoke(code=1)["checks"]["deno"]["status"], "error")
            self.invoke("preview", "--target", "5", "--probe-ipc", code=2)
            run.assert_not_called()

    def test_browser_constants_match_host(self):
        source = (ROOT / "desktop/host/src/BrowserLink.cs").read_text("utf-8")
        launcher = source.split("const string Launcher = ", 1)[1].split(";", 1)[0]
        parts = re.findall(r'"(?:\\.|[^"\\])*"', launcher)
        self.assertEqual(d.LAUNCHER, "".join(json.loads(part) for part in parts).encode())
        for value in (d.HOST, d.ORIGIN, *d.BRIDGE_FILES):
            self.assertIn('"' + value + '"', source)

    @unittest.skipUnless(os.name == "nt", "Windows browser host")
    def test_browser_registry_is_read_only_and_never_follows_foreign_targets(self):
        import winreg
        with patch.object(winreg, "OpenKey", return_value=MagicMock()) as key, \
                patch.object(winreg, "QueryValueEx") as query, patch.object(d, "_bridge_matches") as check, \
                patch.object(winreg, "SetValueEx") as write, patch("subprocess.Popen") as run:
            query.side_effect = [(r"\\private-host\share\private-file", winreg.REG_SZ), FileNotFoundError()]
            report = d.browser_bridge(self.root)
            self.assertEqual((report["chrome"], report["edge"]), ("other", "missing"))
            self.assertNotIn("private-", str(report))
            for call, product in zip(key.call_args_list, [r"Google\Chrome", r"Microsoft\Edge"], strict=True):
                self.assertEqual(call.args, (winreg.HKEY_CURRENT_USER,
                    fr"Software\{product}\NativeMessagingHosts\com.yiqikan.bridge", 0, winreg.KEY_READ))
            query.side_effect = [PermissionError("private-user"), ("private-token", winreg.REG_EXPAND_SZ)]
            report = d.browser_bridge(self.root)
            self.assertEqual((report["chrome"], report["edge"]), ("unknown", "unknown"))
            self.assertNotIn("private-", str(report))
            check.assert_not_called()
            write.assert_not_called()
            run.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows browser host")
    def test_browser_registration_requires_our_origin_launcher_and_bundle(self):
        import winreg
        manifest = self.root / "app/browser-bridge" / (d.HOST + ".json")
        launcher = manifest.with_name("native_host.bat")
        descriptor = dict(name=d.HOST, type="stdio", description="Yiqikan",
                          path=str(launcher), allowed_origins=[d.ORIGIN])
        doc = self.manifest()
        for name in d.BRIDGE_FILES:
            self.write(self.root / name, b"private-address")
            doc["sha256"][name] = hashlib.sha256(b"private-address").hexdigest()
        self.write(self.root / "tools/managed.json", doc)
        self.write(manifest, descriptor)
        self.write(launcher, d.LAUNCHER)
        target = (str(manifest).upper(), winreg.REG_SZ)
        with patch.object(winreg, "OpenKey", return_value=MagicMock()), \
                patch.object(winreg, "QueryValueEx", return_value=target) as query, patch("subprocess.Popen") as run:
            before = self.files()
            self.assertEqual(d.browser_bridge(self.root)["status"], "ok")
            query.side_effect = [target, FileNotFoundError()]
            self.assertEqual(d.browser_bridge(self.root)["status"], "warning")
            self.assertEqual(self.files(), before)
            query.side_effect = None
            for file, bad in ((manifest, dict(descriptor, allowed_origins=[d.ORIGIN, "private-other"])),
                              (manifest, dict(descriptor, path="private-other")),
                              (manifest, b"X" * 8193), (launcher, d.LAUNCHER + b"private-command"),
                              (self.root / d.BRIDGE_FILES[1], b"private-change")):
                self.write(file, bad)
                report = d.browser_bridge(self.root)
                self.assertEqual(report["status"], "error")
                self.assertNotIn("private-", str(report))
                self.write(file, before[file.relative_to(self.root)])
            os.link(launcher, self.root / "other.bat")
            self.assertEqual(d.browser_bridge(self.root)["status"], "error")
            run.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows headless IPC")
    def test_isolated_probe_and_redacted_failure(self):
        payload = b"private-binary"
        exe = self.root / "app/mpv.exe"
        self.write(exe, payload)
        with patch.object(d, "MPV", hashlib.sha256(payload).hexdigest()), patch("subprocess.Popen") as run:
            p = run.return_value.__enter__.return_value
            p.poll.return_value = None
            with patch.object(d, "_ipc", return_value="mpv v0.42.0-private-version"):
                status = d.player(self.root, self.data, probe_ipc=True)
            self.assertEqual(status["ipc"], "ok")
            self.assertNotIn("private-", str(status))
            args = run.call_args.args[0]
            self.assertNotEqual(Path(args[0]), exe)
            self.assertFalse(Path(args[0]).exists())
            for option in ("--no-config", "--load-scripts=no", "--force-window=no", "--ytdl=no"):
                self.assertIn(option, args)
            p.kill.assert_called_once()
            with patch.object(d, "_ipc", side_effect=TimeoutError("private-error")):
                self.assertEqual(self.invoke("--probe-ipc", code=1)["checks"]["player"]["ipc"], "failed")

    @unittest.skipUnless(os.name == "nt", "Windows WebView2")
    def test_webview_registration_strict_version(self):
        import winreg
        with patch.object(winreg, "OpenKey", return_value=MagicMock()), patch.object(winreg, "QueryValueEx") as value:
            for bad in ("0.0.0.0", "1.2.3.4-private-credential", "private-token"):
                value.return_value = (bad, winreg.REG_SZ)
                self.assertEqual(d.webview2()["status"], "error")
            value.side_effect = [FileNotFoundError(), ("150.2.10.3", winreg.REG_SZ)]
            self.assertEqual(d.webview2()["version"], "150.2.10.3")

    def test_interactive_confirmation_is_explicit_and_bound_to_preview(self):
        self.sample()
        raw = self.file.read_bytes()
        with patch.object(d, "check", return_value={"ok": True, "checks": {"plugins": d.plugins(self.data)}}), \
                redirect_stdout(io.StringIO()) as out:
            for answers in ([""], ["7", "yes", ""], ["6", "", ""]):
                with patch("builtins.input", side_effect=answers):
                    self.assertTrue(d.interactive(self.root, self.data))
                self.assertEqual(self.file.read_bytes(), raw)

            def change(prompt):
                if "REMOVE" in prompt:
                    self.file.write_bytes(raw + b"\n")
                    return "REMOVE"
                return "7"

            with patch("builtins.input", side_effect=change):
                self.assertFalse(d.interactive(self.root, self.data))
            self.assertEqual(self.file.read_bytes(), raw + b"\n")
            self.assertFalse((self.data / "backups").exists())
            with patch("builtins.input", side_effect=["7", "REMOVE", ""]):
                self.assertTrue(d.interactive(self.root, self.data))
            self.assertEqual(json.loads(self.file.read_bytes())["schema"], 7)
        self.assertNotIn("private-", out.getvalue())


if __name__ == "__main__":
    unittest.main()
