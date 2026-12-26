"""Read-only plugin feeds. The only network operation is an explicit refresh."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time

from ..common import BridgeError
from ..queue_store import file_lock
from . import schema as s


INDEX_URL = "https://raw.githubusercontent.com/shui-suan/yiqikan/main/market/index.v3.json"


def bundled_index():
    here = Path(__file__).resolve()
    packaged = here.with_name("index.v3.json")
    return packaged if packaged.is_file() else here.parents[4] / "market" / packaged.name


def download():
    # Older deployments may not yet serve image manifests. Only a 404
    # permits the fixed v2 endpoint, never an arbitrary URL or redirect.
    try:
        return _download(INDEX_URL)
    except BridgeError as exc:
        if exc.code != "MISSING_FEED":
            raise
    return _download(INDEX_URL.replace("/index.v3.json", "/index.v2.json"), fallback=True)


def _download(url, *, fallback=False):
    # No caller-specified URL, player proxy headers, cookie jar or referrer.
    # Importing urllib/SSL at desktop startup is unnecessary for offline use.
    from urllib.request import HTTPRedirectHandler, Request, build_opener
    from urllib.error import HTTPError
    from http.client import HTTPException

    class FixedOrigin(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        req = Request(url, headers={"Accept": "application/json", "User-Agent": "Yiqikan-Market/1"})
        deadline = time.monotonic() + 8
        with build_opener(FixedOrigin()).open(req, timeout=4) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError
            # HTTPResponse.read1() may signal EOF even when Content-Length has
            # not been satisfied. A parseable JSON prefix is not proof that the
            # complete response arrived. Reject ambiguous framing as well.
            lengths = response.headers.get_all("Content-Length") or []
            encodings = response.headers.get_all("Transfer-Encoding") or []
            if encodings and (lengths or len(encodings) != 1 or encodings[0].lower() != "chunked"):
                raise ValueError
            expected = None
            if lengths:
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                    raise ValueError
                expected = int(lengths[0])
                if expected > s.MAX_INDEX:
                    s.invalid("在线市场索引超过大小限制")
            body = bytearray()
            while len(body) <= s.MAX_INDEX:
                if time.monotonic() > deadline:
                    raise TimeoutError
                block = response.read1(min(32768, s.MAX_INDEX + 1 - len(body)))
                if not block:
                    if expected is not None and expected != len(body):
                        raise ValueError
                    return bytes(body)
                body.extend(block)
            s.invalid("在线市场索引超过大小限制")
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise BridgeError("UNAVAILABLE" if fallback else "MISSING_FEED", "GitHub 尚未提供索引，仍可离线安装") from None
    except (OSError, ValueError, HTTPException):
        pass
    raise BridgeError("UNAVAILABLE", "暂时无法刷新 GitHub 索引，仍可使用本机市场")


def _read(path):
    try:
        return s.read_file(path, s.MAX_INDEX)
    except FileNotFoundError:
        return None
    except (OSError, BridgeError):
        return b""


def merge(base, extra):
    """Never redefine a published version, namespace owner or plugin kind."""
    result = {pid: dict(group) for pid, group in base.items()}
    for pid, versions in extra.items():
        group = result.setdefault(pid, {})
        for ver, obj in versions.items():
            if group:
                first = next(iter(group.values()))
                if first["author"] != obj["author"] or first["kind"] != obj["kind"]:
                    s.invalid("索引中的插件来源或类别不一致")
            if ver in group and s.digest(group[ver]) != s.digest(obj):
                s.invalid("已发布的版本内容发生变化，请核对索引")
            group[ver] = obj
    return result


class Catalog:
    def __init__(self, root, bundled=None):
        self.root = Path(root)
        self.bundled = Path(bundled) if bundled else bundled_index()
        self.cache = self.root / "index.v3.json"
        self.snapshot = None

    def _snapshot(self):
        # Compare the complete bounded input, including the absence of a file.
        # A replacement can preserve both timestamps and length.
        cached_raw = _read(self.cache)
        # Preserve the last good catalog until the first successful refresh.
        if cached_raw is None:
            cached_raw = _read(self.root / "index.v2.json")
        if cached_raw is None:
            cached_raw = _read(self.root / "index.json")
        inputs = _read(self.bundled), cached_raw
        previous = self.snapshot
        if previous is not None and previous[0] == inputs:
            return previous
        warnings = []
        cached = {}
        try:
            base = s.parse_index(inputs[0], skip_unknown=True)
        except BridgeError:
            base = {}
            warnings.append("内置索引不可用，可导入离线包")
        if inputs[1] is not None:
            try:
                extra = s.parse_index(inputs[1], skip_unknown=True)
                base = merge(base, extra)
                cached = extra
            except BridgeError:
                warnings.append("已忽略无法校验的缓存索引")
        result = inputs, base, tuple(warnings), cached
        self.snapshot = result
        return result

    def load(self):
        _, base, warnings, _ = self._snapshot()
        return base, list(warnings)

    def refresh(self):
        raw = download()
        fresh = s.parse_index(raw, skip_unknown=True)
        with file_lock(str(self.root / "catalog.lock"), timeout=.4):
            _, prior, _, cached = self._snapshot()
            merged = merge(prior, fresh)
            # A valid but outdated response (e.g. a stale CDN edge) can still
            # omit versions. Only compare against a verified previous feed,
            # since the app's built-in bundle may run ahead of GitHub.
            if any(not versions.keys() <= fresh.get(pid, {}).keys() for pid, versions in cached.items()):
                s.invalid("在线索引缺少已发布的版本，已保留上次完整索引")
            # Failed or truncated downloads never replace the last good index.
            fd, name = tempfile.mkstemp(dir=self.root, prefix="catalog-", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(name, self.cache)
            finally:
                try:
                    os.unlink(name)
                except FileNotFoundError:
                    pass
        return {"count": len(merged)}
