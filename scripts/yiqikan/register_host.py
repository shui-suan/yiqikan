# -*- coding: utf-8 -*-
"""Tells Chrome and Edge where the native messaging host is.

    python register_host.py                  register
    python register_host.py --ext ID [...]   ... for an extension with another id
    python register_host.py --desktop ROOT  bind a portable desktop's data directory
    python register_host.py --remove         undo

Writes two small files into %LOCALAPPDATA%\\yiqikan and one registry value per
browser below HKEY_CURRENT_USER. No administrator rights needed.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from yqk.queue_store import default_data_dir  # noqa: E402

NAME = "com.yiqikan.bridge"
BROWSERS = {"Chrome": r"Software\Google\Chrome\NativeMessagingHosts",
            "Edge": r"Software\Microsoft\Edge\NativeMessagingHosts"}
# the id that belongs to "key" in the extension's manifest.json
EXTENSION_IDS = ["pjmkapoakjbehbmjiaifijhhhklkblna"]


def portable_data(folder):
    """Only the local portable installation containing this host can be bound."""
    root = Path(folder).resolve(strict=True)
    scripts = root / "app/portable_config/scripts/yiqikan"
    data = root / "data"
    if (root.anchor.startswith("\\\\") or Path(HERE).resolve() != scripts
            or not (root / "Yiqikan.exe").is_file() or not (scripts / "native_host.py").is_file()
            or not (root / "app/python/python.exe").is_file()
            or data.resolve() != data or (data.exists() and not data.is_dir())):
        raise ValueError("请从要关联的本机便携版目录运行登记工具")
    settings = root / "desktop.json"
    if settings.stat().st_size > 65536:
        raise ValueError("便携版设置文件过大")
    cfg = json.loads(settings.read_text(encoding="utf-8-sig"))
    if not isinstance(cfg, dict) or cfg.get("data") != "data":
        raise ValueError("请使用便携版默认 data 目录")
    return data


def _batch_path(value):
    value = str(value)
    if any(c in value for c in '"\r\n\0'):
        raise ValueError("本机组件路径无效")
    return value.replace("%", "%%")


def write_host_files(directory, ids, desktop=None):
    """Produce launcher and manifest without altering browser registration."""
    if not ids or not all(re.fullmatch("[a-p]{32}", item) for item in ids):
        raise ValueError("需要扩展 ID（32 个字母，在浏览器的扩展页面上能看到）")
    python = re.sub(r"pythonw\.exe$", "python.exe", sys.executable, flags=re.IGNORECASE)
    lines = ["@echo off", "setlocal DisableDelayedExpansion", "chcp 65001 >nul"]
    if desktop is not None:
        data = portable_data(desktop)
        python = data.parent / "app/python/python.exe"
        lines += ['set "YQK_RUNTIME_DIR=' + _batch_path(data) + '"', 'set "YQK_BROWSER_PORTABLE=1"']
    else:
        lines.append('set "YQK_BROWSER_PORTABLE="')
    # The browser supplies no arguments that the native host needs.
    lines.append('"%s" -I -B -u -X utf8 "%s"' % (
        _batch_path(python), _batch_path(Path(HERE) / "native_host.py")))
    d = Path(directory).resolve()
    d.mkdir(parents=True, exist_ok=True)
    bat = d / "native_host.bat"
    manifest = d / (NAME + ".json")
    descriptor = {"name": NAME, "description": "yiqikan bridge", "path": str(bat), "type": "stdio",
                  "allowed_origins": ["chrome-extension://%s/" % x for x in ids]}
    for file, text in ((bat, "\n".join(lines) + "\n"), (manifest, json.dumps(descriptor, indent=2))):
        with file.open("w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    return str(manifest)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('--desktop', metavar='ROOT', help='关联当前便携版安装目录')
    ap.add_argument("--ext", nargs="*", default=EXTENSION_IDS)
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args()
    if os.name != "nt":
        sys.exit("这个脚本只用于 Windows")
    import winreg

    if args.remove:
        for browser, key in BROWSERS.items():
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key + "\\" + NAME)
                print("已从 %s 取消登记" % browser)
            except FileNotFoundError:
                pass
        return

    try:
        manifest = write_host_files(default_data_dir(), args.ext, args.desktop)
    except (ValueError, OSError, RecursionError) as exc:
        ap.error(str(exc))
    for browser, key in BROWSERS.items():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + "\\" + NAME) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, manifest)
        print("已在 %s 登记" % browser)


if __name__ == "__main__":
    main()
