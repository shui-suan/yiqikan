"""List leftover local Yiqikan test runs. No changes unless --delete NAME is explicit."""
import argparse
from pathlib import Path
import re
import stat
import tempfile
import time

NAME = re.compile(r"yqk-(?:check|desktop|upgrade|multi|seekbar|market-ux|library|bookmarks|undo)-[a-z0-9_]{8}")
MARKER = ".yiqikan-verify-v1"
FILES = {
    MARKER, "Yiqikan.exe", "Microsoft.Web.WebView2.Core.dll",
    "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll",
    "app/mpv.exe", "app/yt-dlp.exe", "media/SyncCheck.mkv",
}
DIRS = {"app", "media"}


def safe_entry(path, directory, cutoff=None):
    info = path.lstat()
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (cutoff is not None and info.st_mtime > cutoff)):
        return False
    if directory:
        return stat.S_ISDIR(info.st_mode) and not path.is_mount()
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def plan(root, name):
    """Never recurse through arbitrary content. Legacy runs are list-only."""
    if not name.startswith("yqk-check-") or not NAME.fullmatch(name):
        return None
    path = root / name
    cutoff = time.time() - 48 * 3600
    if not safe_entry(path, True, cutoff) or path.resolve(strict=True).parent != root:
        return None
    marker = path / MARKER
    if (not marker.exists() or not safe_entry(marker, False, cutoff)
            or marker.stat().st_size != len(name) or marker.read_bytes() != name.encode("ascii")):
        return None
    dirs, files = [], []
    for child in path.iterdir():
        if child.name in DIRS:
            if not safe_entry(child, True, cutoff):
                return None
            dirs.append(child)
            files.extend(child.iterdir())
        elif child != marker:
            files.append(child)
    for item in files:
        if (item.relative_to(path).as_posix() not in FILES or not safe_entry(item, False, cutoff)
                or item.resolve(strict=True) != item):
            return None
    return files, dirs, marker


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只列出候选，默认行为")
    mode.add_argument("--delete", metavar="NAME", help="仅清理指定的、已标记并闲置 48 小时的验收目录")
    args = parser.parse_args(argv)
    root = Path(tempfile.gettempdir()).resolve(strict=True)
    if (not safe_entry(root, True) or root == Path.home().resolve()
            or root == Path.cwd().resolve() or str(root).startswith("\\\\")):
        parser.error("临时目录不可用")
    if args.delete is None:
        for path in sorted(root.iterdir()):
            if not NAME.fullmatch(path.name):
                continue
            try:
                if safe_entry(path, True):
                    print(path.name, "可清理" if plan(root, path.name) else "仅列出")
            except OSError:
                continue
        return
    try:
        jobs = plan(root, args.delete)
        if not jobs:
            parser.error("拒绝清理。请核对名称、验收标记、文件清单与最后写入时间")
        files, dirs, marker = jobs
        for f in files:
            if not safe_entry(f, False) or f.resolve(strict=True) != f:
                parser.error("文件已改变")
            f.unlink()
        for d in dirs:
            d.rmdir()
        marker.unlink()
        marker.parent.rmdir()
        print(args.delete, "已清理")
    except OSError:
        parser.error("目录已改变或仍在使用，已停止清理")


if __name__ == "__main__":
    main()
