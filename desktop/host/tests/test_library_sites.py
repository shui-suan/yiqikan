"""Offline native favorites and privacy checks. No server, credentials or existing profile needed.

With --screens, run on an isolated non-input Windows desktop, like test_first_player.py.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path, help="exercise and capture the real WinForms UI")
    args = parser.parse_args()
    if args.screens:
        from test_startup_failure import require_private_desktop
        require_private_desktop()
        args.screens.mkdir(parents=True, exist_ok=True)
    host = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(host))
    import build

    lib = Path(os.environ.get("YQK_TEST_BIN") or host / "lib")
    with tempfile.TemporaryDirectory(prefix="yqk-library-") as temp:
        root = Path(temp) / "本机 收藏"
        root.mkdir()
        exe = root / "check.exe"
        refs = ["System.Drawing", "System.Windows.Forms", "System.Net.Http", "System.Web.Extensions"]
        subprocess.run([build.CSC, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                        "/main:LibraryChecks", "/out:" + str(exe), "/win32manifest:" + str(host / "src/app.manifest"),
                        *["/r:" + ref + ".dll" for ref in refs],
                        *["/r:" + str(lib / dll) for dll in build.DLLS[:2]],
                        *sorted((host / "src").glob("*.cs")), host / "tests/library_sites.cs"], check=True)
        subprocess.run([exe, str(args.screens.absolute()) if args.screens else ""],
                       cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    main()
