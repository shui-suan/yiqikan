import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import clean_test_dirs as tool


class Clean(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.folder = self.root / "yqk-check-ab12cd34"
        self.folder.mkdir()
        self.marker = self.folder / tool.MARKER
        self.marker.write_text(self.folder.name, encoding="ascii")
        (self.folder / "app").mkdir()
        (self.folder / "app/mpv.exe").touch()

    def age(self):
        for p in [self.folder,*self.folder.rglob("*")]:
            os.utime(p,(1000000000,1000000000))

    def command(self,*args):
        text = io.StringIO()
        with patch.object(tool.tempfile,"gettempdir",return_value=str(self.root)), \
                contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            tool.main(args)
        return text.getvalue()

    def test_opt_in_and_age(self):
        with self.assertRaises(SystemExit):
            self.command("--delete",self.folder.name)
        self.age()
        other = self.root / "yqk-user-data"
        other.mkdir()
        before = self.command()
        self.assertEqual(before,self.command("--dry-run"))
        self.assertNotIn(other.name,before)
        self.assertIn(self.folder.name,before)
        self.assertTrue(self.marker.exists())
        self.command("--delete",self.folder.name)
        self.assertTrue(other.exists())
        self.assertFalse(self.folder.exists())

    def test_no_unmarked_or_unexpected_entries(self):
        self.age()
        for arg in ("..",str(self.folder),"yqk-desktop-ab12cd34","yqk-check-../../","*",""):
            with self.assertRaises(SystemExit):
                self.command("--delete",arg)
        extra = self.folder/"media.txt"
        extra.touch()
        self.age()
        with self.assertRaises(SystemExit):
            self.command("--delete",self.folder.name)
        self.assertTrue(extra.exists())
        self.assertTrue((self.folder/"app/mpv.exe").exists())
        extra.unlink()
        self.marker.unlink()
        self.age()
        with self.assertRaises(SystemExit):
            self.command("--delete",self.folder.name)

    def test_hardlink(self):
        outside = self.root/"keep"
        outside.write_bytes(b"keep")
        os.link(outside,self.folder/"Yiqikan.exe")
        self.age()
        with self.assertRaises(SystemExit):
            self.command("--delete",self.folder.name)
        self.assertEqual(outside.read_bytes(),b"keep")


if __name__ == "__main__":
    unittest.main()
