"""Exercise only a new private registry tree. --package runs a trusted local native host."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import uuid
import winreg
import zipfile


@contextmanager
def registry():
    # Inject HKCU\Software\Yiqikan.Test.<nonce> as the complete registry root.
    name = "Yiqikan.Test." + uuid.uuid4().hex
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software", 0, winreg.KEY_WRITE | winreg.KEY_READ) as software:
        with winreg.CreateKey(software, name):
            pass
        try:
            yield name
        finally:
            def discard(parent, child):
                with winreg.OpenKey(parent, child, 0, winreg.KEY_WRITE | winreg.KEY_READ) as key:
                    while winreg.QueryInfoKey(key)[0]:
                        discard(key, winreg.EnumKey(key, 0))
                winreg.DeleteKey(parent, child)
            discard(software, name)


def stage(root, work, package):
    if package:
        expected = package.with_suffix(".zip.sha256").read_text(encoding="ascii").split()[0]
        with package.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("unexpected test ZIP")
        with zipfile.ZipFile(package) as z:
            z.extractall(work)
        return work / package.stem
    files = ("app/python/python.exe", "app/portable_config/scripts/yiqikan/native_host.py", "tools/extension/manifest.json")
    hashes = {}
    for name in files:
        file = work / name
        file.parent.mkdir(exist_ok=True, parents=True)
        if file.name == "manifest.json":
            shutil.copyfile(root / "extension/manifest.json", file)
        else:
            file.write_bytes(b"inert fixture")
        hashes[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    (work / "desktop.json").write_text('{"data":"data"}', encoding="utf8")
    (work / "tools/managed.json").write_text(json.dumps(dict(version=1, sha256=hashes)), encoding="utf8")
    return work


def hello(work):
    # The generated BAT must use its own Python, script and isolated runtime directory.
    request = dict(v=1, kind="req", id="test", type="hello", origin="entry:browser-ext", payload={})
    buf = json.dumps(request).encode()
    cmd = Path(os.environ["WINDIR"]) / "System32/cmd.exe"
    env = {k: v for k, v in os.environ.items() if not k.startswith("YQK_")}
    env.update(APPDATA=str(work), LOCALAPPDATA=str(work), USERPROFILE=str(work), HOME=str(work))
    proc = subprocess.run([cmd, "/d", "/c", "native_host.bat"], cwd=work / "app/browser-bridge", env=env,
                          input=struct.pack("<I", len(buf)) + buf, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW, timeout=15, check=True)
    n, = struct.unpack("<I", proc.stdout[:4])
    reply = json.loads(proc.stdout[4:4 + n])
    assert reply["ok"] and reply["id"] == "test" and reply["data"]["mode"] == "standby"
    assert (work / "data/native_host.log").is_file()
    print("PASS Native Messaging hello through the generated launcher with a portable ZIP")


def main():
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--package", type=Path, help="trusted local desktop ZIP with matching .sha256")
    args = opts.parse_args()
    host = Path(__file__).resolve().parents[1]
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="yqk-browser-link-") as temp:
        folder = Path(temp) / "便携 甲 & 乙"
        work = stage(host.parents[1], folder, args.package)
        libs = work if args.package else Path(os.environ.get("YQK_TEST_BIN") or host / "lib")
        target = Path(temp) / "check.exe"
        refs = ["System.Drawing", "System.Windows.Forms", "System.Net.Http", "System.Web.Extensions"]
        subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001", "/main:BrowserLinkChecks",
                        "/out:" + str(target), *["/r:" + n + ".dll" for n in refs],
                        *["/r:" + str(libs / ("Microsoft.Web.WebView2." + n + ".dll")) for n in ("Core", "WinForms")],
                        *sorted((host / "src").glob("*.cs")), host / "tests/browser_link.cs"], check=True)
        outside = Path(temp) / "sentinel"
        outside.write_bytes(b"preserved")
        directory = work / "app/browser-bridge"
        directory.mkdir()
        os.link(outside, directory / "native_host.bat")
        with registry() as name:
            subprocess.run([target, name], cwd=work, check=True, timeout=25)
        assert outside.read_bytes() == b"preserved"
        key = base64.b64decode(json.loads((work / "tools/extension/manifest.json").read_bytes())["key"])
        chrome_id = hashlib.sha256(key).hexdigest()[:32].translate(
            str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        manifest = json.loads((directory / "com.yiqikan.bridge.json").read_bytes())
        assert manifest["allowed_origins"] == ["chrome-extension://" + chrome_id + "/"]
        if args.package:
            hello(work)


if __name__ == "__main__":
    main()
