# -*- coding: utf-8 -*-
"""用 Windows 自带的 C# 编译器生成 bin/Yiqikan.exe，不需要装 Visual Studio。

    python build.py [输出文件夹]
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CSC = os.path.join(os.environ["WINDIR"], r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
DLLS = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll"]


def build(out):
    os.makedirs(out, exist_ok=True)
    lib = os.path.join(HERE, "lib")
    cmd = [CSC, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/warn:4", "/codepage:65001", "/utf8output",
           "/out:" + os.path.join(out, "Yiqikan.exe"), "/win32manifest:" + os.path.join(HERE, "src", "app.manifest"),
           "/r:System.Net.Http.dll", "/r:System.Web.Extensions.dll", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll"]
    cmd += ["/r:" + os.path.join(lib, d) for d in DLLS[:2]]
    cmd += sorted(glob.glob(os.path.join(HERE, "src", "*.cs")))
    # Only the host can launch this embedded, independent worker. It has no WebView
    # dependency and runs from the backup area, outside the files it replaces.
    with tempfile.TemporaryDirectory(prefix="yqk-worker-") as temp:
        worker = os.path.join(temp, "Updater.exe")
        subprocess.run([CSC, "/nologo", "/platform:x64", "/target:winexe", "/optimize+", "/codepage:65001",
                        "/define:YQK_WORKER", "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll",
                        "/r:System.Windows.Forms.dll", "/win32manifest:" + os.path.join(HERE, "src", "app.manifest"),
                        "/out:" + worker, os.path.join(HERE, "src", "Native.cs"),
                        os.path.join(HERE, "src", "UpdateWorker.cs")], check=True)
        r = subprocess.run(cmd + ["/resource:" + worker + ",Yiqikan.Updater"], capture_output=True)
    print(r.stdout.decode("utf-8", "replace").strip())
    if r.returncode:
        sys.exit("编译失败")
    for d in DLLS:
        shutil.copyfile(os.path.join(lib, d), os.path.join(out, d))
    return os.path.join(out, "Yiqikan.exe")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(build(os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "bin")))
