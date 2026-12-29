"""Create a deterministic, offline plugin developer kit and smoke-test it in isolation."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
KIT = "Yiqikan-Plugin-Kit-API1"
TEMPLATES = ("break", "danmaku", "seekbar", "wavebar", "theme", "avatar", "audio", "subtitle", "video")
FILES = (
    "docs/AVATAR.md", "docs/BRIDGE_PROTOCOL.md", "docs/PROTOCOL.md", "market/avatar.schema.json",
    "LICENSE", "docs/MARKET.md", "market/README.md", "market/index.json", "market/index.v2.json", "market/index.v3.json",
    *(f"market/templates/{kind}.yqk.json" for kind in TEMPLATES),
    "tools/avatar_studio.html", "tools/avatar_example.py", "tools/avatar_duo.py", "tools/avatar_quartet.py",
    "scripts/yiqikan/yqk/avatar.py",
    "tools/build_market.py", "scripts/yiqikan/yqk/__init__.py", "scripts/yiqikan/yqk/common.py",
    "scripts/yiqikan/yqk/market/__init__.py", "scripts/yiqikan/yqk/market/schema.py",
)


def run(directory, *args):
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "tools/build_market.py", *args],
                   cwd=directory, check=True, timeout=30)


def build(destination):
    run(ROOT, "--check")
    # Source entries have passed the exact-depth/type/size checks in build_market.
    names = list(FILES)
    names.extend(p.relative_to(ROOT).as_posix() for p in
                 (ROOT / "market/packages").glob("*/*.yqk.json"))
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="devkit-", dir=destination) as work:
        folder = Path(work)
        archive = folder / (KIT + ".zip")
        with ZipFile(archive, "w") as z:
            for name in sorted(names):
                path = ROOT / name
                if not path.is_file() or path.is_symlink():
                    raise ValueError(f"Missing or linked file: {name}")
                info = ZipInfo(KIT + "/" + name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                data = path.read_bytes().replace(b"\r\n", b"\n")
                z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(archive) as z:
            if z.testzip() is not None:
                raise ValueError("Kit ZIP did not pass the integrity check")
            z.extractall(folder)
        out = folder / KIT
        run(out, "--check", "--against", "market/index.v3.json")
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "tools/avatar_example.py",
                        "guest.png", "--character", "capybara"], cwd=out, check=True, timeout=30)
        for kind in TEMPLATES:
            pid = "studio." + kind
            art = ("--png", "guest.png") if kind == "avatar" else ()
            run(out, "--root", "trial", "--new", kind, "--id", pid, "--name", kind, "--author", "Studio", *art)
            run(out, "--validate", f"trial/packages/{pid}/1.0.0.yqk.json")
        run(out, "--root", "trial")
        run(out, "--root", "trial", "--check")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        sums = archive.with_suffix(".zip.sha256")
        sums.write_bytes((digest + "  " + archive.name + "\n").encode("ascii"))
        os.replace(archive, destination / archive.name)
        os.replace(sums, destination / sums.name)
        print(destination / archive.name, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    build(parser.parse_args().out.resolve())
