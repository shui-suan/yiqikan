"""Offline profile transfer. Use isolated roots, never the user's player or data."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
sys.path.insert(0, str(ROOT / "tests"))
from test_public_posters import JPEG
from yqk import history, plugin, profile_backup as pb, queue_store, runtime
from yqk.market import schema, state


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-profile-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "原始资料"
        self.target = self.root / "新资料"
        self.source.mkdir()
        self.archive = self.root / "个人备份.zip"
        self.write("plugins.json", {"sync": True})

    def write(self, name, obj, root=None):
        path = (root or self.source) / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return path

    def sample(self):
        movie = self.root / "本地影片.mp4"
        movie.write_bytes(b"media-secret")
        q = queue_store.QueueStore(str(self.source))
        rows = [queue_store.make_item({"input": str(movie)}),
                queue_store.make_item({"input": "https://example.org/watch?v=33", "start_pos": 22})]
        a, b = q.add(rows)["ids"]
        q.labels({"ids": [a], "group": "周末", "tags": ["喜剧"]})
        q.set_current(a)
        q.remove(b)
        h = history.History(str(self.source))
        h.begin(rows[0])
        h.track(90, 180)
        h.end()
        history.Bookmarks(self.source).add(history.media_id("影片"), 23, "私密备注样本", True)
        pb.diary.Diary(self.source).archive(dict(id="d_" + "1"*24, ended_at=1700000000,
                                               duration_s=63, title="票夹片名", kind="url",
                                               room="测试影厅", peers=["某位朋友"]))
        manifest = schema.package((ROOT / "market/packages/yiqikan.break/1.0.0.yqk.json").read_bytes())
        row = dict(state.make_release(manifest, "catalog"), enabled=True, grants=manifest["permissions"], previous=None)
        state.LocalState(self.source / "market").transaction(
            lambda data: data["installed"].update({manifest["id"]: row}))
        self.write("plugins/sync/profile.json", {"name": "个人昵称"})
        self.write("plugins/danmaku/settings.json", {"area": 0.8, "size": 40})
        self.write("window.json", {"panel_h": 620, "dock": "left", "check_updates": False})
        self.write("playback-preferences.json", {"v": 1, "hwdec": "no"})
        self.write("series-memory.json", {"v": 1, "items": {"e" * 64: {"intro": 85, "outro": 60}}})
        self.write("library-sites.json", [{"alias": "本机片库", "url": "https://nas.example.org/电影/",
                                           "allow_private": True, "allow_http": False}])
        self.write("track-preferences.json", {"v": 1, "audio": "jpn", "subtitle": "zh", "items": [
            {"key": "a" * 64, "audio": {"id": 2, "tag": "d" * 64}},
            {"key": "b" * 64, "audio_delay": -0.1, "secondary": {"id": 3, "tag": "e" * 64, "encoding": "auto"}}]})
        self.write("player.json", {"engine": "vlc", "path": r"C:\player-secret\vlc.exe"})
        self.write("runtime.json", {"instances": [], "token": "runtime-secret"})
        for name in ("login.json", "cache.json", "history.broken-x.json", "market/index.v3.json",
                     "webview/Cookies", "debug.log", "desktop.json", "config.key"):
            self.write(name, {"cookie": "login-secret"})

    def test_local_seek_and_rewind_preferences_round_trip(self):
        name = "playback-preferences.json"
        settings = dict(v=1, hwdec="auto-safe", seek_step=10, rewind_seen=True, foley_enabled=False, foley_volume=0)
        self.write(name, settings)
        pb.backup(self.source, self.archive)
        pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(json.loads((self.target / name).read_bytes()), settings)

    def test_clip_and_legacy_bookmarks_round_trip(self):
        store = history.Bookmarks(self.source)
        key = history.media_id("film")
        one = store.add(key, 0)
        two = store.add(key, 12, "片段", end_pos=26)
        pb.backup(self.source, self.archive)
        pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(history.Bookmarks(self.target).page(key)["items"], [one, two])
        data = json.loads(Path(store.path).read_bytes())
        data["items"][1]["end_ms"] = 12_099
        self.write("bookmarks.json", data)
        with self.assertRaises(pb.ProfileError):
            pb.backup(self.source, self.root / "bad.zip")

    def test_video_preset_round_trip_and_reader_floor(self):
        manifest = schema.package((ROOT / "market/packages/yiqikan.film/1.0.0.yqk.json").read_bytes())
        row = dict(state.make_release(manifest, "catalog"), enabled=False, grants=[], previous=None)
        local = state.LocalState(self.source / "market")
        local.transaction(lambda data: data["installed"].update({manifest["id"]: row}))
        data, issue = local.load()
        self.assertIsNone(issue)
        self.assertEqual(data["schema"], 8)
        pb.backup(self.source, self.archive)
        pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(state.LocalState(self.target / "market").load(), (data, None))
        self.write("market/installed.json", dict(data, schema=7))
        with self.assertRaises(pb.ProfileError):
            pb.backup(self.source, self.root / "wrong-reader.zip")

    def test_overnight_ticket_and_old_local_day_round_trip_across_time_zones(self):
        # 16:59 UTC in UTC−12 is 04:59. An old ticket made in UTC+14 at
        # local midnight keeps its calendar day, without the five-hour shift.
        source = pb.diary.Diary(self.source)
        path = self.source / pb.diary.FILENAME
        for n, (utc, day) in enumerate(((datetime(2027, 1, 1, 16, 59), "2026-12-31"),
                                        (datetime(2027, 1, 1, 10), "2027-01-02"))):
            key = "d_" + str(n) * 24
            source.archive(dict(id=key, title="午夜电影", kind="url", duration_s=1200,
                                ended_at=utc.replace(tzinfo=timezone.utc).timestamp()))
            data = json.loads(path.read_bytes())
            row = next(t for t in data["items"] if t["id"] == key)
            row["date"] = day
            self.write(path.name, data)
        pb.backup(self.source, self.archive)
        pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual((self.target / path.name).read_bytes(), path.read_bytes())
        items = pb.diary.Diary(self.target).request("diary.list", {"query": "午夜"})["items"]
        self.assertEqual({t["date"] for t in items}, {"2026-12-31", "2027-01-02"})
        row["date"] = "2027-01-03"
        self.write(path.name, data)
        with self.assertRaises(pb.ProfileError):
            pb.backup(self.source, self.root / "out-of-window.zip")

    def test_private_round_trip_and_rollback(self):
        self.sample()
        orig = {key: (self.source / key).read_bytes() for key in pb.LIMITS}
        backup = pb.backup(self.source, self.archive)
        self.assertEqual(set(backup["files"]), set(pb.LIMITS))
        self.assertEqual(backup["files"]["queue.json"]["trash"], 1)
        self.assertEqual(backup["files"]["track-preferences.json"]["items"], 2)
        self.assertEqual(backup["files"]["series-memory.json"]["items"], 1)
        self.assertEqual(backup["files"]["diary.json"]["items"], 1)
        self.assertIs(backup["files"]["diary.json"]["enabled"], True)
        self.assertEqual(backup["player"], "vlc")
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), set(pb.LIMITS) | {pb.MANIFEST})
            for data in (z.read(name) for name in z.namelist()):
                self.assertNotIn(b"-secret", data)
        local = self.write("player.json", {"engine": "mpv", "path": r"C:\local\mpv.exe"}, self.target)
        prefs = self.write("plugins.json", {"sync": False}, self.target)
        keep = self.write("cache.json", {"never": "touch"}, self.target)
        player, previous, cache = [p.read_bytes() for p in (local, prefs, keep)]
        snapshot = list(self.target.rglob("*"))
        preview = pb.preview(self.target, self.archive)
        self.assertEqual(snapshot, list(self.target.rglob("*")))
        self.assertEqual(preview["actions"]["plugins.json"], "replace")
        self.assertEqual(preview["actions"]["history.json"], "create")
        for private in ("本地影片", "私密备注样本", "个人昵称", "本机片库", "example.org", "-secret",
                        "票夹片名", "测试影厅", "某位朋友"):
            self.assertNotIn(private, json.dumps(preview, ensure_ascii=False))
        result = pb.restore(self.target, self.archive, confirm=True, sha256=preview["sha256"])
        self.assertTrue(Path(result["rollback"]).is_file())
        self.assertEqual(player, local.read_bytes())
        self.assertEqual(cache, keep.read_bytes())
        self.assertEqual(orig, {k: (self.target / k).read_bytes() for k in pb.LIMITS})
        self.assertIsNone(state.LocalState(self.target / "market").load()[1])
        self.assertEqual(len(history.History(self.target).load()), 1)
        self.assertEqual(pb.diary.Diary(self.target).request("diary.list", {})["items"][0]["title"], "票夹片名")
        self.assertIsNone(pb.restore(self.target, self.archive, confirm=True)["rollback"])
        plan = pb.preview(self.target, result["rollback"])
        self.assertEqual(plan["actions"]["queue.json"], "remove")
        pb.restore(self.target, result["rollback"], confirm=True)
        self.assertEqual(previous, prefs.read_bytes())
        self.assertFalse(any((self.target / k).exists() for k in pb.LIMITS if k != "plugins.json"))
        self.assertEqual(player, local.read_bytes())
        self.assertEqual(cache, keep.read_bytes())

    def test_player_hint_alone_does_not_install_or_run_a_program(self):
        (self.source / "plugins.json").unlink()
        self.assertRaises(pb.ProfileError, pb.backup, self.source)
        self.write("player.json", {"engine": "mpc-hc", "path": r"C:\untrusted\mpc-hc.exe"})
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
            pb.backup(self.source, self.archive)
            plan = pb.preview(self.target, self.archive)
            self.assertEqual(plan["player"], "mpc-hc")
            self.assertEqual(plan["actions"], {})
            self.assertNotIn(b"untrusted", self.archive.read_bytes())
            self.assertIsNone(pb.restore(self.target, self.archive, confirm=True)["rollback"])
        self.assertFalse((self.target / "player.json").exists())

    def test_confirmation_and_read_only_preview(self):
        pb.backup(self.source, self.archive)
        self.assertEqual(pb.preview(self.target, self.archive)["actions"], {"plugins.json": "create"})
        for kwargs in ({}, {"confirm": 1}, {"confirm": True, "sha256": "0" * 64}):
            with self.assertRaises(pb.ProfileError):
                pb.restore(self.target, self.archive, **kwargs)
        self.assertFalse(self.target.exists())
        self.assertRaises(pb.ProfileError, pb.backup, self.source, self.archive)
        untouched = self.write("history.json", {"v": 1, "items": []}, self.target)
        saved = untouched.read_bytes()
        pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(saved, untouched.read_bytes())

    def poster_sample(self, count=1):
        key = "d_" + "1" * 24
        pb.diary.Diary(self.source).archive(dict(id=key, title="本地样片", kind="url",
                                               ended_at=1700000000, duration_s=125))
        index = self.source / pb.diary.FILENAME
        obj = json.loads(index.read_bytes())
        row = obj["items"][0]
        obj["items"] = [dict(row, id=f"d_{n:024x}", poster=True) for n in range(1, count + 1)]
        index.write_bytes(json.dumps(obj).encode())
        return index, [pb.diary_posters.DIR + "/" + r["id"] + ".jpg" for r in obj["items"]]

    def test_diary_posters_bound_to_tickets_and_rollback(self):
        index, names = self.poster_sample(2)
        name = names[0]
        folder = (self.source / name).parent
        folder.mkdir()
        (self.source / name).write_bytes(JPEG)
        (folder / ("d_" + "f" * 24 + ".jpg")).write_bytes(b"unrelated")
        (folder / "secret.jpg").write_bytes(b"private")
        result = pb.backup(self.source, self.archive)
        self.assertEqual(result["files"][index.name]["poster_bytes"], len(JPEG))
        self.assertNotIn(name, json.dumps(result))
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), {"plugins.json", index.name, name, pb.MANIFEST})
        self.assertEqual(pb.preview(self.target, self.archive)["poster_actions"], {"create": 1})
        self.assertFalse(self.target.exists())
        undo = pb.restore(self.target, self.archive, confirm=True)["rollback"]
        image = self.target / name
        self.assertEqual(image.read_bytes(), JPEG)
        self.assertFalse((self.target / names[1]).exists())  # Missing art keeps its ticket.
        self.assertIsNone(pb.restore(self.target, self.archive, confirm=True)["rollback"])
        pb.restore(self.target, undo, confirm=True)
        self.assertFalse(image.exists())
        self.assertFalse((self.target / index.name).exists())
        shutil.copyfile(index, self.target / index.name)
        (self.target / "plugins.json").write_bytes((self.source / "plugins.json").read_bytes())
        undo = pb.restore(self.target, self.archive, confirm=True)["rollback"]
        self.assertEqual(pb.preview(self.target, undo)["poster_actions"], {"remove": 1})
        pb.restore(self.target, undo, confirm=True)
        self.assertFalse(image.exists())
        self.assertEqual((self.target / index.name).read_bytes(), index.read_bytes())

    def test_diary_posters_reject_spoofed_members_and_limits(self):
        index, (name,) = self.poster_sample()
        diary = (index.name, index.read_bytes())
        for entries in ([(name, JPEG)], [diary, (name.replace(".jpg", ".jpeg"), JPEG)],
                        [diary, (name.replace("/", "/../"), JPEG)],
                        [diary, (name.replace("1.jpg", "2.jpg"), JPEG)],
                        [diary, (name, JPEG[:2] + b"\xff\xe1\x00\x05GPS" + JPEG[2:])],
                        [diary, (name, JPEG + bytes(32768))],
                        [diary, (name, JPEG + b"private")]):
            self.make_archive(entries)
            self.rejects()
        self.archive.unlink()
        image = self.source / name
        image.parent.mkdir()
        image.write_bytes(JPEG)
        with patch.object(pb, "MAX_POSTER_BYTES", len(JPEG) - 1):
            self.assertRaises(pb.ProfileError, pb.backup, self.source, self.archive)
            self.make_archive([diary, (name, JPEG)])
            self.rejects()
        self.archive.unlink()
        os.link(image, self.root / "outside.jpg")
        self.assertRaises(pb.ProfileError, pb.backup, self.source, self.archive)
        orphan = name.replace("1.jpg", "2.jpg")
        target = self.target / orphan
        target.parent.mkdir(parents=True)
        target.write_bytes(JPEG)
        (self.target / index.name).write_bytes(diary[1])
        self.make_archive([diary], expected={diary[0]: pb._sha(diary[1]), orphan: pb._sha(JPEG)})
        self.assertRaises(pb.ProfileError, pb.restore, self.target, self.archive, confirm=True)
        self.assertEqual(target.read_bytes(), JPEG)

    def test_diary_posters_complete_catalog_fits_bounded_manifest(self):
        index, names = self.poster_sample(pb.diary.MAX_ITEMS)
        self.make_archive([(index.name, index.read_bytes())] + [(name, JPEG) for name in names])
        _, _, result = pb._unpack(self.archive.read_bytes())
        self.assertEqual(result["files"][index.name]["posters"], len(names))

    def test_rollback_requires_unchanged_target(self):
        pb.backup(self.source, self.archive)
        rollback = pb.restore(self.target, self.archive, confirm=True)["rollback"]
        plugin.remember(self.target, "hall", True)
        with self.assertRaises(pb.ProfileError):
            pb.restore(self.target, rollback, confirm=True)
        self.assertTrue(plugin.choices(self.target)["hall"])

    def test_failed_publication_and_tampered_staging(self):
        with patch.object(os, "fsync", side_effect=OSError("disk full")):
            self.assertRaises(OSError, pb.backup, self.source, self.archive)
        self.assertFalse(self.archive.exists())
        self.assertFalse(list(self.root.rglob("*.tmp")))
        pb.backup(self.source, self.archive)
        existing = self.write("plugins.json", {"sync": False}, self.target)
        saved = existing.read_bytes()
        stage = pb._stage

        def damage(stack, target, value):
            path = stage(stack, target, value)
            if target == existing and value != saved:
                path.write_bytes(b"broken")
            return path

        with patch.object(pb, "_stage", side_effect=damage):
            self.assertRaises(pb.ProfileError, pb.restore, self.target, self.archive, confirm=True)
        self.assertEqual(existing.read_bytes(), saved)
        self.assertFalse(list(self.target.rglob("*.tmp")))

    def test_no_restore_if_backup_cannot_be_saved(self):
        pb.backup(self.source, self.archive)
        existing = self.write("plugins.json", {"sync": False}, self.target)
        saved = existing.read_bytes()
        with patch.object(pb, "_save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(existing.read_bytes(), saved)

    def test_partial_failure_undoes_creations_and_replacements(self):
        self.write("bookmarks.json", {"items": []})
        self.write("history.json", {"items": []})
        pb.backup(self.source, self.archive)
        existing = self.write("history.json", {"v": 1, "items": []}, self.target)
        saved = existing.read_bytes()
        replace = os.replace

        def fail_last(src, dst):
            if Path(dst).name == "plugins.json":
                raise PermissionError()
            return replace(src, dst)

        with patch.object(os, "replace", side_effect=fail_last):
            with self.assertRaisesRegex(pb.ProfileError, "已撤销"):
                pb.restore(self.target, self.archive, confirm=True)
        self.assertEqual(existing.read_bytes(), saved)
        self.assertFalse((self.target / "bookmarks.json").exists())
        self.assertFalse((self.target / "plugins.json").exists())
        self.assertFalse(list(self.target.rglob("*.tmp")))
        self.assertEqual(len(list((self.target / "backups").glob("*.zip"))), 1)

    def test_running_instance_and_writer_locks_block(self):
        pb.backup(self.source, self.archive)
        runtime.register(self.source, dict(instance_id="one", pid=os.getpid(), token="secret", endpoint="local"))
        self.assertRaises(pb.ProfileError, pb.backup, self.source)
        self.assertRaises(pb.ProfileError, pb.restore, self.source, self.archive, confirm=True)
        runtime.unregister(self.source, "one")
        for lock in ("runtime.lock", "plugins.lock", "queue.lock", "window.json.lock"):
            with self.subTest(lock=lock), queue_store.file_lock(str(self.source / lock)):
                self.assertRaises(pb.ProfileError, pb.backup, self.source)
        with queue_store.file_lock(str(self.target / "plugins.lock")):
            self.assertRaises(pb.ProfileError, pb.restore, self.target, self.archive, confirm=True)
        self.assertFalse((self.target / "plugins.json").exists())
        self.assertTrue(Path(pb.backup(self.source)["archive"]).exists())

    def test_invalid_local_source_and_existing_data_do_not_get_overwritten(self):
        pb.backup(self.source, self.archive)
        for bad in (b'{', b'{"sync": "false"}', b'{"v":2}', b'{"sync":false,"sync":true}',
                    b'{"sync":true,"password":"secret"}', b'{"sync":1e9999}'):
            with self.subTest(bad=bad):
                (self.source / "plugins.json").write_bytes(bad)
                self.assertRaises(pb.ProfileError, pb.backup, self.source)
                self.assertRaises(pb.ProfileError, pb.restore, self.source, self.archive, confirm=True)
                self.assertEqual((self.source / "plugins.json").read_bytes(), bad)
        self.assertFalse((self.source / "backups").exists())

    def make_archive(self, entries, *, digest=None, expected=None, player="bundled", compression=0):
        files = {k if isinstance(k, str) else k.filename: pb._sha(v) for k, v in entries}
        manifest = dict(format=pb.FORMAT, version=1, created=1, player=player,
                        files=files if digest is None else digest, expected=expected)
        with zipfile.ZipFile(self.archive, "w", compression=compression) as z:
            z.writestr(pb.MANIFEST, json.dumps(manifest))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                for key, value in entries:
                    z.writestr(key, value)

    def rejects(self):
        with self.assertRaises(pb.ProfileError):
            pb.preview(self.target, self.archive)
        with self.assertRaises(pb.ProfileError):
            pb.restore(self.target, self.archive, confirm=True)
        self.assertFalse(self.target.exists())

    def test_rejects_unsafe_extra_duplicate_and_link_entries(self):
        for name in ("../outside.json", "/plugins.json", "MARKET/installed.json", r"market\installed.json",
                     r"C:\plugins.json", "plugins.json:stream", "player.json", "runtime.json", "setup.exe"):
            with self.subTest(name=name):
                self.make_archive([(name, b"{}")])
                self.rejects()
        self.assertFalse((self.root / "outside.json").exists())
        self.make_archive([("plugins.json", b"{}")] * 2)
        self.rejects()
        for attrs in (stat.S_IFLNK << 16, stat.FILE_ATTRIBUTE_REPARSE_POINT, stat.FILE_ATTRIBUTE_DIRECTORY):
            link = zipfile.ZipInfo("plugins.json")
            link.external_attr = attrs
            self.make_archive([(link, b"{}")])
            self.rejects()
        self.make_archive([("plugins.json", b"{}")], player=r"C:\fake\vlc.exe")
        self.rejects()
        self.make_archive([], expected={"../outside": "0" * 64})
        self.rejects()

    def test_rejects_oversize_compression_corruption_and_checksum_changes(self):
        self.make_archive([("plugins.json", b" " * pb.LIMITS["plugins.json"] + b"{}")])
        self.rejects()
        self.make_archive([("plugins.json", b"{}")], compression=zipfile.ZIP_DEFLATED)
        self.rejects()
        self.make_archive([("plugins.json", b"{}")], digest={"plugins.json": "0" * 64})
        self.rejects()
        self.make_archive([("plugins.json", b'{"sync":true}')])
        raw = self.archive.read_bytes()
        for payload in (raw[:-7], raw.replace(b"true", b"null"), raw[:8] + b"\x08" + raw[9:],
                        raw.replace(b"plugins.json", b"plugins\x00json"), b"bad"):
            self.archive.write_bytes(payload)
            self.rejects()
        with self.archive.open("wb") as f:
            f.truncate(pb.MAX_ARCHIVE + 1)
        self.rejects()

    def test_check_record_schema_even_with_recomputed_digest(self):
        for name, data in (("queue.json", {"items": [{"id": "a", "kind": "url", "uri": "javascript:1"}]}),
                           ("queue.json", {"items": [], "trash": [None]}),
                           ("history.json", {"items": [{"kind": "file", "local_path": "x"}]}),
                           ("bookmarks.json", {"items": [{"note": "private"}]}),
                           ("track-preferences.json", {"v": 1, "path": "secret"}),
                           ("series-memory.json", {"v": 1, "items": {"x" * 64: {"intro": 12, "outro": 30}}}),
                           ("series-memory.json", {"v": 1, "items": {"3" * 64: {"intro": 601, "outro": 0}}}),
                           ("playback-preferences.json", {"v": 1, "hwdec": "unknown"}),
                           ("playback-preferences.json", {"v": 1, "hwdec": "no", "seek_step": 20}),
                           ("playback-preferences.json", {"v": 1, "hwdec": "no", "rewind_seen": 1}),
                           ("playback-preferences.json", {"v": 1, "hwdec": "no", "foley_enabled": 1}),
                           ("playback-preferences.json", {"v": 1, "hwdec": "no", "foley_volume": 101}),
                           ("market/installed.json", {"revision": 1, "schema": 1, "installed": {"x": {}}}),
                           ("plugins/danmaku/settings.json", {"size": 800}),
                           ("plugins/sync/profile.json", {"name": "a", "password": "secret"}),
                           ("window.json", {"check_updates": "false"})):
            with self.subTest(name=name):
                self.make_archive([(name, json.dumps(data).encode())])
                self.rejects()

    def test_hardlink_protection(self):
        pb.backup(self.source, self.archive)
        outside = self.root / "keep"
        outside.write_bytes(b"{}")
        self.target.mkdir()
        os.link(outside, self.target / "plugins.json")
        self.assertRaises(pb.ProfileError, pb.backup, self.target)
        self.assertRaises(pb.ProfileError, pb.restore, self.target, self.archive, confirm=True)
        self.assertEqual(outside.read_bytes(), b"{}")

    def test_linked_ancestor_protection(self):
        pb.backup(self.source, self.archive)
        root = self.root.resolve(strict=True)
        source = self.source.resolve(strict=True)
        self.assertEqual(root.parent, Path(tempfile.gettempdir()).resolve(strict=True))
        self.assertEqual(source, root / "原始资料")
        link = root / "link"
        self.assertFalse(os.path.lexists(link))
        try:
            link.symlink_to(source, target_is_directory=True)
            remove_link = link.unlink
        except OSError:
            # Directory junctions are available without SeCreateSymbolicLinkPrivilege.
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(source), str(link))
            remove_link = link.rmdir
        try:
            self.assertEqual(link.resolve(strict=True), source)
            self.assertRaises(pb.ProfileError, pb.backup, link)
            self.assertRaises(pb.ProfileError, pb.backup, source, link / "archive.zip")
            self.assertRaises(pb.ProfileError, pb.restore, link / "missing", self.archive, confirm=True)
            self.assertFalse((source / "missing").exists())
        finally:
            self.assertEqual(link.parent.resolve(strict=True), root)
            self.assertEqual(link.resolve(strict=True), source)
            self.assertTrue(link.is_symlink() or getattr(link.lstat(), "st_file_attributes", 0)
                            & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            remove_link()
        self.assertTrue((source / "plugins.json").is_file())

    def cli(self, script, *args, status=0):
        env = dict(os.environ, YQK_RUNTIME_DIR=str(self.source), LOCALAPPDATA=str(self.root / "empty"),
                   XDG_STATE_HOME=str(self.root / "empty"))
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script), *map(str, args)],
                                cwd=self.root, capture_output=True, timeout=15, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        if status != 2:
            payload = json.loads(result.stdout)
            self.assertEqual(payload["ok"], not status)
            return payload

    def test_source_cli_and_portable_default(self):
        cli = ROOT / "tools/backup_profile.py"
        sites = self.write("library-sites.json", [{"alias": "私有片库", "url": "https://nas.example.org/",
                                                   "allow_private": True, "allow_http": False}])
        saved = self.cli(cli, "backup", self.archive)
        preview = self.cli(cli, "preview", self.archive, "--data-dir", self.target)
        self.assertEqual(saved["sha256"], preview["sha256"])
        self.cli(cli, "restore", self.archive, "--data-dir", self.target, status=1)
        self.cli(cli, "restore", self.archive, "--data-dir", self.target, "--conf", status=2)
        self.assertFalse(self.target.exists())
        portable = self.root / "portable"
        target = portable / "tools/backup_profile.py"
        target.parent.mkdir(parents=True)
        shutil.copyfile(cli, target)
        self.write("desktop.json", {"data": "data"}, portable)
        for name in (ROOT / "packaging/backend-files.txt").read_text(encoding="utf-8").splitlines():
            if name.startswith("yqk/") and name.endswith(".py"):
                dest = portable / "app/portable_config/scripts/yiqikan" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / "scripts/yiqikan" / name, dest)
        self.cli(target, "restore", self.archive, "--confirm", "--sha256", saved["sha256"])
        self.assertTrue(plugin.choices(portable / "data")["sync"])
        self.assertEqual((portable / "data/library-sites.json").read_bytes(), sites.read_bytes())
        result = self.cli(target, "backup")
        self.assertEqual(result["files"]["library-sites.json"]["items"], 1)
        self.assertEqual(Path(result["archive"]).parent.resolve(), (portable / "data/backups").resolve())


if __name__ == "__main__":
    unittest.main(verbosity=2)
