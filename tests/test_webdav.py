"""Offline WebDAV tests. Only ephemeral local ports, synthetic files and fake credentials."""
import base64
from contextlib import redirect_stderr
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sys
from threading import Event, Thread
import unittest
from unittest.mock import patch, Mock
from urllib.parse import quote, urlsplit
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import webdav as dav
from yqk.common import BridgeError


MOVIE = b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 100
ROOT = "/dav/我的片库 + 共用/"
FILE = "練習帳 02+片段#1.mkv"
AUTH = "Basic " + base64.b64encode("小明:验证".encode()).decode()


def response(path, folder=False, size=len(MOVIE), status="200 OK"):
    obj = "<d:collection/>" if folder else ""
    return (f"<d:response><d:href>{escape(path)}</d:href><d:propstat><d:prop>"
            f"<d:resourcetype>{obj}</d:resourcetype><d:getcontentlength>{size}</d:getcontentlength>"
            f"</d:prop><d:status>HTTP/1.1 {status}</d:status></d:propstat></d:response>")


def listing(*rows):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<d:multistatus xmlns:d="DAV:">' + "".join(rows) + "</d:multistatus>").encode()


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _request(self):
        srv = self.server
        srv.requests.append((self.command, self.path, self.headers))
        if srv.status:
            self.send_response(srv.status)
            self.send_header("Location", "https://not-used.invalid/private")
            self.end_headers()
            return True
        if self.headers.get("Authorization") != AUTH:
            self.send_error(401)
            return True
        return False

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length")))
        if self._request():
            return
        self.send_response(207)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(self.server.xml)))
        self.end_headers()
        self.wfile.write(self.server.xml)

    def do_GET(self):
        if self._request():
            return
        start, stop = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
        data = self.server.movie
        stop = min(stop, len(data) - 1)
        self.send_response(206)
        self.send_header("Content-Length", str(stop - start + 1))
        self.send_header("Content-Range", self.server.content_range or f"bytes {start}-{stop}/{len(data)}")
        self.send_header("Set-Cookie", "private")
        self.end_headers()
        if self.server.block is not None:
            self.server.block.set()
            self.server.release.wait(3)
            return
        self.wfile.write(data[start:stop+1])


def read(url, method="GET", headers=None):
    parts = urlsplit(url)
    conn = http.client.HTTPConnection(parts.netloc, timeout=3)
    try:
        path = parts.path + ("?" + parts.query if parts.query else "")
        conn.request(method, path, headers=headers or {})
        with conn.getresponse() as res:
            return res.status, res.headers, res.read()
    finally:
        conn.close()


class Checks(unittest.TestCase):
    def test_restricted_origins(self):
        for host in ("127.0.0.1", "192.168.1.1", "[::1]"):
            with self.subTest(host=host), self.assertRaises(BridgeError):
                dav.Library("https://" + host + "/dav")
        for path in ("http://localhost", "file:///folder", "https://user:a@abc", "https://a?q",
                     "https://foo/#evil", "https://127.0.0.1:21", "https://local\\@host",
                     "https://loc%61l", "https://a\nb", "https://[::1]bogus"):
            with self.subTest(path=path), self.assertRaises(BridgeError):
                dav.Library(path)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("1.1.1.1", 80))]):
            with self.assertRaises(BridgeError) as context:
                dav.Library("http://example.org", "name", "private", allow_http=True)
            self.assertEqual(context.exception.code, "DAV_HTTP")

    def test_ip_classification(self):
        for ip in ("127.0.0.2", "0.0.0.0", "::", "169.254.169.254", "fe80::1", "224.0.0.1",
                   "::ffff:127.0.0.1", "64:ff9b::a9fe:a9fe", "fd00:ec2::254", "168.63.129.16",
                   "100.100.100.200", "ff02::1", "255.255.255.255"):
            self.assertFalse(dav._allowed(ipaddress.ip_address(ip), True, True), ip)
        for ip in ("100.64.1.1", "fd12::1", "10.8.0.19", "172.30.0.1", "192.168.0.3"):
            self.assertFalse(dav._allowed(ipaddress.ip_address(ip), False, True), ip)
            self.assertTrue(dav._allowed(ipaddress.ip_address(ip), True, False), ip)

    def test_mixed_dns_refused(self):
        records = [(2, 1, 6, "", (ip, 443)) for ip in ("1.1.1.1", "169.254.169.254")]
        with patch("socket.getaddrinfo", return_value=records), self.assertRaises(BridgeError):
            dav.Library("https://nas.invalid/dav", allow_private=True)

    def test_dns_deadline(self):
        release, stopped = Event(), Event()

        def resolve(*args, **kwargs):
            release.wait(3)
            stopped.set()
            return [(2, 1, 6, "", ("1.1.1.1", 443))]

        try:
            with patch.object(dav, "_TIMEOUT", 0.05), patch("socket.getaddrinfo", side_effect=resolve):
                with self.assertRaises(BridgeError) as caught:
                    dav.Library("https://nas.invalid/dav")
                self.assertEqual(caught.exception.code, "DAV_NETWORK")
        finally:
            release.set()
            self.assertTrue(stopped.wait(2))

    def test_segment_bypass(self):
        for path in ("/..", "/./file", "//evil", "/a//b", "/a%2fb", "/a%5cb", "/x%252f",
                     "/%2e%2e", "/．．", "/abc%00def", "/foo%0a", "/a;param", "/坏%fg", "/%ff",
                     "/%25u002e%25u002e", "/%25%32%65", "/a%EF%BC%8Fb", "/a%E2%88%95b"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                dav._parts(path)
        self.assertEqual(dav._parts("/%E4%B8%AD/%23EP1%20A+/%25"), ("中", "#EP1 A+", "%"))

    def test_media_probe(self):
        for prefix, expected in ((MOVIE, "matroska"), (b"\0\0\0\x18ftyp", "mov"), (b".RMF", "rm"),
                                 (b"FLV", "flv"), (b"OggS", "ogg"), (b"\0\0\1\xba", "mpeg"),
                                 (b"RIFF....AVI ", "avi"), (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "asf"),
                                 ((b"G" + b" " * 187) * 3, "mpegts")):
            self.assertEqual(dav._media(prefix), expected)
        for bad in (b"", b"#EXTM3U", b"<html>", b"file:///trick", b"ffconcat version 1.0"):
            with self.assertRaises(BridgeError):
                dav._media(bad)


class LocalDAV(unittest.TestCase):
    def setUp(self):
        srv = self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        srv.status = srv.content_range = srv.block = None
        srv.movie = MOVIE
        srv.xml = listing(response(quote(ROOT + FILE)))
        self.home = "http://127.0.0.1:%d" % srv.server_port
        srv.requests = []
        srv.release = Event()
        thread = Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.release.set)
        self.lib = dav.Library(self.home + ROOT, "小明", "验证", allow_http=True, allow_loopback=True)
        self.addCleanup(self.lib.close)

    def entry(self):
        return self.lib.browse()["items"][0]["id"]

    def test_browse_and_same_origin(self):
        self.srv.xml = listing(response(quote(ROOT), True), response(self.home + quote(ROOT + "EP10.mp4")),
                               response("EP2.mp4"), response("EP2.mp4"), response("剧集/", True),
                               response(quote(ROOT + FILE)), response(quote(ROOT) + "../bad.mkv"),
                               response("https://example.org/" + quote(ROOT + FILE)),
                               response(quote(ROOT + "dir/child.mp4")), response("absent.mkv", status="403 Forbidden"),
                               response("hidden.m3u8"), response("test.mp4?ref=share"),
                               response("%2E%2E%2Fprivate.mp4"), response("zero.mkv", size=0))
        with patch("socket.getaddrinfo", side_effect=AssertionError("re-resolved")):
            folder = self.lib.browse()
            self.assertEqual(folder, self.lib.browse())
        self.assertIsNone(folder["parent"])
        self.assertEqual([r["name"] for r in folder["items"]], ["剧集", "EP2.mp4", "EP10.mp4", FILE])
        self.assertNotIn(self.home, json.dumps(folder))
        command, path, headers = self.srv.requests[0]
        self.assertEqual((command, path, headers["Depth"]), ("PROPFIND", quote(ROOT), "1"))
        self.srv.xml = listing(response("A.mkv"))
        sub = self.lib.browse(folder["items"][0]["id"])
        self.assertEqual(sub["parent"], "")
        self.assertEqual(self.srv.requests[-1][1], quote(ROOT + "剧集/"))
        with self.assertRaises(BridgeError):
            self.lib.browse("/dav/not-approved")
        with self.assertRaises(BridgeError):
            self.lib.stream(folder["items"][0]["id"])

    def test_tls_uses_original_hostname(self):
        ctx = Mock()
        ctx.wrap_socket.side_effect = lambda sock, **kwargs: sock
        with patch("ssl.create_default_context", return_value=ctx):
            lib = dav.Library(self.home.replace("http:", "https:") + ROOT, "小明", "验证", allow_loopback=True)
            self.addCleanup(lib.close)
            self.assertEqual(lib.browse()["items"][0]["name"], FILE)
            self.assertEqual(ctx.wrap_socket.call_args.kwargs["server_hostname"], "127.0.0.1")
            self.assertIsNone(ctx.keylog_filename)

    def test_ignores_system_proxy(self):
        with patch.dict(os.environ, {k: "http://127.0.0.1:1" for k in
                                     ("HTTP_PROXY", "https_proxy", "ALL_PROXY", "http_proxy")}):
            self.assertEqual(read(self.lib.stream(self.entry())["url"])[2], MOVIE)

    def test_status_redaction_no_redirect(self):
        for status, code in ((302, "DAV_REDIRECT"), (401, "DAV_AUTH"), (404, "DAV_MISSING"), (500, "DAV_SERVER")):
            self.srv.status = status
            with self.assertRaises(BridgeError) as caught:
                self.lib.browse()
            self.assertEqual(caught.exception.code, code)
            for word in ("127.0.0.1", "验证", "小明", AUTH, "我的片库", "private"):
                self.assertNotIn(word, str(caught.exception.as_dict()))
        self.assertEqual(len(self.srv.requests), 4)

    def test_reject_entities_and_bad_xml(self):
        entity = b'<!DOCTYPE x [<!ENTITY a "1">]><x>&a;</x>'
        for doc in [entity, entity.decode().encode("utf-16"), b"<html/>", b"\xff", b"<d:multistatus>",
                    listing().replace(b"utf-8", b"utf-7")]:
            self.srv.xml = doc
            with self.assertRaises(BridgeError) as caught:
                self.lib.browse()
            self.assertEqual(caught.exception.code, "DAV_RESPONSE")

    def test_limits(self):
        with patch.object(dav, "MAX_XML", 64), self.assertRaises(BridgeError):
            self.lib.browse()
        self.srv.xml = listing(response("a.mp4"), response("b.mp4"))
        with patch.object(dav, "MAX_ENTRIES", 1), self.assertRaises(BridgeError):
            self.lib.browse()

    def test_seek_headers_and_revocation(self):
        key = self.entry()
        stream = self.lib.stream(key)
        self.assertEqual(self.lib.stream(key), stream)
        self.assertEqual(stream["format"], "matroska")
        url = stream["url"]
        self.assertNotIn(FILE, url)
        self.assertNotIn("验证", url)
        self.assertTrue(urlsplit(url).path.startswith("/yqk-dav/"))
        self.assertEqual(self.srv.requests[-1][1], quote(ROOT + FILE))
        self.assertEqual(len(self.srv.requests), 2)
        self.assertEqual(read(url, "HEAD")[0], 200)
        self.assertEqual(len(self.srv.requests), 2)
        self.assertEqual(read(url)[2], MOVIE)
        for value, expected in (("10-30", MOVIE[10:31]), ("-27", MOVIE[-27:]),
                                ("301-", MOVIE[301:]), ("10000-10500", MOVIE[10000:10501])):
            status, headers, data = read(url, headers={"Range": "bytes=" + value, "X-Extra": "bad"})
            self.assertEqual((status, data), (206, expected))
            self.assertIsNone(headers.get("Set-Cookie"))
            self.assertIsNone(self.srv.requests[-1][2].get("X-Extra"))
        self.lib.discard(key)
        self.assertEqual(read(url)[0], 404)
        self.assertNotEqual(self.lib.stream(key)["url"], url)
        self.lib.close()
        with self.assertRaises(BridgeError):
            self.lib.stream(key)

    def test_isolated_relay(self):
        stream = self.lib.stream(self.entry())
        url = stream["url"]
        with redirect_stderr(io.StringIO()) as output:
            for headers in ({"Origin": "null"}, {"Host": "bad.invalid"}, {"Referer": "bad"}):
                self.assertEqual(read(url, headers=headers)[0], 404)
            self.assertEqual(read(url + "?bad=1")[0], 404)
            self.assertEqual(read(url + "/extra")[0], 404)
            self.assertEqual(read(url, "POST")[0], 501)
            for value in ("-0", "6-5", "0-1,2-4", "99999999-", "3 - 4"):
                self.assertEqual(read(url, headers={"Range": "bytes=" + value})[0], 416)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(len(self.srv.requests), 2)

    def test_bad_source(self):
        key = self.entry()
        for status in (200, 302):
            self.srv.status = status
            with self.assertRaises(BridgeError):
                self.lib.stream(key)
        self.srv.status = None
        self.srv.content_range = "bytes 1-10/10"
        with self.assertRaises(BridgeError):
            self.lib.stream(key)
        self.srv.content_range = None
        self.srv.movie = b"#EXTM3U\nhttps://bad.invalid"
        with self.assertRaises(BridgeError) as caught:
            self.lib.stream(key)
        self.assertEqual(caught.exception.code, "DAV_FORMAT")

    def test_probe_timeout(self):
        key = self.entry()
        self.srv.block = Event()
        with patch.object(dav, "_TIMEOUT", 0.2), self.assertRaises(BridgeError):
            self.lib.stream(key)
        self.assertFalse(self.lib._active)
        self.assertFalse(self.lib._routes)
        self.assertIsNone(self.lib._relay)

    def test_abort_active_stream(self):
        key = self.entry()
        url = self.lib.stream(key)["url"]
        self.srv.block = Event()
        finished = Event()

        def reader():
            try:
                read(url)
            except (http.client.HTTPException, OSError):
                pass
            finally:
                finished.set()

        Thread(target=reader, daemon=True).start()
        self.assertTrue(self.srv.block.wait(3))
        self.lib.discard(key)
        self.assertTrue(finished.wait(1))
        self.assertEqual(read(url)[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
