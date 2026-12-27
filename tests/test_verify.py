"""Verify the test driver's isolation and incomplete run reporting without opening the desktop."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import verify


@unittest.skipIf(sys.version_info < (3, 13), "Acceptance driver requires Python 3.13")
class Driver(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.report = self.work / "checks.json"

    def test_each_group_has_commands_without_user_input(self):
        for group in verify.GROUPS:
            jobs = list(verify.programs(group, {"YQK_MPV": "mpv"}))
            self.assertTrue(jobs)
            self.assertEqual(len({job for job, _, _ in jobs}), len(jobs))
            for job, args, _ in jobs:
                self.assertNotIn("--input", args)
                self.assertNotIn("tests/test_browser.py", args)
                if group != "online":
                    self.assertFalse(set(args) & {"--online", "--bili"})
                for arg in args:
                    if arg.endswith((".py", ".cjs", ".mjs")):
                        self.assertTrue((verify.ROOT / arg).is_file(), arg)

    def test_preflight(self):
        z = self.work / "Yiqikan-Win64-UI-Test18.zip"
        with ZipFile(z, "w") as f:
            f.writestr(z.stem + "/desktop.json", "{}")
        sidecar = z.with_suffix(".zip.sha256")
        sidecar.write_text("0  " + z.name)
        with self.assertRaisesRegex(ValueError, "sha256"):
            verify.check_zip(z)
        sidecar.write_text(hashlib.sha256(z.read_bytes()).hexdigest() + "  " + z.name + "\n")
        with self.assertRaisesRegex(ValueError, "配置不匹配"):
            verify.stage(self.work, "dual", self.work, {})

    def test_dual_alone_stages_its_own_live_encoder(self):
        z = self.work / "Yiqikan-Win64-UI-Test18.zip"
        with ZipFile(z, "w") as f:
            f.writestr(z.stem + "/desktop.json", '{"windows":"dual"}')
            for filename in ("Yiqikan.exe", "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                             "WebView2Loader.dll", "app/mpv.exe", "app/yt-dlp.exe", "media/SyncCheck.mkv"):
                f.writestr(z.stem + "/" + filename, filename)
        z.with_suffix(".zip.sha256").write_text(hashlib.sha256(z.read_bytes()).hexdigest() + "  " + z.name)
        args = argparse.Namespace(groups=["dual"], dual=self.work, report=self.report, verbose=False)
        report = dict(sha256={}, results=[], complete=False)
        with patch.dict(os.environ, {"YQK_MPV": "external-player"}), redirect_stdout(io.StringIO()), patch.object(
                verify.subprocess, "run", return_value=verify.subprocess.CompletedProcess([], 0, "")) as run:
            self.assertTrue(verify.run(args, self.work / "stage", report))
        jobs = [c for c in run.call_args_list if "acceptance/test_desktop_live.py" in c.args[0]]
        self.assertEqual(len(jobs), 1)
        encoder = Path(jobs[0].kwargs["env"]["YQK_MPV"])
        self.assertEqual(encoder, self.work / "stage/app/mpv.exe")
        self.assertEqual(encoder.read_bytes(), b"app/mpv.exe")

    def drive(self, programs):
        report = dict(sha256={}, results=[], complete=False)
        with redirect_stdout(io.StringIO()), patch.object(verify, "programs", return_value=programs), patch.dict(
                os.environ, {"YQK_SOURCE": "private-demo", "PYTHONOPTIMIZE": "2"}):
            return verify.run(argparse.Namespace(groups=["core"], report=self.report, verbose=False),
                              self.work, report)

    def test_failures_and_skips_are_not_passes(self):
        jobs = [("skip", [*verify.PY, "-c", "print('OK (skipped=1)')"], {}),
                ("fail", [*verify.PY, "-c", "import sys;sys.exit(3)"], {}),
                ("next", [*verify.PY, "-c", "import os;assert __debug__ and not os.getenv('YQK_SOURCE')"], {})]
        self.assertFalse(self.drive(jobs))
        raw = self.report.read_text()
        self.assertNotIn("private-demo", raw)
        self.assertNotIn("skipped=1", raw)
        report = json.loads(raw)
        self.assertTrue(report["complete"])
        self.assertIsNone(report["running"])
        self.assertEqual([r["status"] for r in report["results"]], ["skipped", "failed", "passed"])

    def test_interruption(self):
        with self.assertRaises(KeyboardInterrupt), patch.object(verify.subprocess, "run", side_effect=KeyboardInterrupt):
            self.drive([("one", [*verify.PY, "-V"], {})])
        report = json.loads(self.report.read_text())
        self.assertFalse(report["complete"])
        self.assertEqual(report["running"]["name"], "one")

    def test_refuse_to_overwrite_existing_report(self):
        self.report.write_text("previous")
        with redirect_stderr(io.StringIO()), patch.object(
                sys, "argv", ["verify.py", "market", "--report", str(self.report)]), self.assertRaises(SystemExit):
            verify.main()
        self.assertEqual(self.report.read_text(), "previous")


if __name__ == "__main__":
    unittest.main()
