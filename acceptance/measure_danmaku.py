"""Measure style changes on the loopback interface. No user data or internet."""
import json
import statistics
import tempfile
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from queue_adapter import SRC  # noqa: F401
from yqk import danmaku


def main():
    view = json.dumps({"code": 0, "data": {"cid": 10001, "title": "本机测试"}}).encode()
    body = "<i>" + "".join('<d p="%.2f,1,25,16777215">一起看 · %s</d>' % (i * .3, i)
                           for i in range(1500)) + "</i>"
    xml = zlib.compress(body.encode())
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            data = xml if self.path.endswith(".xml") else view
            time.sleep(.002)  # controlled service time, not an estimate of Bilibili latency
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    get = danmaku._get

    def loopback(url, proxy="", timeout=12):
        path = "/video.xml" if url.endswith(".xml") else "/view"
        return get("http://127.0.0.1:%d%s" % (server.server_port, path), timeout=timeout)

    try:
        with tempfile.TemporaryDirectory() as root, patch.object(danmaku, "_get", loopback):
            times = []
            opts = {"source": danmaku.SessionSource()} if hasattr(danmaku, "SessionSource") else {}
            for size in range(40, 51):
                started = time.perf_counter()
                path, _, kept, _ = danmaku.build("https://www.bilibili.com/video/av1", root, size=size, **opts)
                times.append(1000 * (time.perf_counter() - started))
                assert kept and ("\\fs%d}" % size) in open_text(path)
            assert calls.count("/view") == calls.count("/video.xml")
            print(json.dumps(dict(transport="loopback", items=1500, changes=10, calls=len(calls),
                                  first_ms=round(times[0], 3), change_ms=round(statistics.median(times[1:]), 3))))
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def open_text(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


if __name__ == "__main__":
    main()
