"""Build/check the static GitHub plugin catalog from standalone JSON files."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "yiqikan"))
from yqk.common import BridgeError
from yqk.market import schema


def read_package(path):
    with path.open("rb") as f:
        return schema.manifest(schema.loads(f.read(schema.MAX_PACKAGE + 1)))


def generate(root):
    packages = root / "packages"
    manifests = []
    for path in sorted(packages.rglob("*")):
        if path.is_symlink():
            raise ValueError("symlinks are not supported: %s" % path)
        if path.is_dir():
            continue
        item = read_package(path)
        expected = packages / item["id"] / (item["version"] + ".yqk.json")
        if path.relative_to(packages).parts != expected.relative_to(packages).parts:
            raise ValueError("unexpected package name: %s (expected %s)" % (path, expected))
        manifests.append(item)
    return schema.build_index(manifests)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT / "market", help="directory containing packages/")
    cli.add_argument("--check", action="store_true", help="fail if index.json is not current")
    cli.add_argument("--validate", type=Path, help="validate a single package without modifying the index")
    args = cli.parse_args()
    try:
        if args.validate:
            item = read_package(args.validate)
            print(item["id"], item["version"], schema.digest(item),
                  "compatible" if schema.compatible(item) else "incompatible")
            return 0
        data = generate(args.root)
        target = args.root / "index.json"
        if args.check:
            if target.read_bytes().replace(b"\r\n", b"\n") != data:
                raise ValueError("index.json is stale. Run tools/build_market.py")
        else:
            target.write_bytes(data)
        catalog = schema.parse_index(data)
        print("%d plugins, %d releases, %d bytes" %
              (len(catalog), sum(map(len, catalog.values())), len(data)))
        return 0
    except (BridgeError, ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
