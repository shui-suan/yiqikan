"""Offline in-place upgrade and rollback checks. Only synthetic files under TEMP."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


MANIFEST = "tools/managed.json"
PREFIX = "Yiqikan-v1.1.0-Win64-Online/"
BINARIES = ("app/mpv.exe", "app/yt-dlp.exe")


def bundle(new, dual=True):
    config = dict(app_version="1.1.0" if new else "1.0.0", data="data", ui="interface", mpv="app/mpv.exe")
    if dual:
        config["windows"] = "dual"
    contents = {f: b"keep" for f in ("app/python/python.exe", "app/portable_config/mpv.conf", "tools/doctor.py")}
    contents["desktop.json"] = json.dumps(config).encode()
    contents["interface/index.html"] = contents["Yiqikan.exe"] = b"after" if new else b"before"
    if new:
        contents.update({f: b"added" for f in ("interface/new/page.js", "Setup.cmd", "setup_media.py")})
    else:
        contents["interface/old.js"] = b"obsolete"
    hashes = {k: sha256(v).hexdigest() for k, v in contents.items()}
    hashes.update({k: sha256(b"pinned media").hexdigest() for k in BINARIES})
    contents[MANIFEST] = json.dumps(dict(version=1, sha256=hashes)).encode()
    return contents


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and p.relative_to(folder).parts[0] != "backups"}


def run(exe, temp, case, extra=None):
    root = temp / "一起看 Test"
    work = root / "backups" / ("YQK-update-" + "a" * 32)
    work.mkdir(parents=True)
    original, update = bundle(False, case != "single"), bundle(True)
    protected = {k: b"local" for k in ("data/queue.json", "media/SyncCheck.mkv", "media/movie.mkv", "tools/local", *BINARIES)}
    if case == "missing binaries":
        for name in BINARIES:
            del protected[name]
    if case == "collision":
        protected["interface/new/page.js"] = b"mine"
    for name, data in (original | protected).items():
        dest = root / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
    if case == "junction":
        import _winapi
        outside = temp / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(root / "interface/new"))
    if case == "hardlink":
        os.link(root / "Yiqikan.exe", temp / "second")
    if case == "modified":
        (root / "interface/index.html").write_bytes(b"local edit")
    before = files(root)
    if case == "invalid content":
        update["Yiqikan.exe"] = b"wrong"
    if extra:
        # Give the forbidden entry a matching manifest too. Refusal must not
        # depend on a missing checksum or a mismatch with the inventory.
        update[extra] = b"extra"
        manifest = json.loads(update[MANIFEST])
        manifest["sha256"][extra] = sha256(update[extra]).hexdigest()
        update[MANIFEST] = json.dumps(manifest).encode()
    archive = work / "package.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED) as z:
        for name, data in update.items():
            entry = PREFIX + name
            if case == "symlink" and name == "interface/new/page.js":
                entry = ZipInfo(entry)
                entry.external_attr = 0o120777 << 16
            z.writestr(entry, data)
        z.writestr(PREFIX + "media/SyncCheck.mkv", b"new sample")
    digest = sha256(archive.read_bytes()).hexdigest() if case != "bad hash" else "0" * 64
    mode = "reject"
    if case in ("dual", "single", "missing binaries"):
        mode = "install"
    elif case in ("locked", "restart", "stage", "Program-before"):
        mode = case
    subprocess.run([exe, mode, digest], cwd=work, check=True, timeout=20)
    actual = files(root)
    if mode == "install":
        assert files(work / "Program-before") == original
        assert json.loads(actual["desktop.json"]) == json.loads(bundle(True, case != "single")["desktop.json"])
        inventory = json.loads(actual[MANIFEST])["sha256"]
        assert set(actual) == set(update) | set(protected)
        assert set(inventory) == (set(update) - {MANIFEST}) | set(BINARIES)
        for name in set(update) - {MANIFEST}:
            assert sha256(actual[name]).hexdigest() == inventory[name]
            if name != "desktop.json":
                assert actual[name] == update[name]
        assert all(actual[name] == data for name, data in protected.items())
    else:
        assert actual == before, case
    if case == "junction":
        assert not list(outside.iterdir())
    assert not (work / "escape").exists() and not (work / "stage/escape").exists()
    print("PASS", case, extra or "")


def main():
    host = Path(__file__).resolve().parents[1]
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="yqk-worker-test-") as d:
        exe = Path(d) / "check.exe"
        subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001", "/main:WorkerTests",
                        "/define:YQK_WORKER", "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll",
                        "/r:System.Windows.Forms.dll", "/out:" + str(exe), host / "src/Native.cs",
                        host / "src/UpdateWorker.cs", host / "tests/update_worker.cs"], check=True)
        for i, case in enumerate(("dual", "single", "missing binaries", "locked", "restart", "stage", "Program-before", "collision",
                                  "modified", "bad hash", "invalid content", "junction", "hardlink", "symlink")):
            run(exe, Path(d) / str(i), case)
        for i, name in enumerate(("../escape", "interface/../escape", "interface/aux.txt", "interface/demo:stream",
                                  "interface/demo.", "interface\\escape", "backups/other", "C:/escape",
                                  "data/history.json", "media/other.mkv", "interface/INDEX.HTML", *BINARIES)):
            run(exe, Path(d) / f"path{i}", "bad entry", name)


if __name__ == "__main__":
    main()
