"""Offline packaging checks without any user configuration, binary downloads or registry access."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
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
        self.copy_pages()
        (self.work / "ui/market.css").unlink()
        with self.assertRaisesRegex(ValueError, "market.css"):
            build.check_pages(self.work)

    def test_backend_sources(self):
        folder = ROOT / "scripts/yiqikan"
        names = (build.HERE / "backend-files.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(names), len({name.casefold() for name in names}))
        self.assertTrue(all((folder / name).is_file() for name in names))
        self.assertEqual({str(p.relative_to(folder).as_posix()) for p in (folder / "yqk/market").glob("*.py")},
                         {p for p in names if p.startswith("yqk/market/")})

    @unittest.skipIf(sys.version_info < (3, 13), "Standalone server requires Python 3.13")
    def test_server_archive(self):
        build.make_server(self.work, ROOT / "scripts/yiqikan")
        with ZipFile(self.work / (build.SERVER + ".zip")) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(sorted(archive.namelist()), ["LICENSE", "yiqikan-room.pyz", "部署说明.txt"])
            self.assertEqual(archive.read("部署说明.txt"), (build.HERE / "secure-server-guide.txt").read_bytes())
            self.assertEqual(archive.read("yiqikan-room.pyz"), (self.work / "yiqikan-room.pyz").read_bytes())


if __name__ == "__main__":
    unittest.main()

