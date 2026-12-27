"""Exercise the shipped offline tools with a synthetic profile, never an installed player."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

from verify import check_zip


def test_portable(root):
    tools = root / "tools"
    data = root / "data"
    installed = data / "market/installed.json"
    python = [str(root / "app/python/python.exe"), "-I", "-B", "-X", "utf8"]

    def doctor(*args, ok=True):
        proc = subprocess.run([*python, "tools/doctor.py", *args, "--json"], cwd=root,
                              encoding="utf-8", capture_output=True, timeout=30)
        assert not proc.stderr and proc.returncode == (0 if ok else 1)
        for secret in ("qa-private", root.name, str(root.drive), "://", "Traceback"):
            assert secret not in proc.stdout
        report = json.loads(proc.stdout)
        assert report["ok"] is ok
        return report

    for name in ("像素工坊.html", "安利票根工坊.html", "tools/诊断与修复.cmd", "tools/DOCTOR.md"):
        assert (root / name).is_file(), name
    assert not data.exists()
    checks = doctor()["checks"]
    assert checks["player"]["ipc"] == "skipped"
    assert checks["deno"]["installed"] is False and checks["deno"]["status"] == "warning"
    assert {"chrome", "edge"} <= checks["browser"].keys()
    assert doctor("check", "--probe-ipc")["checks"]["player"]["ipc"] == "ok"
    assert checks["managed"]["changed"] == checks["managed"]["missing"] == 0
    assert not data.exists()
    print("PASS packaged IPC, components and manifest", checks["managed"]["total"], "files")

    # Use the embedded Python and only the bundled catalog. No download step.
    subprocess.run([*python, "-c", """
import sys
sys.path.insert(0, 'app/portable_config/scripts/yiqikan')
from yqk.market.service import Market
market = Market('data')
for name in ('astronaut', 'capybara', 'vivid', 'quiet', 'captions'):
    query = dict(id='yiqikan.' + name, version='1.0.0')
    info = market.dispatch('detail', query)[0]
    market.dispatch('install', dict(query, grants=info['manifest']['permissions'], sha256=info['sha256']))
market.dispatch('toggle', dict(id='yiqikan.quiet', enabled=False))
assert len(market.dispatch('avatars', {})[0]['items']) == 2
"""], cwd=root, check=True, timeout=20)
    marker = data / "queue.json"
    marker.write_bytes(b'{"note":"qa-private"}')
    original = installed.read_bytes()
    plan = doctor("preview", "--target", "5")
    assert (plan["before"], plan["after"], plan["disabled"]) == (8, 5, 1)
    assert plan["remove"] == {"audio": 1, "subtitle": 1, "video": 1}
    doctor("downgrade", "--target", "5", ok=False)
    doctor("downgrade", "--target", "5", "--confirm", "--sha256", "0" * 64, ok=False)
    assert installed.read_bytes() == original and not (data / "backups").exists()
    result = doctor("downgrade", "--target", "5", "--confirm", "--sha256", plan["sha256"])
    current = json.loads(installed.read_bytes())
    assert result["changed"] and current["schema"] == 5
    assert set(current["installed"]) == {"yiqikan.capybara", "yiqikan.astronaut"}
    for pid, entry in current["installed"].items():
        assert entry == json.loads(original)["installed"][pid]
    archive = data / "backups" / result["backup"]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    subprocess.run([*python, "tools/backup_profile.py", "restore", str(archive),
                    "--confirm", "--sha256", digest], check=True, cwd=root, timeout=20,
                   stdout=subprocess.DEVNULL)
    assert installed.read_bytes() == original
    assert marker.read_bytes() == b'{"note":"qa-private"}'
    print("PASS format 8 to 5, stale or missing consent refused, both avatars preserved, byte-exact rollback")
    (tools / "DOCTOR.md").write_bytes(b"qa-private")
    checks = doctor(ok=False)["checks"]
    assert checks["managed"]["changed"] == 1 and checks["managed"]["missing"] == 0
    print("PASS modified resource detected, report redacted")


if __name__ == "__main__":
    package = Path(os.environ["YQK_RELEASES"]) / "Yiqikan-Win64-UI-Test18.zip"
    check_zip(package)
    with tempfile.TemporaryDirectory(prefix="yiqikan-doctor-") as temp, ZipFile(package) as z:
        z.extractall(temp)
        test_portable(Path(temp) / package.stem)
