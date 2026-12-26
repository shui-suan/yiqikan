"""Loopback HTTPS tests for the real feed reader, cache and release lifecycle.

No system trust store edits. OpenSSL is only used to issue a throw-away test
certificate for 127.0.0.1. Windows users can use the copy in Git for Windows.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.market import catalog, schema
from yqk.market.service import Market
from yqk.market.state import active

REST = "yiqikan.break"
SOURCE = schema.parse_index((ROOT / "market/index.v2.json").read_bytes())[REST]
FIRST = SOURCE["1.0.0"]
SECOND = SOURCE["1.1.0"]
V1 = schema.build_index([FIRST])
BOTH = schema.build_index([FIRST, SECOND])
ENDPOINT = "/shui-suan/yiqikan/main/market/index.v3.json"


class Feed(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers)))
        status, data, headers = self.server.response
        if self.path == ENDPOINT and getattr(self.server, "no_sprites", False):
            status, data, headers = 404, b"", []
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, str(value))
        self.end_headers()
        if getattr(self.server, "gate", None):
            self.server.gate.wait(3)
        self.wfile.write(data)


def openssl():
    tool = shutil.which("openssl")
    git = shutil.which("git")
    if not tool and git:
        path = Path(git).resolve().parents[1] / "usr/bin/openssl.exe"
        if path.exists():
            tool = str(path)
    return tool


def serve_tls(cleanup):
    """Serve a test-only feed, returning the endpoint and its throw-away trust root."""
    exe = openssl()
    if not exe:
        raise unittest.SkipTest("requires openssl for the temporary TLS server certificate")
    folder = tempfile.TemporaryDirectory()
    cleanup(folder.cleanup)
    key = str(Path(folder.name, "key.pem"))
    cert = str(Path(folder.name, "localhost.pem"))
    subprocess.run([exe, "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-days", "1", "-keyout", key, "-out", cert],
                   capture_output=True, check=True, timeout=15)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Feed)
    cleanup(server.server_close)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    url = "https://127.0.0.1:%d%s" % (server.server_port, ENDPOINT)
    server.requests = []
    threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
    cleanup(server.shutdown)
    return server, url, cert


class TestFeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, cls.url, cert = serve_tls(cls.addClassCleanup)
        cls.trust = ssl.create_default_context(cafile=cert)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bundled = root / "index.json"
        bundled.write_bytes(V1)
        self.market = Market(root, bundled)
        self.server.requests = []
        self.context = self.trust
        for item in (patch.object(catalog, "INDEX_URL", self.url),
                     patch("urllib.request.build_opener",
                           lambda *handlers: build_opener(ProxyHandler({}),
                             HTTPSHandler(context=self.context), *handlers))):
            item.start()
            self.addCleanup(item.stop)

    def fetch(self, data=BOTH, headers=None, status=200):
        if headers is None:
            headers = (("Content-Length", len(data)),)
        self.server.response = status, data, headers
        return self.market.dispatch("refresh", {"title": "private-title", "path": "private-path"})[0]

    def test_real_update_rollback_and_offline_reopen(self):
        def cmd(action, **kw):
            return self.market.dispatch(action, dict(id=REST, **kw))[0]

        def publish(action, obj):
            cmd(action, version=obj["version"], sha256=schema.digest(obj), grants=obj["permissions"])

        publish("install", FIRST)
        cmd("settings", settings={"minutes": 12})
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.fetch()["count"], 1)
        self.assertEqual(len(self.server.requests), 1)
        path, headers = self.server.requests[0]
        self.assertEqual(path, ENDPOINT)
        self.assertFalse({"cookie", "authorization", "referer", "content-length"} &
                         {k.lower() for k in headers})
        self.assertNotIn("private-", json.dumps(headers))
        self.assertEqual(cmd("detail")["update"], SECOND["version"])
        publish("update", SECOND)
        self.assertEqual(cmd("detail")["settings"], {"minutes": 12})
        with self.assertRaises(BridgeError):
            self.fetch(b"unavailable", status=503)
        self.market = Market(self.market.local.path.parent.parent, self.market.catalog.bundled)
        self.assertEqual(cmd("detail")["installed"], SECOND["version"])
        cmd("rollback")
        self.assertEqual(cmd("detail")["installed"], FIRST["version"])
        self.assertEqual(active(self.market.local.load()[0])["break"]["minutes"], 12)
        self.assertEqual(len(self.server.requests), 2)

    def test_pre_release_uses_only_the_original_v2_feed_after_404(self):
        self.server.no_sprites = True
        self.addCleanup(delattr, self.server, "no_sprites")
        self.assertEqual(self.fetch()["count"], 1)
        self.assertEqual([req[0] for req in self.server.requests], [ENDPOINT, ENDPOINT.replace("v3", "v2")])
        self.assertEqual(self.market.catalog.cache.name, "index.v3.json")
        self.assertFalse(self.market.catalog.cache.with_name("index.v2.json").exists())

    def test_untrusted_server_and_redirect_fail_closed(self):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with self.assertRaises(BridgeError):
            self.fetch()
        self.assertEqual(self.server.requests, [])
        self.context = self.trust
        with self.assertRaises(BridgeError):
            self.fetch(b"", [("Location", self.url + "?redirected")], status=302)
        self.assertEqual(len(self.server.requests), 1)
        self.assertFalse(self.market.catalog.cache.exists())

    def test_chunked_and_close_delimited(self):
        self.fetch(headers=[])
        chunks = (b"%x\r\n" % len(BOTH) + BOTH + b"\r\n0\r\n\r\n")
        self.fetch(chunks, [("Transfer-Encoding", "chunked")])
        self.assertEqual(self.market.catalog.cache.read_bytes(), BOTH)

    def test_premature_eof_preserves_prior_index(self):
        self.fetch(V1)
        for body, headers in (
            (BOTH, [("Content-Length", len(BOTH) + 42)]),
            (BOTH, [("Content-Length", -1)]),
            (BOTH, [("Content-Length", len(BOTH)), ("Content-Length", len(BOTH) + 42)]),
            (BOTH, [("Content-Length", len(BOTH)), ("Transfer-Encoding", "chunked")]),
            (BOTH, [("Transfer-Encoding", "other")]),
            (BOTH, [("Content-Length", schema.MAX_INDEX + 1)]),
            (b"%x\r\n" % len(BOTH) + BOTH + b"\r\n", [("Transfer-Encoding", "chunked")]),
        ):
            with self.subTest(headers=headers):
                with self.assertRaises(BridgeError):
                    self.fetch(body, headers)
                self.assertEqual(self.market.catalog.cache.read_bytes(), V1)
                self.assertFalse(any(self.market.catalog.root.glob("catalog-*.tmp")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
