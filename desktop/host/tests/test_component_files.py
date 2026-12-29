"""Test component downloads offline. --live fetches three pinned public binaries into TEMP."""
import argparse
import ast
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import _winapi


def main():
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--live", action="store_true")
    opts.add_argument("--offline", type=Path, help="directory of three pinned upstream component release files")
    args = opts.parse_args()
    live = args.live
    host = Path(__file__).resolve().parents[1]
    root = host.parents[1]
    setup = ast.parse((root / "packaging/online/setup_media.py").read_text(encoding="utf8"))
    pins = {n.targets[0].id: n.value.value for n in setup.body if isinstance(n, ast.Assign)
            and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant)}
    source = (host / "src/ComponentFiles.cs").read_text(encoding="utf8")
    for name in ("MPV", "MPV_SHA", "MPV_EXE", "YTDLP", "YTDLP_SHA"):
        assert pins[name].removeprefix("https://github.com/") in source, name
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="yqk-components-") as temp:
        work = Path(temp) / "测试 folder"
        app = work / "app"
        app.mkdir(parents=True)
        _winapi.CreateJunction(str(work), str(Path(temp) / "alias"))
        # Neither downloaded programs nor the fixtures under app/ are launched.
        (work / "outside").write_text("outside", encoding="ascii")
        os.link(work / "outside", app / "hold")
        os.link(work / "outside", work / "offline-link")
        _winapi.CreateJunction(str(app), str(work / "offline-junction"))
        if args.offline:
            (work / "fixtures").mkdir()
            for name in ("mpv-x86_64-20261210-git-afd386480c.7z", "yt-dlp.exe", "deno-x86_64-pc-windows-msvc.zip"):
                shutil.copyfile(args.offline / name, work / "fixtures" / name)
        tool = Path(os.environ.get("YQK_MPV") or root / "packaging/deps/mpv.exe").with_name("yt-dlp.exe")
        if tool.is_file():
            with tool.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == pins["YTDLP_SHA"]:
                    shutil.copyfile(tool, work / "valid.exe")
        exe = work / "check.exe"
        subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001", "/define:YQK_WORKER",
                        "/r:System.Net.Http.dll", "/r:System.Web.Extensions.dll", "/out:" + str(exe),
                        host / "src/Native.cs", host / "src/UpdateDownload.cs", host / "src/ComponentFiles.cs",
                        host / "tests/component_files.cs"], check=True)
        subprocess.run([exe, *(["--offline"] if args.offline else []), *(["--live"] if live else [])],
                       cwd=work, check=True, timeout=980 if live else 60)
        assert not list(app.glob(".component-*"))


if __name__ == "__main__":
    main()
