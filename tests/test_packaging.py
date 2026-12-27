"""Offline packaging checks without any user configuration, binary downloads or registry access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import build_desktop as build


class BuildInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yiqikan-build-check-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_real_guides(self):
        build.guide(build.HERE / "secure-server-guide.txt")
        build.guide(build.HERE / "desktop-network-guide.txt", desktop=True)

    def test_optional_deno_notice_and_offline_checks_match_component_pins(self):
        notice = "deno-LICENSE.txt"
        self.assertIn(notice, build.NOTICES)
        self.assertIn("MIT License", (build.HERE / "notices" / notice).read_text("utf-8"))
        self.assertNotIn("deno", (build.HERE / "runtime.sha256").read_text("ascii").lower())
        guide = (build.HERE / "online/first-run.txt").read_text("utf-8")
        self.assertIn(r"app\deno.exe", guide)
        self.assertIn(r"licenses\THIRD_PARTY.md", guide)
        notices = (build.HERE / "THIRD_PARTY.md").read_text("utf-8")
        host = (ROOT / "desktop/host/src/ComponentFiles.cs").read_text("utf-8")
        pin = host.split('new Pin("deno.exe",', 1)[1].split(");", 1)[0]
        version, path, archive, exe = re.findall(r'"([^"]+)"', pin)
        for text in (notice, f"Deno {version}", f"https://github.com/{path}", archive, exe):
            self.assertIn(text, notices)
        bridge = (ROOT / "scripts/yiqikan/yqk/components.py").read_text("utf-8")
        self.assertIn(f'DENO_SHA = "{exe}"', bridge)
        self.assertIn(f'DENO_VERSION = "{version}"', (ROOT / "tools/doctor.py").read_text("utf-8"))

    def test_app_version(self):
        folder = self.work / "yqk"
        folder.mkdir()
        common = folder / "common.py"
        common.write_text('APP_VERSION = "0.10.0"\nraise RuntimeError()', encoding="utf-8")
        self.assertEqual(build.app_version(self.work), "0.10.0")
        for invalid in ("Test18", "01.2.3", "1.0", "1.2.3-beta"):
            common.write_text("APP_VERSION = " + repr(invalid), encoding="utf-8")
            with self.assertRaises(ValueError):
                build.app_version(self.work)

    def test_online_name(self):
        self.assertEqual(build.online_name("v0.8.0"), "Yiqikan-v0.8.0-Win64-Online")
        for tag in ("", "../v1.0.0", "v0.8.0/test", "v0.8.0.zip", "v0x8x0"):
            with self.assertRaises(argparse.ArgumentTypeError):
                build.online_name(tag)

    @unittest.skipIf(sys.version_info < (3, 13), "Windows packages require Python 3.13")
    def test_online_version_and_guide(self):
        pins = {name: sha for sha, name in (line.split() for line in
                (build.HERE / "runtime.sha256").read_text(encoding="ascii").splitlines())}
        guide = build.guide(build.HERE / "desktop-network-guide.txt", desktop=True)
        with patch.object(build, "digest", side_effect=lambda p: pins[p.name]):
            online = build.prepare_online(self.work, guide)
            self.assertIn("Setup.cmd", online)
            self.assertIn(build.SERVER + ".zip", online)
            self.assertIn("从旧版迁移", online)
            self.assertNotIn("双击根目录的 Yiqikan.exe", online)
            cmd = (self.work / "Setup.cmd").read_bytes()
            self.assertIn(b"\r\n", cmd)
            self.assertNotIn(b"\r\r", cmd)
            pins["mpv.exe"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "mpv.exe"):
                build.prepare_online(self.work, guide)

    @unittest.skipIf(sys.version_info < (3, 13), "Installer uses embedded Python")
    def test_setup_validates_before_downloading_and_never_replaces_local_file(self):
        from online import setup_media as setup
        files = {name: hashlib.sha256(name.encode()).hexdigest() for name in setup.FILES}
        with patch.object(setup, "APP", self.work), patch.object(setup, "FILES", files), \
                patch.object(setup, "install") as install, patch("builtins.print"):
            ytdlp = self.work / "yt-dlp.exe"
            ytdlp.write_bytes(b"mismatch")
            self.assertEqual(setup.main(), 1)
            self.assertEqual(ytdlp.read_bytes(), b"mismatch")
            install.assert_not_called()
            ytdlp.write_bytes(ytdlp.name.encode())
            self.assertEqual(setup.main(), 0)
            install.assert_called_once_with(self.work / "mpv.exe")
            install.reset_mock()
            (self.work / "mpv.exe").write_bytes(b"mpv.exe")
            self.assertEqual(setup.main(), 0)
            install.assert_not_called()

    def test_old_title_or_archive_rejected(self):
        file = self.work / "guide.txt"
        for text in ("一起看 Old\n", "一起看 " + build.VERSION + "0\n"):
            file.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "标题"):
                build.guide(file)
        for archive in ("", "Yiqikan-Server-Test14.zip", build.SERVER + ".zip 和 Yiqikan-Server-Old.zip"):
            file.write_text("一起看 " + build.VERSION + "\n" + archive, encoding="utf-8-sig")
            with self.assertRaisesRegex(ValueError, "服务端"):
                build.guide(file, desktop=True)

    def copy_pages(self):
        for name in build.PAGES:
            source = build.DESKTOP / "app" / name
            target = self.work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        build.check_pages(self.work)

    def test_unlisted_preview_or_duplicate_reference_rejected(self):
        self.copy_pages()
        file = self.work / "index.html"
        initial = file.read_text(encoding="utf-8")
        for url in ("ui/mock-client.js", "client.js", "https://example.invalid/extra.js"):
            file.write_text(initial + '<script src="' + url + '"></script>', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "清单"):
                build.check_pages(self.work)

    def test_missing_packaged_page_rejected(self):
        for name in ("ui/market.css", "hall.html"):
            self.copy_pages()
            (self.work / name).unlink()
            with self.assertRaisesRegex(ValueError, name):
                build.check_pages(self.work)

    def test_cinema_layer_uses_listed_files_only(self):
        self.copy_pages()
        file = self.work / "hall.html"
        initial = file.read_text(encoding="utf-8")
        for url in ("ui/mock-client.js", "ui/hall-cast.js", "https://example.invalid/extra.js"):
            file.write_text(initial + '<script src="' + url + '"></script>', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hall.html"):
                build.check_pages(self.work)

    def test_host_sources_are_all_listed(self):
        folder = build.DESKTOP / "host/src"
        self.assertEqual({p.name for p in folder.glob("*.cs")},
                         {Path(n).name for n in build.HOST if n.endswith(".cs")})

    def test_portable_tools(self):
        build.stage_tools(self.work)
        tools = self.work / "tools"
        extension = tools / "extension"
        launcher = (tools / "备份个人资料.cmd").read_text("ascii")
        self.assertIn('backup_profile.py" backup', launcher)
        self.assertNotIn("--confirm", launcher)
        self.assertTrue((tools / "backup_profile.py").is_file())
        self.assertTrue((tools / "PROFILE_BACKUP.md").is_file())
        cmd = (tools / "诊断与修复.cmd").read_text("ascii")
        self.assertIn('doctor.py" interactive', cmd)
        self.assertNotIn("--confirm", cmd)
        self.assertNotIn("%*", cmd)
        for rel in ("tools/doctor.py", "tools/DOCTOR.md", "安利票根工坊.html", "像素工坊.html"):
            self.assertTrue((self.work / rel).is_file(), rel)
        import re
        config = json.loads((extension / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue((extension / config["background"]["service_worker"]).is_file())
        self.assertTrue((extension / config["side_panel"]["default_path"]).is_file())
        for path in extension.iterdir():
            if path.suffix not in (".html", ".js"):
                continue
            for rel in re.findall(r"""(?:from\s+|src=|href=)["'](?:\./)?([\w.-]+\.(?:js|css))["']""",
                                  path.read_text(encoding="utf-8")):
                self.assertTrue((extension / rel).is_file(), (path, rel))

    def test_managed_inventory_is_relative_and_excludes_user_content(self):
        for name in ("tools/doctor.py", "app/mpv.exe", "像素工坊.html", "media/SyncCheck.mkv",
                     "data/queue.json", "backups/old.py"):
            target = self.work / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"fixture")
        manifest = self.work / "tools/managed.json"
        build.write_manifest(self.work)
        initial = manifest.read_bytes()
        expected = dict.fromkeys(("tools/doctor.py", "app/mpv.exe", "像素工坊.html"),
                                 hashlib.sha256(b"fixture").hexdigest())
        self.assertEqual(json.loads(initial), {"version": 1, "sha256": expected})
        build.write_manifest(self.work)
        self.assertEqual(initial, manifest.read_bytes())

    def test_backend_sources(self):
        folder = ROOT / "scripts/yiqikan"
        names = (build.HERE / "backend-files.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(names), len({name.casefold() for name in names}))
        self.assertTrue(all((folder / name).is_file() for name in names))
        self.assertEqual({p.relative_to(folder).as_posix() for p in (folder / "yqk").rglob("*.py")},
                         {p for p in names if p.startswith("yqk/") and p.endswith(".py")})

    def test_staged_desktop_backend_loads_without_checkout(self):
        # Exercising the development tree can hide a missing module in the
        # portable package. Only the allowlisted files may satisfy imports.
        folder = ROOT / "scripts/yiqikan"
        build.stage_backend(folder, self.work)
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c",
             "import importlib, pkgutil, sys\n"
             "sys.path.insert(0, sys.argv[1])\n"
             "import yiqikan_companion, yqk\n"
             "for module in pkgutil.walk_packages(yqk.__path__, 'yqk.'):\n"
             "    importlib.import_module(module.name)\n", str(self.work)],
            cwd=self.work, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipIf(sys.version_info < (3, 13), "Standalone server requires Python 3.13")
    def test_server_archive(self):
        build.make_server(self.work, ROOT / "scripts/yiqikan")
        executable = self.work / "yiqikan-room.pyz"
        version = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); from yqk.common import APP_VERSION; print(APP_VERSION)",
             str(executable)], text=True).strip()
        help_text = subprocess.check_output(
            [sys.executable, "-I", "-B", "-X", "utf8", str(executable), "--help"], encoding="utf-8")
        self.assertIn("一起看 v" + version + " 加密房间服务", help_text)
        with ZipFile(self.work / (build.SERVER + ".zip")) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(sorted(archive.namelist()), ["LICENSE", "yiqikan-room.pyz", "部署说明.txt"])
            self.assertEqual(archive.read("部署说明.txt"), (build.HERE / "secure-server-guide.txt").read_bytes())
            self.assertEqual(archive.read("yiqikan-room.pyz"), (self.work / "yiqikan-room.pyz").read_bytes())


if __name__ == "__main__":
    unittest.main()
