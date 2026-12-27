"""Verify the test driver's isolation and incomplete run reporting without opening the desktop."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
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
                verify, "run_program", return_value=verify.subprocess.CompletedProcess([], 0, "")) as run:
            self.assertTrue(verify.run(args, self.work / "stage", report))
        jobs = [c for c in run.call_args_list if "acceptance/test_desktop_live.py" in c.args[0]]
        self.assertEqual(len(jobs), 1)
        encoder = Path(jobs[0].kwargs["env"]["YQK_MPV"])
        self.assertEqual(encoder, self.work / "stage/app/mpv.exe")
        self.assertEqual(encoder.read_bytes(), b"app/mpv.exe")

    def test_portable_browser_copy_stays_in_driver_stage(self):
        args = argparse.Namespace(groups=["player"], dual=self.work, report=self.report, verbose=False)
        report = dict(sha256={}, results=[], complete=False)
        jobs = [("native_host", ["stub"], {}), ("other", ["next"], {})]
        with redirect_stdout(io.StringIO()), patch.object(verify, "stage"), patch.object(
                verify, "programs", return_value=jobs), patch.object(
                verify, "run_program", return_value=subprocess.CompletedProcess([], 0, "")) as run:
            self.assertTrue(verify.run(args, self.work, report))
        native, other = run.call_args_list
        self.assertTrue(native.kwargs["browser"])
        self.assertFalse(other.kwargs["browser"])
        for key in ("TMPDIR", "TEMP", "TMP"):
            self.assertEqual(native.kwargs["env"][key], str(self.work))
            self.assertEqual(other.kwargs["env"].get(key), os.getenv(key))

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
        with self.assertRaises(KeyboardInterrupt), patch.object(verify, "run_program", side_effect=KeyboardInterrupt):
            self.drive([("one", [*verify.PY, "-V"], {})])
        report = json.loads(self.report.read_text())
        self.assertFalse(report["complete"])
        self.assertEqual(report["running"]["name"], "one")

    def test_program_timeout_is_a_failure_but_does_not_stop_reporting(self):
        with patch.object(verify, "run_program", side_effect=[
                subprocess.TimeoutExpired(["timeout"], 1), subprocess.CompletedProcess([], 0, "")]):
            self.assertFalse(self.drive([("slow", ["timeout"], {}), ("next", ["ok"], {})]))
        report = json.loads(self.report.read_text())
        self.assertTrue(report["complete"])
        self.assertEqual([r["status"] for r in report["results"]], ["timeout", "passed"])
        self.assertIsNone(report["results"][0]["exit"])

    @unittest.skipUnless(os.name == "nt", "Windows job objects")
    def test_job_cleanup_after_success_failure_and_timeout(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        # The child inherits stdout and would outlive a finished test driver.
        # Poll the process via a real handle, never send a signal by PID.
        child = self.work / "child"
        code = """import subprocess, sys, time
flags = subprocess.CREATE_BREAKAWAY_FROM_JOB if sys.argv[2] == 'browser' else 0
p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], creationflags=flags)
with open(sys.argv[1], 'w') as f:
    f.write(str(p.pid))
if sys.argv[2] == 'timeout':
    time.sleep(30)
sys.exit(0 if flags else int(sys.argv[2]))
"""
        for mode in ("0", "3", "timeout", "browser"):
            with self.subTest(mode=mode):
                child.unlink(missing_ok=True)
                cmd = [*verify.PY, "-c", code, str(child), mode]
                kwargs = dict(env=os.environ.copy(), cwd=self.work, timeout=2, browser=mode == "browser")
                if mode == "timeout":
                    with self.assertRaises(subprocess.TimeoutExpired):
                        verify.run_program(cmd, **kwargs)
                else:
                    self.assertEqual(verify.run_program(cmd, **kwargs).returncode, 3 if mode == "3" else 0)
                handle = kernel.OpenProcess(0x100000, False, int(child.read_text()))
                if handle:
                    try:
                        self.assertEqual(kernel.WaitForSingleObject(wintypes.HANDLE(handle), 0), 0)
                    finally:
                        kernel.CloseHandle(wintypes.HANDLE(handle))
                else:
                    self.assertEqual(ctypes.get_last_error(), 87)  # No such PID

    @unittest.skipUnless(os.name == "nt", "Windows job objects")
    def test_job_setup_failure_never_starts_unowned_program(self):
        sentinel = self.work / "unexpected"
        with patch("windows_job.assign", return_value=0), self.assertRaises(OSError):
            verify.run_program([*verify.PY, "-c", "open('unexpected', 'w').close()"],
                               env=os.environ.copy(), cwd=self.work, timeout=2)
        self.assertFalse(sentinel.exists())

    def test_refuse_to_overwrite_existing_report(self):
        self.report.write_text("previous")
        with redirect_stderr(io.StringIO()), patch.object(
                sys, "argv", ["verify.py", "market", "--report", str(self.report)]), self.assertRaises(SystemExit):
            verify.main()
        self.assertEqual(self.report.read_text(), "previous")


if __name__ == "__main__":
    unittest.main()
