"""First-run chooser on a private desktop. Network opt-in via --live only."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from test_startup_failure import require_private_desktop


def main():
    require_private_desktop()
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="also test downloading the pinned mpv + yt-dlp")
    parser.add_argument("--screens", type=Path, help="store first-run dialog screenshot")
    args = parser.parse_args()
    host = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(host))
    import build

    lib = Path(os.environ.get("YQK_TEST_BIN") or host / "lib")
    mpv = Path(os.environ.get("YQK_MPV") or host.parents[1] / "packaging/deps/mpv.exe")
    with tempfile.TemporaryDirectory(prefix="yqk-first-") as temp:
        root = Path(temp) / "便携 版"
        root.mkdir()
        exe = root / "check.exe"
        refs = ["System.Drawing", "System.Windows.Forms", "System.Net.Http", "System.Web.Extensions"]
        subprocess.run([build.CSC, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                        "/main:FirstPlayerChecks", "/out:" + str(exe),
                        *["/r:" + ref + ".dll" for ref in refs],
                        *["/r:" + str(lib / dll) for dll in build.DLLS[:2]],
                        *sorted((host / "src").glob("*.cs")), host / "tests/first_player.cs"], check=True)
        shutil.copyfile(mpv, Path(temp) / "mpv.exe")
        if args.screens:
            args.screens.mkdir(parents=True, exist_ok=True)
        subprocess.run([exe, "live" if args.live else "", str(args.screens.absolute()) if args.screens else ""],
                       cwd=root, check=True, timeout=400 if args.live else 30)


if __name__ == "__main__":
    main()
