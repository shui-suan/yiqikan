"""WebDAV favorites in offline profile tools. Synthetic data, no network or real profile."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backup_profile as cli
import doctor
from yqk import profile_backup as pb

NAME = "library-sites.json"
SITE = dict(alias="家庭NAS", url="https://private-nas.example.org/dav/电影/", allow_private=True, allow_http=False)


def encode(rows):
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()


class LibrarySites(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-sites-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.file = self.data / NAME
        self.lock = self.data / (NAME + ".lock")
        self.target = self.root / "new"
        self.archive = self.root / "transfer.zip"
        for call in ("socket.getaddrinfo", "socket.create_connection", "subprocess.Popen"):
            blocker = patch(call, side_effect=AssertionError("offline tools must stay local"))
            mock = blocker.start()
            self.addCleanup(blocker.stop)
            self.addCleanup(mock.assert_not_called)

    def assert_private(self, text):
        for value in (SITE["alias"], "private-nas", "电影", "login-secret", "allow_private", "allow_http"):
            self.assertNotIn(value, text)

    def test_site_only_cli_migration_and_rollback(self):
        raw = encode([SITE, dict(SITE, alias="同址不同账号"),
                      dict(SITE, alias="私网", url="http://[fd01::2]:5006/Series%20A/", allow_http=True)])
        self.file.write_bytes(raw)
        (self.data / "library-login.json").write_bytes(b"login-secret")
        (self.data / "library-sites.broken.json").write_bytes(b"login-secret")

        def run(command, root, archive, *args, code=0):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main([command, str(archive), "--data-dir", str(root), *args]), code)
            self.assert_private(output.getvalue())
            return json.loads(output.getvalue())

        saved = run("backup", self.data, self.archive)
        self.assertEqual(saved["files"], {NAME: {"bytes": len(raw), "items": 3}})
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), {NAME, pb.MANIFEST})
            self.assertEqual(z.read(NAME), raw)
            self.assert_private(z.read(pb.MANIFEST).decode())
        plan = run("preview", self.target, self.archive)
        self.assertEqual(plan["actions"], {NAME: "create"})
        self.assertFalse(self.target.exists())
        done = run("restore", self.target, self.archive, "--confirm", "--sha256", plan["sha256"])
        self.assertEqual((self.target / NAME).read_bytes(), raw)
        self.assertFalse((self.target / self.lock.name).exists())
        run("restore", self.target, done["rollback"], "--confirm")
        self.assertFalse((self.target / NAME).exists())
        self.file.write_bytes(encode([dict(SITE, password="login-secret")]))
        run("backup", self.data, self.root / "bad.zip", code=1)
        self.assertFalse((self.root / "bad.zip").exists())

    def test_v1_without_sites_preserves_existing_sites(self):
        (self.data / "plugins.json").write_bytes(b'{"sync":true}')
        pb.backup(self.data, self.archive)
        self.target.mkdir()
        existing = self.target / NAME
        raw = encode([SITE])
        existing.write_bytes(raw)
        self.assertNotIn(NAME, pb.preview(self.target, self.archive)["actions"])
        rollback = pb.restore(self.target, self.archive, confirm=True)["rollback"]
        self.assertEqual(existing.read_bytes(), raw)
        pb.restore(self.target, rollback, confirm=True)
        self.assertEqual(existing.read_bytes(), raw)

    def test_replacement_and_intervening_edit(self):
        self.file.write_bytes(b"[]")
        pb.backup(self.data, self.archive)
        original = encode([SITE])
        self.file.write_bytes(original)
        done = pb.restore(self.data, self.archive, confirm=True)
        self.assertEqual(done["actions"], {NAME: "replace"})
        self.assertEqual(self.file.read_bytes(), b"[]")
        self.file.write_bytes(b"[ ]")
        self.assertRaises(pb.ProfileError, pb.restore, self.data, done["rollback"], confirm=True)
        self.assertEqual(self.file.read_bytes(), b"[ ]")
        self.file.write_bytes(b"[]")
        pb.restore(self.data, done["rollback"], confirm=True)
        self.assertEqual(self.file.read_bytes(), original)

    def test_native_create_new_lock_is_temporary(self):
        self.file.write_bytes(encode([SITE]))
        with pb._locked(self.data, [NAME]):
            with self.assertRaises(OSError):
                self.lock.touch(exist_ok=False)
        self.assertFalse(self.lock.exists())
        pb.backup(self.data, self.archive)
        self.assertFalse(self.lock.exists())
        self.lock.write_bytes(b"other-writer")
        self.assertRaises(pb.ProfileError, pb.backup, self.data)
        self.assertRaises(pb.ProfileError, pb.restore, self.data, self.archive, confirm=True)
        self.assertEqual(doctor.library_sites(self.data)["status"], "warning")
        self.assertEqual(self.lock.read_bytes(), b"other-writer")
        self.assertFalse((self.data / "backups").exists())

    def test_strict_shape_size_and_aliases(self):
        rows = [dict(SITE, alias=str(i)) for i in range(32)]
        rows[0]["alias"] = "🎬" * 16
        raw = encode(rows).ljust(128 * 1024)
        self.assertEqual(pb._validate(NAME, raw), {"items": 32})
        for bad in (raw + b" ", encode(rows + [SITE]), b"", b"{", b"\xff", b"\xef\xbb\xbf[]", b"{}",
                    b'{"sites":[]}', b"[null]", b"[NaN]", b"[[]]", encode([SITE, dict(SITE, alias="家庭nas")]),
                    encode([SITE]).replace(b'"alias"', b'"ali\\u0061s":"login-secret","alias"')):
            self.assertRaises(pb.ProfileError, pb._validate, NAME, bad)
        for alias in ("", None, 1, " 🎬", "片库 ", "@", "/", "a:b", "a=b", "#", "?", "\\", "a\nb",
                      "x\u0080y", "a\u2028b", "\u202e", "\ufeff", "\ud800", "🎬" * 16 + "a"):
            with self.subTest(alias=repr(alias)):
                self.assertRaises(pb.ProfileError, pb._validate, NAME, json.dumps([dict(SITE, alias=alias)]).encode())
        for key in SITE:
            row = SITE.copy()
            row.pop(key)
            self.assertRaises(pb.ProfileError, pb._validate, NAME, encode([row]))
        for key in ("username", "password", "token", "cookie", "authorization", "Alias", "allow_loopback"):
            self.assertRaises(pb.ProfileError, pb._validate, NAME, encode([dict(SITE, **{key: "login-secret"})]))
        for flag in ("allow_private", "allow_http"):
            for value in (1, 0, "false", None, {}):
                self.assertRaises(pb.ProfileError, pb._validate, NAME, encode([dict(SITE, **{flag: value})]))

    def test_address_rules_and_utf16_limits(self):
        longest = "https://nas/" + ("a" * 255 + "/") * 7 + "b" * 244
        self.assertEqual(len(longest), 2048)
        for url in (longest, "https://nas", "http://nas:5005/dav/", "https://nas/我的 电影/",
                    "https://192.168.1.2:443/", "https://[fd01::2]:5006/Series%20A/", "https://片库.example/"):
            self.assertEqual(pb._validate(NAME, encode([dict(SITE, url=url, allow_http=True)])), {"items": 1})
        for url in (longest + "x", None, False, "", " https://nas", "file:///film", "http://nas:5005",
                    "https://@nas/", "https://u:p@nas/", "https://u%40nas/", "https://nas?", "https://nas/#",
                    "https://nas/?token=login-secret", "https://nas\\@hidden/", "https://nas:23", "https://nas:",
                    "https://nas:65536", "https://[::1]evil/", "https://[v1.nas]/", "https://bad host",
                    "https://127.1", "https://0x7f000001", "https://0127.0.0.1", "https://999.999.999.9"):
            with self.subTest(url=url):
                self.assertRaises(pb.ProfileError, pb._validate, NAME, encode([dict(SITE, url=url)]))
        for part in ("..", ".", "a//b", "/", "dir%2fnext", "%5C", "%2e.", "．．", "a／b", "a∕b", "%xz",
                     "%ff", "%00", "%23key", "%3ftoken", "%253Fx", "%25u002e", "%20x", "x.", "path;id=4",
                     "x\u202ey", "x%C2%80y", "x%E2%80%A8y", "x%EF%BB%BFy", "🎬" * 128, "a" * 256):
            with self.subTest(part=part):
                self.assertRaises(pb.ProfileError, pb._validate, NAME, encode([dict(SITE, url="https://nas/" + part)]))

    def test_corrupt_sites_stop_backup_restore_and_forged_archive(self):
        self.file.write_bytes(encode([SITE]))
        pb.backup(self.data, self.archive)
        damaged = encode([dict(SITE, username="login-secret")])
        self.file.write_bytes(damaged)
        self.assertRaises(pb.ProfileError, pb.backup, self.data)
        self.assertRaises(pb.ProfileError, pb.restore, self.data, self.archive, confirm=True)
        self.assertEqual(self.file.read_bytes(), damaged)
        self.assertFalse(self.lock.exists())
        self.assertFalse((self.data / "backups").exists())
        with zipfile.ZipFile(self.archive) as z:
            manifest = json.loads(z.read(pb.MANIFEST))
        manifest["files"][NAME] = pb._sha(damaged)
        with zipfile.ZipFile(self.archive, "w") as z:
            z.writestr(pb.MANIFEST, encode(manifest))
            z.writestr(NAME, damaged)
        self.assertRaises(pb.ProfileError, pb.preview, self.target, self.archive)
        self.assertRaises(pb.ProfileError, pb.restore, self.target, self.archive, confirm=True)
        self.assertFalse(self.target.exists())

    def test_doctor_read_only_redacted_and_link_safe(self):
        passed = doctor.result("ok", "")

        def check(status):
            before = {p: p.read_bytes() for p in self.data.iterdir()}
            with patch.object(doctor, "webview2", return_value=passed), \
                    patch.object(doctor, "browser_bridge", return_value=passed), \
                    patch.object(doctor, "_digest", side_effect=[doctor.MPV, doctor.YTDLP]), \
                    patch.object(doctor, "managed", return_value=passed):
                report = doctor.check(self.root, self.data)
            self.assertEqual(report["ok"], status == "ok")
            output = io.StringIO()
            with redirect_stdout(output):
                doctor.display(report)
                doctor.display(report, as_json=True)
            self.assert_private(output.getvalue())
            self.assertNotIn(self.root.name, output.getvalue())
            self.assertEqual(before, {p: p.read_bytes() for p in self.data.iterdir()})
            item = report["checks"]["library_sites"]
            self.assertEqual(item["status"], status)
            return item.get("items")

        self.assertEqual(check("ok"), 0)
        self.file.write_bytes(encode([SITE]))
        self.assertEqual(check("ok"), 1)
        for raw in (b"{", b"[]" + b" " * 131072, encode([dict(SITE, password="login-secret")]),
                    encode([dict(SITE, url="https://private-nas/?token=login-secret")])):
            self.file.write_bytes(raw)
            self.assertIsNone(check("error"))
        self.file.write_bytes(encode([SITE]))
        os.link(self.file, self.root / "outside")
        self.assertIsNone(check("error"))
        self.assertRaises(pb.ProfileError, pb.backup, self.data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
