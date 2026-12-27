"""Compile and run isolated player settings checks, without windows or PATH lookups for mpv."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    host = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(host))
    import build

    mpv = Path(os.environ.get("YQK_MPV") or host.parents[1] / "packaging" / "deps" / "mpv.exe")
    if "YQK_MPV" in os.environ and not mpv.is_file():
        raise FileNotFoundError(mpv)
    with tempfile.TemporaryDirectory(prefix="yqk-choice-") as temp:
        root = Path(temp)
        exe = root / "check.exe"
        lib = Path(os.environ.get("YQK_TEST_BIN") or host / "lib")
        refs = ["System.Drawing", "System.Windows.Forms", "System.Net.Http", "System.Web.Extensions"]
        subprocess.run([build.CSC, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                        "/main:PlayerChoiceChecks", "/out:" + str(exe),
                        *["/r:" + ref + ".dll" for ref in refs],
                        *["/r:" + str(lib / dll) for dll in build.DLLS[:2]],
                        *sorted((host / "src").glob("*.cs")), host / "tests" / "player_choice.cs"], check=True)
        (root / "linked").mkdir()
        (root / "linked" / "mpv.exe").hardlink_to(exe)
        try:
            (root / "link").symlink_to(root / "linked", target_is_directory=True)
        except OSError:
            print("Skipped directory symlink check (requires Windows privilege)")
        subprocess.run([exe, str(mpv.absolute()) if mpv.is_file() else ""], cwd=temp, check=True, timeout=25)


if __name__ == "__main__":
    main()
