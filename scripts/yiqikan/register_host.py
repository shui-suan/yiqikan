# -*- coding: utf-8 -*-
"""Tells Chrome and Edge where the native messaging host is.

    python register_host.py                  register
    python register_host.py --ext ID [...]   ... for an extension with another id
    python register_host.py --remove         undo

Writes two small files into %LOCALAPPDATA%\\yiqikan and one registry value per
browser below HKEY_CURRENT_USER. No administrator rights needed.
"""
import argparse
import json
import os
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


def main():
    ap = argparse.ArgumentParser()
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

    if not args.ext or any(not re.match(r"^[a-p]{32}$", x) for x in args.ext):
        sys.exit("需要扩展的 ID（32 个字母，在浏览器的扩展页面上能看到）：python register_host.py --ext 扩展ID")
    d = default_data_dir()
    os.makedirs(d, exist_ok=True)
    python = re.sub(r"pythonw\.exe$", "python.exe", sys.executable, flags=re.IGNORECASE)
    bat = os.path.join(d, "native_host.bat")
    with open(bat, "w", encoding="utf-8", newline="\r\n") as f:
        f.write('@echo off\nchcp 65001 >nul\n"%s" -u "%s" %%*\n' % (python, os.path.join(HERE, "native_host.py")))
    manifest = os.path.join(d, NAME + ".json")
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump({"name": NAME, "description": "yiqikan bridge", "path": bat, "type": "stdio",
                   "allowed_origins": ["chrome-extension://%s/" % x for x in args.ext]}, f, ensure_ascii=False, indent=2)
    for browser, key in BROWSERS.items():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + "\\" + NAME) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, manifest)
        print("已在 %s 登记" % browser)


if __name__ == "__main__":
    main()
