"""Offline checks for repository links and common accidental disclosures."""

import argparse
from collections import Counter
from html import unescape
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/shui-suan/yiqikan/blob/main/"
PRIVATE_FILES = {
    ".env", ".env.local", "id_rsa", "id_ed25519", "cookies.txt",
    "profile.json", "queue.json", "history.json", "history.lock", "runtime.json", "library-sites.json",
}
HOME = re.compile(
    r"""(?i)(?:[a-z]:[\\/]+users[\\/]+|(?:file://|(?<![\w./]))/(?:users|home)/)"""
    r"""([^\\/"'<>:%$`\r\n]+)(?=[\\/"'`]|$)"""
)
TEST_USERS = {"secret", "secret x", "me", "you", "someone", "user", "private"}
SECRETS = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "access token": re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[a-zA-Z0-9_-]{30,}"),
    "credential": re.compile(
        r"""(?i)\b(?:bearer\s+|(?:token|secret)["']?\s*[:=]\s*["']"""
        r"""|(?:api[_-]?key|access[_-]?token|password|sessdata|bili_jct)["']?\s*[:=]\s*["']?)"""
        r"[a-z0-9_./%+=-]{20,}"
    ),
}


def private_data(name, text):
    # Several privacy tests intentionally contain fake user paths.
    for match in HOME.finditer(text):
        if name.startswith("tests/test_") and match[1].lower() in TEST_USERS:
            continue
        yield text.count("\n", 0, match.start()) + 1, "user home path"
        break
    for kind, pattern in SECRETS.items():
        match = pattern.search(text)
        if match:
            yield text.count("\n", 0, match.start()) + 1, kind


DEST = re.compile(r"""(?:\]\(|^ {0,3}\[[^]]+\]:)\s*(?:<([^>]+)>|((?:[^\s()<>]|\([^()\s]*\))+))""")
ATTR = re.compile(r"""\s(href|src|id|name)\s*=\s*["']([^"']+)["']""", re.I)


def markdown(text):
    """Extract single-line destinations and GitHub-style ATX heading IDs."""
    anchors, links = set(), []
    fence = ""
    text = re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    for number, line in enumerate(text.splitlines(), 1):
        if fence:
            if re.fullmatch(r" {0,3}" + fence + fence[0] + r"*\s*", line):
                fence = ""
            continue
        start = re.match(r"^ {0,3}(```+|~~~+)", line)
        if start:
            fence = start[1]
            continue
        title = re.match(r"^ {0,3}#{1,6}\s+(.+)", line)
        if title:
            label = re.sub(r"\[([^]]+)\]\([^)]*\)|<[^>]+>", r"\1", title[1])
            label = re.sub(r"\s+#+\s*$", "", unescape(label)).strip().lower()
            slug = re.sub(r"[^\w -]", "", label).replace(" ", "-")
            anchor, index = slug, 0
            while anchor in anchors:
                index += 1
                anchor = f"{slug}-{index}"
            anchors.add(anchor)
        line = re.sub(r"(`+).*?\1", "", line)
        links.extend((number, a or b) for a, b in DEST.findall(line))
        for tag in re.findall(r"<\w+\b[^>]*>", line):
            for attr, value in ATTR.findall(tag):
                if attr.lower() in {"href", "src"}:
                    links.append((number, value))
                else:
                    anchors.add(unescape(value))
    return anchors, links


def check_links(docs, files, stats):
    dirs = {str(parent) for name in files for parent in PurePosixPath(name).parents}
    for name, (_, links) in docs.items():
        for number, raw in links:
            url = unescape(raw)
            if url.startswith(REPO_URL):
                url = "/" + url.removeprefix(REPO_URL)
            try:
                link = urlsplit(url)
            except ValueError:
                yield name, number, "invalid link"
                continue
            if link.scheme == "file" or re.match(r"^[a-zA-Z]:[\\/]", url):
                yield name, number, "local file URL"
                continue
            if link.scheme or link.netloc:
                continue
            stats["links"] += 1
            path = unquote(link.path)
            target = posixpath.join(posixpath.dirname(name), path) if path else name
            target = posixpath.normpath(target.lstrip("/"))
            if target in dirs:
                target = posixpath.join(target, "README.md").removeprefix("./")
            elif target not in files:
                yield name, number, "missing link target"
                continue
            if link.fragment and target in docs:
                stats["anchors"] += 1
                if unquote(link.fragment) not in docs[target][0]:
                    yield name, number, "missing Markdown anchor"


def check(root, names, stats):
    docs, files = {}, set()
    for name in sorted(names):
        if any(private_data("", name)):
            yield "<redacted>", 1, "sensitive file name"
            continue
        path = root / name
        if path.name.lower() in PRIVATE_FILES or path.suffix.lower() in {".key", ".pfx", ".p12"}:
            yield name, 1, "private file"
            continue
        try:
            if path.resolve() != path or not path.is_file():
                yield name, 1, "missing or linked file"
                continue
            data = path.read_bytes()
        except OSError:
            yield name, 1, "cannot read file"
            continue
        files.add(name)
        md = path.suffix.lower() in {".md", ".markdown"}
        if b"\0" in data and not md:
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            yield name, 1, "expected UTF-8 text"
            continue
        stats["text"] += 1
        for number, kind in private_data(name, text):
            yield name, number, kind
        if md:
            docs[name] = markdown(text)
    stats["markdown"] = len(docs)
    yield from check_links(docs, files, stats)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-untracked", action="store_true", help="also check non-ignored new files")
    args = parser.parse_args(argv)
    command = ["git", "ls-files", "-z", "--cached"]
    if args.include_untracked:
        command.extend(["--others", "--exclude-standard"])
    if not (ROOT / ".git").exists():
        print("Run this tool in a Git checkout (.git is missing).", file=sys.stderr)
        return 2
    try:
        listing = subprocess.check_output(command, cwd=ROOT, stderr=subprocess.DEVNULL)
        names = set(listing.decode("utf-8").split("\0")) - {""}
    except (OSError, subprocess.CalledProcessError, UnicodeDecodeError):
        print("Cannot list files. Check Git and the working tree.", file=sys.stderr)
        return 2
    if not names:
        print("Git returned no files to check.", file=sys.stderr)
        return 2
    stats = Counter()
    errors = list(check(ROOT, names, stats))
    for name, number, kind in errors:
        # Never echo the destination, line contents or credentials.
        print(f"ERROR {name!r}:{number} {kind}", file=sys.stderr)
    print(f"Checked {stats['text']} text files, {stats['markdown']} Markdown, "
          f"{stats['links']} local links, {stats['anchors']} anchors. Errors: {len(errors)}")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
