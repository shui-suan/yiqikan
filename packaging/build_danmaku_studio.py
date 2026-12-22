"""打包离线弹幕工坊，在临时目录验证随包插件，并输出 SHA-256。"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT / "tools/danmaku-studio"
NAME = "Yiqikan-Danmaku-Studio"
FILES = (
    ROOT / "LICENSE",
    STUDIO / "使用说明.txt",
    STUDIO / "弹幕工坊.html",
    STUDIO / "双行弹幕.yqk.json",
    STUDIO / "客厅大字.yqk.json",
)


def build(destination, check_ui=False):
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="studio-", dir=destination) as tmp:
        archive = Path(tmp) / (NAME + ".zip")
        with ZipFile(archive, "w") as z:
            # 只发布清单内的 UTF-8 文件，固定时间、权限和行尾，忽略本地生成物。
            for path in FILES:
                if not path.is_file() or path.resolve() != path:
                    raise ValueError(f"文件缺失或为链接：{path}")
                data = path.read_text(encoding="utf-8").encode("utf-8")
                info = ZipInfo(f"{NAME}/{path.name}")
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(archive) as z:
            if z.testzip() is not None:
                raise ValueError("工坊压缩包校验失败")
            z.extractall(tmp)
        folder = Path(tmp) / NAME
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", STUDIO / "tests/check_presets.py",
                        "--directory", folder], check=True, timeout=30)
        if check_ui:
            subprocess.run(["node", STUDIO / "tests/check_workshop.cjs", folder], check=True, timeout=60)

        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum = archive.with_suffix(".zip.sha256")
        checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
        os.replace(archive, destination / archive.name)
        os.replace(checksum, destination / checksum.name)
        print(destination / archive.name, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="产物目录，默认 dist/")
    parser.add_argument("--check-ui", action="store_true", help="另用无头 Edge 验证导出，需要 Node.js 和 playwright-core")
    args = parser.parse_args()
    build(args.out.resolve(), args.check_ui)
