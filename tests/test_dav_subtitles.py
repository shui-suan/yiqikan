"""Isolated DAV sidecars. Synthetic server with independent stream and caption responses."""
import asyncio
from contextlib import contextmanager
from pathlib import Path
import sys
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import quote, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_webdav as fixture
from yqk import subtitle_encoding as encoding, subtitles, webdav
from yqk.mpvipc import MpvError

STEM = fixture.FILE[:-4]
SRT = "1\n00:00:00,000 --> 00:00:39,900\n中文字幕测试\n".encode("gbk")
JAPANESE = "1\n00:00:00,000 --> 00:00:39,900\n日本語字幕です\n".encode("shift_jis")
VTT = b"WEBVTT\n\n00:00.000 --> 00:39.900\nHello\n"
ASS = (b"[Script Info]\r\nScriptType: v4.00+\r\n[Events]\r\n"
       b"Dialogue: 0,0:00:00.00,0:00:39.90,Default,,0,0,0,,Hello\r\n")


class DAV(fixture.Fixture):
    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length")))
        if self._request():
            return
        srv = self.server
        folder = unquote(self.path)
        rows = [fixture.response(quote(folder), True)]
        if folder == fixture.ROOT:
            rows += [fixture.response(quote(folder + fixture.FILE), size=len(srv.movie))]
            rows.extend(fixture.response(quote(folder + sub), True) for sub in ("Subs/", "Subtitles/"))
            rows.extend(srv.extra)
        for name, data in srv.captions.items():
            path = fixture.ROOT + name
            if path.rpartition("/")[0] + "/" == folder:
                rows.append(fixture.response(quote(path), size=srv.sizes.get(name, len(data))))
        xml = fixture.listing(*rows)
        self.send_response(207)
        self.send_header("Content-Length", str(len(xml)))
        self.end_headers()
        self.wfile.write(xml)

    def do_GET(self):
        key = unquote(self.path).removeprefix(fixture.ROOT)
        srv = self.server
        if key not in srv.captions:
            return super().do_GET()
        if self._request():
            return
        raw = srv.captions[key]
        status = srv.statuses.get(key, 206)
        self.send_response(status)
        if status == 206:
            self.send_header("Content-Range", f"bytes 0-{len(raw) - 1}/{len(raw)}")
        elif status == 302:
            self.send_header("Location", "http://never.invalid/redirect.srt")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if srv.wait:
            srv.wait.set()
            srv.go.wait(4)
        self.wfile.write(raw)


@contextmanager
def dav_server(movie=fixture.MOVIE):
    with fixture.ThreadingHTTPServer(("127.0.0.1", 0), DAV) as http:
        http.movie = movie
        http.requests, http.status, http.block, http.content_range = [], None, None, None
        http.extra, http.sizes, http.statuses, http.wait, http.go = [], {}, {}, None, Event()
        http.captions = {f"{STEM}.zh.srt": SRT, f"Subs/{STEM}.ja.srt": JAPANESE,
                         f"Subtitles/{STEM}.en.vtt": VTT}
        http.handle_error = lambda *args: None  # pending reads aborted during normal seeks
        thread = Thread(target=http.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield http
        finally:
            http.go.set()
            http.shutdown()
            thread.join(3)


class Discovery(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(dav_server())
        url = "http://127.0.0.1:%s%s" % (self.http.server_port, fixture.ROOT)
        self.lib = webdav.Library(url, "小明", "验证", allow_loopback=True, allow_http=True)
        self.addCleanup(self.lib.close)
        self.rows = self.lib.browse()["items"]
        self.key, = (row["id"] for row in self.rows if not row["folder"])
        self.lib.stream(self.key)
        self.http.requests.clear()

    def fetch(self):
        result = []
        for caption, lang in self.lib.captions(self.key):
            self.addCleanup(caption.close)
            self.assertFalse(caption.original)
            self.assertNotIn(STEM, caption.path)
            result.append((lang, caption.encoding, Path(caption.path).read_text(encoding="utf-8")))
        return result

    def test_sidecars_are_private_and_transcoded(self):
        self.assertNotIn(".srt", str(self.rows))
        self.http.captions[STEM + ".de.ASS"] = ASS
        self.http.captions[STEM + ".it.ssa"] = ASS
        self.http.statuses[STEM + ".zh.srt"] = 200
        with patch("socket.getaddrinfo", side_effect=AssertionError("unnecessary lookup")):
            results = self.fetch()
        self.assertEqual([(lang, codec) for lang, codec, _ in results],
                         [("de", "UTF-8"), ("it", "UTF-8"), ("zh", "GB18030"),
                          ("ja", "Shift-JIS"), ("en", "UTF-8")])
        self.assertIn("中文字幕测试", results[2][2])
        self.assertIn("日本語字幕です", results[3][2])
        for method, url, headers in self.http.requests:
            self.assertTrue(unquote(url).startswith(fixture.ROOT))
            self.assertEqual(headers["Authorization"], fixture.AUTH)
            if method == "GET":
                self.assertEqual(headers["Range"], "bytes=0-%d" % (webdav.MAX_CAPTION - 1))
        self.assertEqual(self.lib.browse()["items"], self.rows)

    def test_filter_and_origin(self):
        self.http.captions.update({name: SRT for name in (
            STEM + "0.srt", STEM + ".1.srt", STEM + ".lrc", "other.srt", "Subs/other.srt",
            f"Subs/extra/{STEM}.srt", f"other/{STEM}.srt", f"{STEM}.txt")})
        self.http.extra.extend(fixture.response(href) for href in (
            "https://other.invalid" + quote(fixture.ROOT + STEM + ".fr.srt"),
            quote(STEM) + ".es.srt?auth=secret", "%2e%2e/" + quote(STEM) + ".de.srt",
            "%2f" + quote(STEM) + ".fr.srt"))
        self.assertEqual(len(self.fetch()), 3)
        self.assertEqual(len(self.http.requests), 6)  # root, two immediate folders, three GETs

    def test_limits_and_bad_responses(self):
        self.http.sizes[STEM + ".zh.srt"] = webdav.MAX_CAPTION + 1
        self.http.statuses[f"Subs/{STEM}.ja.srt"] = 302
        self.http.captions[STEM + ".de.srt"] = b"#EXTM3U\nhttps://never.invalid"
        self.http.captions[STEM + ".es.srt"] = b"ffconcat version 1.0\nfile secret"
        self.http.captions[STEM + ".fr.srt"] = b"<html>login</html>"
        self.http.captions[STEM + ".fi.srt"] = SRT
        self.http.sizes[STEM + ".fi.srt"] = len(SRT) - 1
        self.assertEqual(self.fetch(), [("en", "UTF-8", VTT.decode())])
        self.assertFalse(any(".zh.srt" in row[1] for row in self.http.requests))
        self.http.captions = {f"{STEM}.{chr(97 + i)}a.srt": SRT for i in range(16)}
        self.assertEqual(len(self.fetch()), webdav.MAX_CAPTIONS)

    def test_read_cancelled_on_stream_discard(self):
        self.http.wait = Event()
        result = []
        thread = Thread(target=lambda: result.append(self.fetch()), daemon=True)
        thread.start()
        self.assertTrue(self.http.wait.wait(2))
        self.lib.discard(self.key)
        # A Windows socket already waiting in select() may see the late
        # response even after shutdown. Revocation must still win.
        self.http.go.set()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [[]])
        self.assertFalse(self.lib._active)
        self.assertEqual(self.fetch(), [])


class Attach(unittest.IsolatedAsyncioTestCase):
    async def remote(self):
        pending = asyncio.Queue()
        cap = encoding.prepare_remote(".srt", SRT)
        self.addCleanup(cap.close)
        lib = Mock()
        lib.captions.return_value = iter([(cap, "zh")])
        bridge = SimpleNamespace(
            entry=1, engine="mpv", loading=None, m={"path": "current"}, _caption_files={},
            _library=SimpleNamespace(library=lib, streams={"key": "current"}, formats={"current": "mov"}),
            mpv=SimpleNamespace(path="yiqikan-desktop-fixture", command=AsyncMock(), get=AsyncMock(return_value=[])),
            live_window=SimpleNamespace(live=False), _native_entry_matches=AsyncMock(return_value=True),
            post=lambda fn, *args: pending.put_nowait((fn, args)))
        await subtitles.restore(bridge)
        fn, args = await asyncio.wait_for(pending.get(), 3)
        await asyncio.wait_for(bridge._dav_sub_job, 3)
        return bridge, cap, fn, args

    async def test_failed_add_restores_video_container_and_cleans_file(self):
        b, cap, fn, args = await self.remote()
        b.mpv.command.side_effect = [None, MpvError("failed"), None]
        await fn(*args)
        option = "file-local-options/demuxer-lavf-format"
        self.assertEqual([call.args for call in b.mpv.command.await_args_list], [
            ("set_property", option, "srt"), ("sub-add", cap.path, "auto", "片库字幕", "zh"),
            ("set_property", option, "mov")])
        self.assertFalse(Path(cap.path).exists())

    async def test_stale_caption_not_attached_or_left_on_disk(self):
        for stale in ("entry", "native", "disconnect", "clear"):
            with self.subTest(stale=stale):
                bridge, cap, fn, args = await self.remote()
                if stale == "clear":
                    subtitles.clear(bridge)
                elif stale == "disconnect":
                    bridge._library.library = None
                elif stale == "entry":
                    bridge.entry += 1
                else:
                    bridge._native_entry_matches.return_value = False
                await fn(*args)
                bridge.mpv.command.assert_not_called()
                self.assertFalse(Path(cap.path).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
