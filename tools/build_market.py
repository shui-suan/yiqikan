"""Build and review a local static catalog. This tool never publishes anything."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "yiqikan"))
from yqk import avatar
from yqk.common import BridgeError
from base64 import b64encode
from yqk.market import schema


def check_path(path, directory=False):
    """Only descend into ordinary directories or read ordinary files in the source tree."""
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if reparse or not kind(info.st_mode):
        raise ValueError("unexpected file type or link: %s" % path)


def read_package(path):
    check_path(path)
    return schema.package(schema.read_file(path, schema.MAX_AVATAR_PACKAGE))


def generate(root):
    packages = root / "packages"
    check_path(root, True)
    check_path(packages, True)
    manifests = []
    # The layout is exactly packages/author.plugin/version.yqk.json. Check
    # directory types before inspecting their contents, including on Windows.
    for n, folder in enumerate(packages.iterdir(), 1):
        if n > schema.MAX_RELEASES:
            raise ValueError("too many package folders")
        check_path(folder, True)
        schema.identifier(folder.name)
        count = len(manifests)
        for path in folder.iterdir():
            if len(manifests) >= schema.MAX_RELEASES:
                raise ValueError("too many releases")
            item = read_package(path)
            expected = packages / item["id"] / (item["version"] + ".yqk.json")
            if path.relative_to(packages).parts != expected.relative_to(packages).parts:
                raise ValueError("unexpected package name: %s (expected %s)" % (path, expected))
            manifests.append(item)
        if len(manifests) == count:
            raise ValueError("empty package folder: %s" % folder)
    return schema.build_index(manifests)


def new_package(root, kind, pid, author, name, png=None):
    """Make an installable first version from a reviewed template. Never overwrite another file."""
    schema.identifier(pid)
    item = read_package(ROOT / "market" / "templates" / (kind + ".yqk.json"))
    if item["kind"] != kind:
        raise ValueError("wrong template kind")
    if png is not None:
        if kind != "avatar":
            raise ValueError("--png requires --new avatar")
        check_path(png)
        raw = schema.read_file(png, avatar.MAX_INPUT)
        item["png"] = avatar.inspect(b64encode(raw).decode("ascii"), importing=True)["png"]
    item.update(id=pid, author=author, name=name)
    schema.manifest(item)
    data = (json.dumps(item, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    schema.package(data)
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "packages" / pid
    for directory in (root, folder.parent, folder):
        directory.mkdir(exist_ok=True)
        check_path(directory, True)
    path = folder / (item["version"] + ".yqk.json")
    with path.open("xb") as f:
        f.write(data)
    return path


def check_history(catalog, previous):
    check_path(previous)
    old = schema.parse_index(schema.read_file(previous, schema.MAX_INDEX))
    for pid, releases in old.items():
        for version, obj in releases.items():
            other = catalog.get(pid, {}).get(version)
            if other is None:
                raise ValueError("missing published release: %s %s" % (pid, version))
            if schema.digest(other) != schema.digest(obj):
                raise ValueError("modified published release: %s %s (publish a new version)" % (pid, version))


def write_index(path, data):
    try:
        check_path(path)
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".index-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def sync_indexes(root, data, catalog, check):
    # v0.8.0 rejects the whole feed on an unknown kind, even with an API range.
    legacy = [item for versions in catalog.values() for item in versions.values()
              if item["kind"] in ("break", "danmaku")]
    # Keep the two historical feeds stable. Only v3 publishes new kinds.
    v2 = [item for versions in catalog.values() for item in versions.values()
          if item["kind"] in ("break", "danmaku", "seekbar", "theme", "wavebar")]
    # A private store may have no legacy releases. v0.8.0 rejects empty feeds.
    targets = (("index.json", schema.build_index(legacy) if legacy else None),
               ("index.v2.json", schema.build_index(v2) if v2 else None),
               ("index.v3.json", data))
    pending = []
    for name, expected in targets:
        path = root / name
        try:
            check_path(path)
        except FileNotFoundError:
            current = None
        else:
            current = schema.read_file(path, schema.MAX_INDEX).replace(b"\r\n", b"\n")
        if current == expected:
            continue
        if expected is None:
            raise ValueError(f"{name} exists but no compatible packages remain. Check published history.")
        if check:
            raise ValueError(f"{name} is missing or stale. Run tools/build_market.py")
        pending.append((path, expected))
    for path, expected in pending:
        write_index(path, expected)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT / "market", help="directory containing packages/")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="verify index.v3.json, index.v2.json and index.json without writing files")
    mode.add_argument("--validate", type=Path, help="validate a single package without modifying the index")
    mode.add_argument("--new", choices=sorted(schema.PERMISSIONS), help="create one package from a template")
    cli.add_argument("--id", help="author.plugin for --new")
    cli.add_argument("--name", help="display name for --new")
    cli.add_argument("--author", help="display author for --new")
    cli.add_argument("--png", type=Path, help="sprite sheet for --new avatar, metadata is stripped")
    cli.add_argument("--against", type=Path, help="reject rewriting or omitting releases from this published index")
    args = cli.parse_args()
    if (args.validate or args.new) and args.against:
        cli.error("--against is for building or checking an index")
    if args.png is not None and args.new != "avatar":
        cli.error("--png requires --new avatar")
    if not args.new and any(v is not None for v in (args.id, args.author, args.name)):
        cli.error("--id, --author and --name are only for --new")
    try:
        if args.new:
            if not all((args.id, args.author, args.name)):
                cli.error("--new needs --id, --author and --name")
            print(new_package(args.root, args.new, args.id, args.author, args.name, args.png))
            return 0
        if args.validate:
            item = read_package(args.validate)
            print(item["id"], item["version"], schema.digest(item),
                  "compatible" if schema.compatible(item) else "incompatible")
            return 0
        data = generate(args.root)
        catalog = schema.parse_index(data)
        if args.against:
            check_history(catalog, args.against)
        sync_indexes(args.root, data, catalog, args.check)
        print("%d plugins, %d releases, %d bytes" %
              (len(catalog), sum(map(len, catalog.values())), len(data)))
        return 0
    except (BridgeError, ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
