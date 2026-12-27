"""Offline Windows setup tests. Use only temporary app and data directories."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
from online import setup_media as setup


@unittest.skipIf(sys.version_info < (3, 13), "Installer uses embedded Python")
class SetupEngines(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="yiqikan-setup-")))
        self.app = self.root / "app"
        self.app.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.config = self.data / "player.json"
        self.players = self.root / "本机 播放器"
        self.players.mkdir()
        self.enterContext(patch.object(setup, "APP", self.app))
        self.enterContext(patch.object(setup, "FILES", {
            name: hashlib.sha256(name.encode()).hexdigest() for name in setup.FILES}))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch.dict(os.environ, {"PATH": str(self.players), "ProgramFiles": "",
                                                  "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}))
        self.download = self.enterContext(patch.object(setup, "download", side_effect=self.fetch))

    def fetch(self, url, dest):
        self.assertEqual(url, setup.YTDLP)
        dest.write_bytes(b"yt-dlp.exe")

    def player(self, name):
        # A real PE header for GetBinaryTypeW, never run as a player.
        return Path(shutil.copyfile(sys.executable, self.players / name))

    def test_confirmed_local_players_skip_mpv_and_reuse_download(self):
        history = self.data / "history.json"
        history.write_bytes(b"unchanged")
        with patch.object(subprocess, "run") as run:
            for name, kind in setup.PLAYERS.items():
                if kind == "mpv":
                    continue
                path = self.player(name)
                self.assertEqual(setup.main(["--no-pause", "--trust-player", str(path)]), 0)
                saved = {"engine": kind, "path": str(path)}
                self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), saved)
                self.assertEqual(setup.main(["--no-pause"]), 0)
            run.assert_not_called()
        self.download.assert_called_once()
        self.assertFalse((self.app / "mpv.exe").exists())
        self.assertEqual(history.read_bytes(), b"unchanged")

    def test_discovery_requires_confirmation_and_ignores_current_directory(self):
        path = self.player("mpv.exe")
        vlc = self.root / "VideoLAN/VLC/vlc.exe"
        vlc.parent.mkdir(parents=True)
        shutil.copyfile(sys.executable, vlc)
        with patch.dict(os.environ, {"ProgramFiles": str(self.root), "PATH": os.pathsep.join(
                ["", ".", str(self.players), str(self.players)])}), patch.object(subprocess, "run") as run:
            self.assertEqual([x["path"] for x in setup.discover()], [str(vlc), str(path)])
            with patch("builtins.input", side_effect=["2", "n"]):
                self.assertEqual(setup.main(["--choose"]), 1)
            with patch("builtins.input", side_effect=["p", f'"{vlc}"', "y"]):
                self.assertEqual(setup.main(["--choose"]), 0)
            run.assert_not_called()
        self.assertEqual(setup.read_choice(self.config)["engine"], "vlc")

    def test_reject_old_or_unknown_mpv_before_download_or_save(self):
        path = self.player("mpv.exe")
        for text in (b"mpv v0.37.0", b"mpv 0.9.0", b"mpv 0.3800", b"unknown"):
            with self.subTest(text=text), patch.object(subprocess, "run", return_value=
                    subprocess.CompletedProcess([], 0, stdout=text)) as run:
                self.assertEqual(setup.main(["--trust-player", str(path)]), 1)
                self.assertEqual(run.call_args.args[0][-1], "--version")
                self.assertEqual(run.call_count, 1)
                self.assertFalse(self.config.exists())
        self.download.assert_not_called()

    def test_missing_options_and_timeout_leave_previous_choice_intact(self):
        path = self.player("mpv.exe")
        previous = {"engine": "vlc", "path": str(self.player("vlc.exe"))}
        self.config.write_text(json.dumps(previous), encoding="utf-8")
        with patch.object(subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, stdout=b"mpv 0.38.0"),
                subprocess.CompletedProcess([], 0, stdout=b" --wid Integer\n"),
                subprocess.TimeoutExpired("mpv", 8)]) as run:
            for _ in range(2):
                self.assertEqual(setup.main(["--trust-player", str(path)]), 1)
            self.assertEqual(run.call_count, 3)
        self.assertEqual(setup.read_choice(self.config), previous)
        self.download.assert_not_called()

    def test_recheck_after_confirmation_and_before_saving(self):
        path = self.player("mpv.exe")

        def confirm(prompt):
            if "[y/N]" not in prompt:
                return "1"
            path.unlink()
            return "y"

        with patch("builtins.input", side_effect=confirm), patch.object(subprocess, "run") as run:
            self.assertEqual(setup.main(["--choose"]), 1)
            run.assert_not_called()
        self.download.assert_not_called()
        path = self.player("vlc.exe")

        def concurrent_change(url, dest):
            self.fetch(url, dest)
            self.config.write_bytes(b'{"engine":"mpc-hc","path":"other"}')

        self.download.side_effect = concurrent_change
        self.assertEqual(setup.main(["--trust-player", str(path)]), 1)
        self.assertEqual(self.config.read_bytes(), b'{"engine":"mpc-hc","path":"other"}')

    def test_pinned_files_checked_before_probe_and_before_commit(self):
        path = self.player("mpv.exe")
        with patch.object(subprocess, "run") as run:
            for name in setup.FILES:
                dest = self.app / name
                dest.write_bytes(b"wrong")
                self.assertEqual(setup.main(["--trust-player", str(path)]), 1)
                self.assertEqual(dest.read_bytes(), b"wrong")
                dest.unlink()
            run.assert_not_called()
        self.download.assert_not_called()
        self.download.side_effect = lambda url, dest: dest.write_bytes(b"wrong")
        self.assertEqual(setup.main(["--trust-player", str(self.player("vlc.exe"))]), 1)
        self.assertFalse(self.config.exists())
        self.assertFalse((self.app / "yt-dlp.exe").exists())

    def test_switch_to_bundled_only_after_success(self):
        path = self.player("vlc.exe")
        self.assertEqual(setup.main(["--trust-player", str(path)]), 0)
        with patch.object(setup, "install", side_effect=OSError()) as install:
            self.assertEqual(setup.main(["--bundled"]), 1)
            install.assert_called_once_with(self.app / "mpv.exe")
        self.assertTrue(self.config.exists())
        (self.app / "mpv.exe").write_bytes(b"mpv.exe")
        self.assertEqual(setup.main(["--bundled"]), 0)
        self.assertFalse(self.config.exists())

    def test_reject_unsafe_choices_and_invalid_saved_config(self):
        linked = self.player("vlc.exe")
        os.link(linked, self.players / "other.exe")
        with patch.object(subprocess, "run") as run:
            for path in ("mpv.exe", r"\\server\share\mpv.exe", r"\\?\C:\test\mpv.exe",
                         r"C:\test:alt\mpv.exe", str(linked), str(self.player("custom.exe")),
                         str(self.app / "mpv.exe"), str(self.players / ".." / "mpv.exe")):
                self.assertEqual(setup.main(["--trust-player", path]), 1)
            self.config.write_bytes(b'{"keep":"unknown data"}')
            self.assertEqual(setup.main(["--bundled"]), 1)
            self.assertEqual(self.config.read_bytes(), b'{"keep":"unknown data"}')
            run.assert_not_called()
        self.download.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows PE check")
    def test_reject_non_executable(self):
        path = self.players / "vlc.exe"
        path.write_bytes(b"MZinvalid")
        self.assertEqual(setup.main(["--trust-player", str(path)]), 1)
        self.assertFalse(self.config.exists())

    def test_reject_linked_player_directory(self):
        self.player("vlc.exe")
        link = self.root / "linked"
        try:
            link.symlink_to(self.players, target_is_directory=True)
        except OSError:
            # Standard Win32 users generally lack symlink privileges. A
            # directory junction exercises the same reparse-point guard.
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(self.players), str(link))
        self.assertEqual(setup.main(["--trust-player", str(link / "vlc.exe")]), 1)
        self.download.assert_not_called()

    @unittest.skipUnless(os.name == "nt" and os.getenv("YIQIKAN_TEST_MPV"), "Opt in with pinned YIQIKAN_TEST_MPV")
    def test_real_mpv_with_mocked_download(self):
        path = Path(os.environ["YIQIKAN_TEST_MPV"])
        setup.verify(path, setup.MPV_EXE)
        self.assertEqual(setup.main(["--trust-player", str(path)]), 0)
        self.assertEqual(setup.read_choice(self.config), {"engine": "mpv", "path": str(path)})
        with patch.object(subprocess, "run") as run:
            self.assertEqual(setup.main(["--no-pause"]), 0)
            run.assert_not_called()
        self.download.assert_called_once()
        self.assertFalse((self.app / "mpv.exe").exists())


if __name__ == "__main__":
    unittest.main()
