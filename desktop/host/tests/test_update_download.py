"""Run offline .NET Framework checks. Pass --live to also fetch the public v0.13.0 ZIP."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--live", action="store_true")
    live = args.parse_args().live
    host = Path(__file__).resolve().parents[1]
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="yqk-download-") as temp:
        exe = Path(temp) / "check.exe"
        subprocess.run([csc, "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                        "/r:System.Net.Http.dll", "/r:System.Web.Extensions.dll", "/out:" + str(exe),
                        host / "src/UpdateDownload.cs", host / "tests/update_download.cs"], check=True)
        subprocess.run([exe, *(["--live"] if live else [])], cwd=temp, check=True, timeout=390 if live else 25)
        assert list(Path(temp).iterdir()) == [exe], "download left temporary files"


if __name__ == "__main__":
    main()
