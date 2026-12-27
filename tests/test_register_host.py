"""Verify the portable native host without touching Chrome, Edge or the registry."""
import hashlib
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
import register_host as reg


class Register(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-reg-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.root = self.work / "本机 & 100%TEMP% !"
        self.dest = self.work / "manifest"
        self.scripts = self.root / "app/portable_config/scripts/yiqikan"
        self.scripts.mkdir(parents=True)
        (self.root / "app/python").mkdir()
        (self.root / "app/python/python.exe").touch()
        (self.root / "Yiqikan.exe").touch()
        (self.scripts / "native_host.py").touch()
        (self.root / "desktop.json").write_text('{"data":"data"}', encoding="utf-8")
        scope = patch.object(reg, "HERE", str(self.scripts))
        scope.start()
        self.addCleanup(scope.stop)

    def test_only_extension_id_from_manifest(self):
        manifest = json.loads((ROOT / "extension/manifest.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
        extension = "".join(chr(97 + int(x, 16)) for x in digest)
        self.assertEqual(reg.EXTENSION_IDS, [extension])
        fn = reg.write_host_files(self.dest, reg.EXTENSION_IDS, self.root)
        config = json.loads(Path(fn).read_text(encoding="utf-8"))
        self.assertEqual(config["allowed_origins"], ["chrome-extension://" + extension + "/"])
        self.assertEqual(config["name"], "com.yiqikan.bridge")
        script = Path(config["path"]).read_text(encoding="utf-8")
        self.assertIn("YQK_BROWSER_PORTABLE=1", script)
        self.assertIn("YQK_RUNTIME_DIR=", script)
        self.assertNotIn("%*", script)
        self.assertIn("%%TEMP%%", script)
        self.assertFalse((self.root / "data").exists())

    def test_regular_host_keeps_per_user_defaults(self):
        fn = reg.write_host_files(self.dest, reg.EXTENSION_IDS)
        config = json.loads(Path(fn).read_text(encoding="utf-8"))
        script = Path(config["path"]).read_text(encoding="utf-8")
        self.assertNotIn("YQK_RUNTIME_DIR=", script)
        self.assertIn('set "YQK_BROWSER_PORTABLE="', script)

    def test_reject_wrong_install_or_redirect_and_invalid_extension(self):
        for ids in ([], ["*"], ["a" * 32 + "\n"]):
            with self.assertRaises(ValueError):
                reg.write_host_files(self.dest, ids, self.root)
        with self.assertRaises(ValueError):
            reg.write_host_files(self.dest, reg.EXTENSION_IDS, self.work)
        (self.root / "desktop.json").write_text('{"data":"../other"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            reg.write_host_files(self.dest, reg.EXTENSION_IDS, self.root)
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_launcher_literal_path_and_arguments(self):
        # Exercise quoting in cmd without registry edits. Use this test interpreter.
        (self.scripts / "native_host.py").write_text(
            "import sys,os,json\nprint(json.dumps([os.environ['YQK_RUNTIME_DIR'], sys.argv]))\n",
            encoding="utf8")
        reg.write_host_files(self.dest, reg.EXTENSION_IDS, self.root)
        bat = self.dest / "native_host.bat"
        py = self.root / "app/python/python.exe"
        text = bat.read_text(encoding="utf8").replace(reg._batch_path(py), reg._batch_path(sys.executable))
        with bat.open("w", encoding="utf8", newline="\r\n") as f:
            f.write(text)
        run = subprocess.run([os.environ["COMSPEC"], "/d", "/v:on", "/c", bat.name, "unused"],
                             cwd=self.dest, capture_output=True, check=True, timeout=10)
        directory, args = json.loads(run.stdout)
        self.assertEqual(directory, str(self.root / "data"))
        self.assertEqual(args, [str(self.scripts / "native_host.py")])


if __name__ == "__main__":
    unittest.main()
