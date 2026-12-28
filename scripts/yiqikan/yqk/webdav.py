"""Read-only WebDAV library. Never hand remote URLs or HTTP auth to a player.

All public methods are synchronous and run off the bridge thread. IDs, credentials
and the loopback playback capabilities belong to a single Library instance.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import os
import re
import secrets
import socket
import ssl
import threading
import unicodedata
from urllib.parse import quote, unquote, urlsplit
import xml.etree.ElementTree as ET

from . import subtitle_encoding
from .common import BridgeError, bare_filename
from .local_video import VIDEO_EXTENSIONS, _natural_key


MAX_XML = 4 * 1024 * 1024
MAX_ENTRIES = 1000
MAX_IDS = 4096
MAX_SIZE = (1 << 53) - 1
CAPTION_EXTENSIONS = frozenset(subtitle_encoding.REMOTE_PARSERS)
MAX_CAPTION = 2 * 1024 * 1024
MAX_CAPTIONS = 8
_TIMEOUT = 12
_DNS_SLOTS = threading.BoundedSemaphore(4)
_PROPS = (b'<?xml version="1.0" encoding="utf-8"?>'
          b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
          b'<d:getcontentlength/></d:prop></d:propfind>')
_PRIVATE = tuple(map(ipaddress.ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")))
_BLOCK = tuple(map(ipaddress.ip_network, (
    "100.100.100.200", "100.100.100.100", "168.63.129.16", "fd00:ec2::254", "fd20:ce::254",
    "::/96", "::ffff:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16")))
_BAD_URI = re.compile(r"[\x00-\x1f\x7f\\?#\ud800-\udfff]")
_PERCENT = re.compile(r"%(?![0-9a-fA-F]{2})")
_RANGE = re.compile(r"bytes ([0-9]{1,16})-([0-9]{1,16})/([0-9]{1,16})", re.I)


def _allowed(ip, private, loopback):
    if ip.is_loopback:
        return loopback and str(ip) in ("127.0.0.1", "::1")
    if (ip.is_multicast or ip.is_reserved or ip.is_link_local or ip.is_unspecified
            or any(ip in subnet for subnet in _BLOCK)):
        return False
    if any(ip in subnet for subnet in _PRIVATE):
        return private
    return ip.is_global


def _resolve(host, port):
    # The OS resolver has no socket timeout. Bound concurrent lookups too,
    # since an abandoned resolver may finish after the request timed out.
    if not _DNS_SLOTS.acquire(False):
        raise OSError
    done, found = threading.Event(), []

    def lookup():
        try:
            found.extend(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP))
        except (OSError, ValueError, OverflowError):
            pass
        finally:
            _DNS_SLOTS.release()
            done.set()

    try:
        threading.Thread(target=lookup, daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise OSError from None
    if not done.wait(_TIMEOUT) or not found:
        raise OSError
    return found


def _split(url):
    if (not isinstance(url, str) or not 0 < len(url) <= 4096 or url != url.strip()
            or _BAD_URI.search(url) or url.startswith("//")):
        raise ValueError
    return urlsplit(url)


def _origin(parsed):
    if (parsed.scheme not in ("https", "http") or not parsed.hostname
            or "@" in parsed.netloc or "%" in parsed.netloc or parsed.netloc.endswith(":")):
        raise ValueError
    host = parsed.hostname
    if ":" in host:
        host = str(ipaddress.IPv6Address(host))
        if not re.fullmatch(r"\[[0-9A-Fa-f:.]+\](?::[0-9]+)?", parsed.netloc):
            raise ValueError
    else:
        host = host.encode("idna").decode("ascii").lower()
        if len(host) > 253 or not all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                      for label in host.split(".")):
            raise ValueError
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    if port < 1024 and port not in (80, 443):
        raise ValueError
    return parsed.scheme, host, port


def _parts(path):
    if path in ("", "/"):
        return ()
    result = []
    for raw in path.removeprefix("/").removesuffix("/").split("/"):
        if _PERCENT.search(raw):
            raise ValueError
        name = unquote(raw, errors="strict")
        # Validate decoded segments before encoding each just once. Do not
        # allow embedded path syntax even after compatibility folding.
        folded = unicodedata.normalize("NFKC", name)
        if (not bare_filename(name) or not bare_filename(folded) or ";" in folded
                or re.search(r"%(?:[0-9a-f]{2}|u[0-9a-f]{4})|[∕∖⁄]", folded, re.I)):
            raise ValueError
        result.append(name)
    return tuple(result)


def _path(parts):
    value = "/" + "/".join(quote(part, safe="") for part in parts)
    if len(value) > 8192:
        raise ValueError
    return value


def _stop(sock):
    try:
        # Abort the transport without dropping the TLS layer on an in-flight
        # stream, even when http.client has transferred ownership to makefile.
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass


def _status(res):
    if res.status in (401, 403):
        raise BridgeError("DAV_AUTH", "请检查账号、密码与目录读取权限")
    if 300 <= res.status < 400:
        raise BridgeError("DAV_REDIRECT", "不跟随重定向，请填写最终的 WebDAV 地址并开启服务端代理")
    if res.status == 404:
        raise BridgeError("DAV_MISSING", "目录或影片不可用，请刷新片库")
    if res.status >= 400 and res.status != 416:
        raise BridgeError("DAV_SERVER", "片库暂时无法访问，请检查 WebDAV 服务")
    if (res.getheader("Content-Encoding", "identity").lower() != "identity"
            or res.getheader("Transfer-Encoding", "chunked").lower() != "chunked"
            or res.chunked and "Content-Length" in res.headers):
        raise BridgeError("DAV_RESPONSE", "片库返回了不支持的传输格式")


def _response_items(payload, origin, parent, extensions=VIDEO_EXTENSIONS):
    try:
        text = payload.decode("utf-8-sig")
        if ("\0" in text or "<!DOCTYPE" in text or "<!ENTITY" in text or text.count("<") > 80000
                or re.match(r"""<\?xml\s+[^?]*\bencoding\s*=\s*['"](?!utf-?8['"])""", text, re.I)):
            raise ValueError
        root = ET.fromstring(text)
        if root.tag != "{DAV:}multistatus":
            raise ValueError
    except (ValueError, LookupError, ET.ParseError):
        raise BridgeError("DAV_RESPONSE", "目录格式无效，请使用 WebDAV 服务地址") from None
    children = {}
    for i, row in enumerate(root.iterfind("{DAV:}response")):
        if i > MAX_ENTRIES:  # Depth 1 includes the directory itself.
            raise BridgeError("DAV_LIMIT", "目录条目过多，请选择更小的片库目录")
        try:
            ref = _split(row.findtext("{DAV:}href"))
            if (ref.scheme or ref.netloc) and _origin(ref) != origin:
                continue
            segments = _parts(ref.path)
            if not ref.path.startswith("/"):
                segments = parent + segments
            if segments[:-1] != parent or len(segments) != len(parent) + 1:
                continue
            _path(segments)
        except ValueError:
            continue
        name = segments[-1]
        props = {}
        for ps in row.iterfind("{DAV:}propstat"):
            if re.match(r"HTTP/\S+ 2[0-9]{2}(?:\s|$)", ps.findtext("{DAV:}status", "")):
                props.update((prop.tag, prop) for prop in ps.iterfind("{DAV:}prop/*"))
        resource = props.get("{DAV:}resourcetype")
        if resource is None:
            continue
        folder = resource.find("{DAV:}collection") is not None
        if not folder and (len(resource) or ref.path.endswith("/")
                           or os.path.splitext(name)[1].lower() not in extensions):
            continue
        length = props.get("{DAV:}getcontentlength")
        size = None
        if not folder and length is not None and length.text:
            if not re.fullmatch("[0-9]{1,16}", length.text) or not 0 < int(length.text) <= MAX_SIZE:
                continue
            size = int(length.text)
        children[name] = (folder, size)
    if len(children) > MAX_ENTRIES:
        raise BridgeError("DAV_LIMIT", "目录条目过多，请选择更小的片库目录")
    return children


def _media(head):
    # Reject playlists and HTML masquerading as movies even on an authorised server.
    for tag, fmt in ((b"\x1a\x45\xdf\xa3", "matroska"), (b"OggS", "ogg"), (b"FLV", "flv"),
                     (b".RMF", "rm"), (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "asf"),
                     (b"\0\0\1\xba", "mpeg"), (b"\0\0\1\xb3", "mpeg")):
        if head.startswith(tag):
            return fmt
    if head.startswith(b"RIFF") and head[8:12] == b"AVI ":
        return "avi"
    if head[:1] == b"\0" and head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        return "mov"
    if (head[:1] == head[188:189] == head[376:377] == b"G"
            or head[4:5] == head[196:197] == head[388:389] == b"G"):
        return "mpegts"
    raise BridgeError("DAV_FORMAT", "未识别出受支持的视频文件头")


def _checked_range(res, start, stop, total=None):
    match = _RANGE.fullmatch(res.getheader("Content-Range", ""))
    if res.status == 206 and match:
        a, b, size = map(int, match.groups())
        if (a == start <= b == min(stop, size - 1) and size <= MAX_SIZE
                and (total is None or total == size) and res.length in (None, b - a + 1)):
            return size
    raise BridgeError("DAV_RANGE", "服务未正确支持分段读取，请检查 WebDAV 代理或刷新文件")


def _interval(raw, size):
    if raw is None:
        return 0, size - 1
    m = re.fullmatch(r"bytes=([0-9]{0,16})-([0-9]{0,16})", raw, re.I)
    if m:
        start = int(m[1]) if m[1] else max(size - int(m[2] or 0), 0)
        stop = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
        if start <= stop:
            return start, stop
    return None

class _Relay(ThreadingHTTPServer):
    """No wildcard bind, proxying of arbitrary URLs or per-request logging."""

    allow_reuse_address = False

    def __init__(self, library):
        self.library = library
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(("127.0.0.1", 0), _Handler)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            request.settimeout(_TIMEOUT)
            super().process_request(request, address)
        except (RuntimeError, OSError):
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        pass


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _headers(self, start, stop, size):
        partial = "Range" in self.headers
        self.send_response(206 if partial else 200)
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{stop}/{size}")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(stop - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        lib = self.server.library
        with lib._lock:
            item = lib._routes.get(self.path)
            if (not item or self.requestline.split()[1] != self.path
                    or self.headers.get_all("Host") != ["127.0.0.1:%d" % self.server.server_port]
                    or any(k in self.headers for k in ("Origin", "Referer", "Sec-Fetch-Site", "Transfer-Encoding"))
                    or len(self.headers.get_all("Range", [])) > 1):
                item = None
        if not item:
            return self.send_error(404)
        path, info, head = item
        size = info["size"]
        interval = _interval(self.headers.get("Range"), size)
        if interval is None:
            return self.send_error(416)
        start, stop = interval
        if self.command == "HEAD":
            return self._headers(start, stop, size)
        sent = False
        try:
            with lib._request(path, start, stop, self.path, self.connection) as res:
                _checked_range(res, start, stop, size)
                prefix = head[start:stop+1]
                if prefix and res.read(len(prefix)) != prefix:
                    return self.send_error(502)
                self._headers(start, stop, size)
                sent = True
                if prefix:
                    self.wfile.write(prefix)
                remaining = stop - start + 1 - len(prefix)
                while remaining > 0:
                    chunk = res.read1(min(remaining, 64 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BridgeError, OSError, http.client.HTTPException):
            if not sent:
                self.send_error(502)

    do_HEAD = do_GET


class Library:
    """An explicitly chosen origin. DNS is resolved and checked just once."""

    def __init__(self, url, username="", password="", *, allow_private=False, allow_http=False, allow_loopback=False):
        try:
            parsed = _split(url)
            self._origin = scheme, host, port = _origin(parsed)
            parts = _parts(parsed.path)
            _path(parts)
            if not all(isinstance(v, str) and len(v) <= 512 and not re.search(r"[\x00-\x1f\x7f]", v)
                       for v in (username, password)) or ":" in username or password and not username:
                raise ValueError
            if scheme == "http" and allow_http is not True:
                raise BridgeError("DAV_HTTP", "请使用 HTTPS 或明确确认允许明文 HTTP")
            found = _resolve(host, port)
            for family, _, _, _, addr in found:
                ip = ipaddress.ip_address(addr[0])
                if (family not in (socket.AF_INET, socket.AF_INET6) or len(addr) > 2 and addr[-1]
                        or not _allowed(ip, allow_private is True, allow_loopback is True)):
                    raise BridgeError("DAV_ADDRESS", "请检查片库地址及局域网访问许可")
                if scheme == "http" and username and ip.is_global:
                    raise BridgeError("DAV_HTTP", "公网账号登录需要 HTTPS")
            self._family, _, _, _, self._addr = min(found, key=lambda row: row[0] != socket.AF_INET)
            self._auth = None
            if username:
                self._auth = "Basic " + base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        except (ValueError, OverflowError):
            raise BridgeError("DAV_ADDRESS", "请检查 WebDAV 地址和登录信息，地址中不能有账号或查询参数") from None
        except OSError:
            raise BridgeError("DAV_NETWORK", "无法解析片库地址，请检查网络") from None
        self._lock = threading.Lock()
        self._closed = False
        self._relay = None
        self._ids = {(parts, True): ""}
        self._entries = {"": (parts, True)}
        self._streams = {}
        self._routes = {}
        self._active = {}

    def _check(self):
        if self._closed:
            raise BridgeError("DAV_CLOSED", "片库已断开，请重新连接")

    def _entry(self, key, folder):
        with self._lock:
            self._check()
            pair = self._entries.get(key) if isinstance(key, str) else None
            if pair is None or pair[1] != folder:
                raise BridgeError("DAV_MISSING", "无效的片库条目，请刷新目录")
            return pair[0]

    @contextmanager
    def _request(self, path, start=None, stop=None, route=None, downstream=None):
        scheme, host, port = self._origin
        headers = {"Accept-Encoding": "identity", "Connection": "close"}
        if start is None:
            headers.update({"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
            method, body = "PROPFIND", _PROPS
        else:
            headers["Range"] = f"bytes={start}-{stop}"
            method, body = "GET", None

        conn = http.client.HTTPConnection(host, port, timeout=_TIMEOUT)
        # Supplying the socket directly keeps DNS out of later connections.
        # HTTPConnection must never reconnect using the unpinned hostname.
        conn.auto_open = False
        conn.set_debuglevel(0)
        wire = socket.socket(self._family, socket.SOCK_STREAM)
        wire.settimeout(_TIMEOUT)
        timer = None
        try:
            if scheme == "https":
                context = ssl.create_default_context()
                if getattr(context, "keylog_filename", None):
                    context.keylog_filename = None
                wire = context.wrap_socket(wire, server_hostname=host)
            with self._lock:
                self._check()
                if route and route not in self._routes:
                    raise BridgeError("DAV_CLOSED", "播放已结束")
                self._active[wire] = (route, downstream)
                if self._auth:
                    headers["Authorization"] = self._auth
            timer = threading.Timer(_TIMEOUT, _stop, args=(wire,))
            timer.daemon = True
            timer.start()
            wire.connect(self._addr)
            conn.sock = wire
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as res:
                _status(res)
                if downstream is not None:
                    # For a playing film only the handshake and headers have
                    # a total deadline. Thereafter enforce socket inactivity.
                    timer.cancel()
                yield res
        except ssl.SSLError:
            raise BridgeError("DAV_TLS", "片库证书或 HTTPS 握手失败，请检查服务器证书") from None
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            raise BridgeError("DAV_NETWORK", "片库连接超时或读取失败，请稍后重试") from None
        finally:
            if timer:
                timer.cancel()
            with self._lock:
                self._active.pop(wire, None)
            conn.close()
            wire.close()

    def _listing(self, parts, extensions, route=None):
        with self._request(_path(parts) + ("/" if parts else ""), route=route) as res:
            if res.status != 207:
                raise BridgeError("DAV_RESPONSE", "请确认 WebDAV 地址正确且支持目录读取")
            if (res.length or 0) > MAX_XML:
                raise BridgeError("DAV_LIMIT", "目录过大，请选择更小的片库目录")
            data = res.read(MAX_XML + 1)
            if len(data) > MAX_XML or res.length:
                raise BridgeError("DAV_LIMIT", "目录过大或不完整，请选择更小的片库目录")
        return _response_items(data, self._origin, parts, extensions)

    def browse(self, folder=""):
        parts = self._entry(folder, True)
        children = self._listing(parts, VIDEO_EXTENSIONS)
        items = []
        with self._lock:
            self._check()
            parent = self._ids[(parts[:-1], True)] if folder else None
            for name in sorted(children, key=lambda n: (not children[n][0], _natural_key(n))):
                directory, size = children[name]
                pair = parts + (name,), directory
                if pair not in self._ids:
                    if len(self._ids) > MAX_IDS:
                        raise BridgeError("DAV_LIMIT", "浏览条目过多，请重新连接片库")
                    self._ids[pair] = key = secrets.token_hex(16)
                    self._entries[key] = pair
                items.append(dict(id=self._ids[pair], name=name, folder=directory, size=size))
        return dict(folder=folder, parent=parent, items=items)

    def _caption(self, parts, route, reported):
        with self._request(_path(parts), 0, MAX_CAPTION - 1, route) as res:
            if res.status == 206:
                size = _checked_range(res, 0, MAX_CAPTION - 1, reported)
            elif res.status == 200 and "Content-Range" not in res.headers:
                # Some servers ignore Range on small text objects.
                size = res.length
            else:
                raise ValueError
            if size is not None and not 0 < size <= MAX_CAPTION:
                raise ValueError
            data = res.read(MAX_CAPTION + 1)
            if (not 0 < len(data) <= MAX_CAPTION or size is not None and size != len(data)
                    or reported is not None and reported != len(data)):
                raise ValueError
        return subtitle_encoding.prepare_remote(os.path.splitext(parts[-1])[1].lower(), data)

    def _caption_folders(self, parent, route):
        rows = self._listing(parent, CAPTION_EXTENSIONS, route)
        yield parent, rows
        # At most two immediate children, even with case variants.
        for tag in ("subs", "subtitles"):
            match = next((n for n, (directory, _) in rows.items() if directory and n.lower() == tag), None)
            if match:
                folder = parent + (match,)
                try:
                    yield folder, self._listing(folder, CAPTION_EXTENSIONS, route)
                except BridgeError:
                    pass

    def captions(self, key):
        """Optional, bounded sidecars for a live relay. Never create browse/play IDs for them."""
        parts = self._entry(key, False)
        with self._lock:
            route = self._streams.get(key)
        if not route:
            return
        base = os.path.splitext(parts[-1])[0].lower()
        attempts = 0
        for folder, rows in self._caption_folders(parts[:-1], route):
            candidates = []
            for filename, (directory, size) in rows.items():
                if directory or size is not None and size > MAX_CAPTION:
                    continue
                stem = os.path.splitext(filename)[0].lower()
                lang = subtitle_encoding.language_suffix(stem, base)
                if lang is not None:
                    candidates.append((stem != base, filename, lang, size))
            for _, filename, lang, size in sorted(candidates):
                attempts += 1
                try:
                    caption = self._caption(folder + (filename,), route, size)
                except (BridgeError, ValueError, OSError):
                    pass
                else:
                    with self._lock:
                        revoked = self._streams.get(key) != route
                    if revoked:
                        caption.close()
                        return
                    yield caption, lang
                if attempts >= MAX_CAPTIONS:
                    return

    def stream(self, key):
        parts = self._entry(key, False)
        path = _path(parts)
        with self._lock:
            if key in self._streams:
                return self._routes[self._streams[key]][1].copy()
        with self._request(path, 0, 511) as res:
            size = _checked_range(res, 0, 511)
            head = res.read(min(512, size))
            if len(head) != min(512, size):
                raise BridgeError("DAV_RANGE", "视频读取不完整，请刷新目录")
            fmt = _media(head)
        with self._lock:
            self._check()
            if key not in self._streams:
                if not self._relay:
                    try:
                        relay = _Relay(self)
                    except OSError:
                        raise BridgeError("DAV_NETWORK", "无法打开本机播放通道") from None
                    try:
                        threading.Thread(target=relay.serve_forever, args=(0.05,), daemon=True).start()
                    except RuntimeError:
                        relay.server_close()
                        raise BridgeError("DAV_NETWORK", "无法启动本机播放通道") from None
                    self._relay = relay
                route = "/yqk-dav/" + secrets.token_hex(32) + os.path.splitext(parts[-1])[1].lower()
                url = "http://127.0.0.1:%d%s" % (self._relay.server_port, route)
                info = dict(url=url, name=parts[-1], size=size, format=fmt)
                self._streams[key] = route
                self._routes[route] = path, info, head
            return self._routes[self._streams[key]][1].copy()

    def discard(self, key):
        with self._lock:
            route = self._streams.pop(key, None)
            if route:
                self._routes.pop(route)
                for sock, (target, downstream) in self._active.items():
                    if target == route:
                        _stop(sock)
                        if downstream is not None:
                            _stop(downstream)

    def close(self):
        with self._lock:
            self._closed = True
            self._auth = None
            self._ids.clear()
            self._entries.clear()
            self._routes.clear()
            self._streams.clear()
            relay, self._relay = self._relay, None
            for sock, (_, downstream) in self._active.items():
                _stop(sock)
                if downstream is not None:
                    _stop(downstream)
        if relay:
            relay.shutdown()
            relay.server_close()
