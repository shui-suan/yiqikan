"""一起看本机个人资料备份。备份未加密，请妥善保管。"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT / "app/portable_config/scripts/yiqikan"
PACKAGED = (ROOT / "desktop.json").is_file() and (PORTABLE / "yqk").is_dir()
sys.path.insert(0, str(PORTABLE if PACKAGED else ROOT / "scripts/yiqikan"))
from yqk import profile_backup, queue_store  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("backup", "生成私密备份"), ("preview", "只读校验并预览影响"),
                            ("restore", "确认恢复并保留回滚备份")):
        cmd = commands.add_parser(name, help=help_text, allow_abbrev=False)
        cmd.add_argument("--data-dir", help="便携版默认使用安装目录下的 data，源码版使用 YQK_RUNTIME_DIR 或系统默认数据目录")
        if name == "backup":
            cmd.add_argument("archive", nargs="?", help="新 .zip 文件，默认存到数据目录下的 backups")
        else:
            cmd.add_argument("archive", help="本机备份 .zip 文件")
        if name == "restore":
            cmd.add_argument("--confirm", action="store_true", help="确认覆盖预览列出的目标")
            cmd.add_argument("--sha256", help="仅允许与预览摘要一致的备份")
    args = parser.parse_args(argv)
    root = args.data_dir
    if root is None:
        root = ROOT / "data" if PACKAGED else queue_store.default_data_dir()
    try:
        if args.command == "backup":
            result = profile_backup.backup(root, args.archive)
        elif args.command == "preview":
            result = profile_backup.preview(root, args.archive)
        else:
            result = profile_backup.restore(root, args.archive, confirm=args.confirm, sha256=args.sha256)
    except profile_backup.ProfileError as exc:
        result = {"error": str(exc)}
    except (OSError, ValueError):
        result = {"error": "无法读写，请检查本机路径、文件占用、读写权限和磁盘空间"}
    ok = "error" not in result
    print(json.dumps(dict(result, ok=ok), ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
