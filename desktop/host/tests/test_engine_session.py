"""Run the shipped WinForms player and bridge without WebView2 on an isolated desktop.

Set YQK_RELEASES to a trusted dual release folder. Optional --player accepts an
explicitly trusted local executable. The default covers moved mpv and fallback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packaging"))
from online.setup_media import local_player  # noqa: E402


def session(runner, folder, choice, fallback=False):
    # Each session starts from a clean profile. Never change an existing user profile.
    profile = folder / "data"
    profile.mkdir(exist_ok=True)
    setting = profile / "player.json"
    setting.write_text(json.dumps(choice, ensure_ascii=False), encoding="utf-8")
    mode = "fallback" if fallback else "local"
    print("Checking", choice["engine"], mode, flush=True)
    result = subprocess.run([runner, choice["engine"], mode], cwd=folder, timeout=85,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                            creationflags=subprocess.CREATE_NO_WINDOW)
    print(result.stdout.rstrip(), flush=True)
    result.check_returncode()
    assert f"PASS {choice['engine']} {mode}," in result.stdout
    assert json.loads(setting.read_text(encoding="utf-8")) == choice, "saved path changed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=Path, help="Trusted absolute local path to mpv, VLC, MPC-HC or MPC-BE")
    args = parser.parse_args()
    choice = local_player(args.player) if args.player else None
    archives = list(Path(os.environ["YQK_RELEASES"]).glob("*Win64*UI*.zip"))
    if len(archives) != 1:
        parser.error("YQK_RELEASES must contain exactly one dual Windows UI ZIP")
    archive, = archives
    digest = Path(str(archive) + ".sha256")
    if digest.exists():
        with archive.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == digest.read_text().split()[0]

    with tempfile.TemporaryDirectory(prefix="yqk-engine-") as tmp:
        root = Path(tmp).resolve()
        with zipfile.ZipFile(archive) as release:
            release.extractall(root)
        config, = root.glob("*/desktop.json")
        folder = config.parent
        settings = json.loads(config.read_text(encoding="utf-8-sig"))
        assert settings["windows"] == "dual" and settings["data"] == "data"
        assert settings["mpv"] == "app/mpv.exe" and (folder / "media/SyncCheck.mkv").is_file()
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        runner = root / "session.exe"
        subprocess.run([compiler, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                        "/out:" + str(runner), Path(__file__).with_name("engine_session.cs")], check=True)
        bundle = folder / "app/mpv.exe"
        moved = root / "本机 播放器" / "mpv.exe"
        moved.parent.mkdir()
        bundle.rename(moved)
        choice = choice or local_player(moved)
        session(runner, folder, choice)
        if choice["engine"] == "mpv":
            (folder / "data").rename(root / "previous-profile")
            moved.rename(bundle)
            session(runner, folder, {"engine": "mpv", "path": str(moved)}, fallback=True)


if __name__ == "__main__":
    main()
