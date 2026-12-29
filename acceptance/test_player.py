"""在独立目录和独立 IPC 管道里验收真实 mpv 与桥。启动的实例无声、无窗口、不加载个人配置。"""
import asyncio
import json
import os
import shutil
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

from queue_adapter import SRC
from yqk import danmaku, runtime
from yqk.bridge import Bridge
from yqk.common import BridgeError
from yqk.config import Config
from yqk.server import Server

CHECK_VIDEO = Path(os.environ.get("YQK_CHECK_VIDEO") or SRC / "packaging/deps/SyncCheck.mkv")


def make_wave(path, seconds=30):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", ""))
        wav.writeframes(bytes(8000 * 2 * seconds))
    return str(path)


async def until(condition, timeout=5):
    async def loop():
        while not condition():
            await asyncio.sleep(0.02)
    await asyncio.wait_for(loop(), timeout)


async def cleanup_fixture(temp):
    # Windows may briefly retain the player's working directory after exit.
    # Retry only a sharing violation, and still fail if the handle stays open.
    for delay in (.05, .1, .2, .4, .8):
        try:
            temp.cleanup()
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32:
                raise
        await asyncio.sleep(delay)
    temp.cleanup()


class Player(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(prefix="yqk-accept-")
        self.addAsyncCleanup(cleanup_fixture, temp)
        self.root = Path(temp.name)
        self.a = make_wave(self.root / "示例 A.wav")
        self.b = make_wave(self.root / "示例 B.wav")
        endpoint = (r"\\.\pipe\yqk-accept-" + secrets.token_hex(10)
                    if os.name == "nt" else str(self.root / "mpv.sock"))
        binary = os.environ.get("YQK_MPV") or shutil.which("mpv") or str(SRC / "packaging" / "deps" / "mpv.exe")
        self.proc = subprocess.Popen([
            binary, "--no-config", "--load-scripts=no", "--no-terminal",
            "--idle=yes", "--vo=null", "--ao=null", "--force-window=no",
            "--ytdl=no", "--input-ipc-server=" + endpoint,
        ], stdin=subprocess.DEVNULL, cwd=str(self.root),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(self.stop_process)
        config = Config({"name": "review", "plugins": "", "panel": "no",
                         "auto_connect": "no", "danmaku": "no", "media_dirs": str(self.root)})
        self.bridge = Bridge(endpoint, config, script_dir=str(self.root), data_dir=str(self.root), control=True)
        self.task = asyncio.create_task(self.bridge.run())
        self.addAsyncCleanup(self.shutdown)
        await until(lambda: runtime.instances(str(self.root)) or self.task.done() or self.proc.poll() is not None)
        if self.task.done():
            self.task.result()
        self.assertIsNone(self.proc.poll(), "隔离 mpv 启动失败")
        self.assertFalse(self.bridge.plugins)
        self.addAsyncCleanup(self.drop_client)
        await self._connect_client()

    async def _connect_client(self):
        info = runtime.instances(str(self.root))[0]
        if os.name == "nt":
            loop = asyncio.get_running_loop()
            self.reader = asyncio.StreamReader()
            proto = asyncio.StreamReaderProtocol(self.reader)
            transport, _ = await loop.create_pipe_connection(lambda: proto, info["endpoint"])
            self.writer = asyncio.StreamWriter(transport, proto, self.reader, loop)
        else:
            self.reader, self.writer = await asyncio.open_unix_connection(info["endpoint"])
        hello = await self.command("hello", _origin="entry:desktop", token=info["token"], client="acceptance")
        self.assertEqual(hello["mode"], "live")

    async def drop_client(self):
        self.writer.close()
        await asyncio.wait_for(self.writer.wait_closed(), 2)

    def stop_process(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=5)

    async def shutdown(self):
        self.bridge.mpv.send_nowait("quit")
        try:
            await asyncio.wait_for(self.task, 3)
        except asyncio.TimeoutError:
            self.stop_process()
        finally:
            self.bridge.mpv.close()

    def send(self, kind, _origin="entry:acceptance", **payload):
        rid = secrets.token_hex(6)
        request = dict(v=1, kind="req", type=kind, id=rid, origin=_origin, payload=payload)
        self.writer.write((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
        return rid

    async def response(self):
        line = await asyncio.wait_for(self.reader.readline(), 6)
        self.assertLessEqual(len(line), 65536)
        result = json.loads(line)
        self.assertEqual(result["kind"], "res")
        return result

    async def command(self, kind, **payload):
        rid = self.send(kind, **payload)
        result = await self.response()
        self.assertEqual(result["id"], rid)
        if not result["ok"]:
            err = result["error"]
            raise BridgeError(err["code"], err["message"])
        return result["data"]

    async def market(self, action, **payload):
        return await self.command("market." + action, _origin="entry:desktop", **payload)

    async def install(self, pid):
        item = await self.market("detail", id=pid)
        obj = item["manifest"]
        await self.market("install", id=pid, version=obj["version"],
                          grants=obj["permissions"], sha256=item["sha256"])

    async def test_market_shared_settings(self):
        """A second desktop process changes grants without touching this bridge."""
        await self.command("open", input=self.a)
        await self.command("plugin.toggle", plugin_id="danmaku", enabled=True)
        plugin = self.bridge.plugins["danmaku"]
        original = plugin.get_ui_state()

        async def other(action):
            code = """
import sys
sys.path.insert(0, sys.argv[1])
from yqk.market.service import Market
service = Market(sys.argv[2])
pid = 'yiqikan.danmaku'
detail, _ = service.dispatch('detail', {'id': pid})
if sys.argv[3] == 'install':
    obj = detail['manifest']
    service.dispatch('install', {'id': pid, 'version': obj['version'],
        'sha256': detail['sha256'], 'grants': obj['permissions']})
else:
    service.dispatch('permissions', {'id': pid, 'grants': []})
"""
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-I", "-B", "-c", code, str(SRC / "scripts/yiqikan"), str(self.root), action)
            self.assertEqual(await proc.wait(), 0)

        self.assertIsNone(self.bridge.market)
        await other("install")
        await until(lambda: plugin.get_ui_state().get("preset"), 4)
        if sys.platform == "win32":
            # An OS sharing lock can block file reads while stat still works.
            # On release the saved timestamp/size/identity are all unchanged.
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
            kernel.CreateFileW.restype = wintypes.HANDLE
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            installed = self.root / "market/installed.json"
            handle = kernel.CreateFileW(str(installed), 0x80000000, 0, None, 3, 0, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                page = await self.market("list")
                self.assertTrue(page.get("blocked"))
                await until(lambda: plugin.get_ui_state() == original, 3)
            finally:
                kernel.CloseHandle(handle)
            await until(lambda: plugin.get_ui_state().get("preset"), 7)
        await other("revoke")
        await until(lambda: plugin.get_ui_state() == original, 4)
        await self.install("yiqikan.break")
        self.assertIsNotNone(self.bridge.market.clock)
        (self.root / "market/installed.json").unlink()
        await until(lambda: self.bridge.market.clock is None, 4)
        self.assertEqual((await self.market("list", filter="installed"))["total"], 0)
        self.assertEqual(await self.bridge.mpv.get("path"), self.a)
        self.assertFalse(await self.bridge.mpv.get("pause"))

    async def test_market(self):
        with self.assertRaises(BridgeError):
            await self.command("market.list")
        await self.command("open", input=self.a)
        await self.command("plugin.toggle", plugin_id="danmaku", enabled=True)
        plugin = self.bridge.plugins["danmaku"]
        original = plugin.get_ui_state()
        await self.install("yiqikan.danmaku")
        self.assertTrue(plugin.get_ui_state()["preset"])
        self.assertEqual(plugin.get_ui_state()["settings"]["area"], .4)
        await self.market("permissions", id="yiqikan.danmaku", grants=[])
        self.assertEqual(plugin.get_ui_state(), original)
        with self.assertRaises(BridgeError):
            await self.market("toggle", id="yiqikan.danmaku", enabled=True)
        await self.market("uninstall", id="yiqikan.danmaku")
        with self.assertRaises(BridgeError):
            await self.market("inspect", package='{"plugin":"../../evil.py"}')
        self.assertEqual((await self.market("list", filter="installed"))["total"], 0)
        self.assertEqual(await self.bridge.mpv.get("path"), self.a)
        self.assertFalse(await self.bridge.mpv.get("pause"))
        self.assertNotIn(str(self.root), json.dumps(await self.market("list"), ensure_ascii=False))

    @unittest.skipUnless(os.environ.get("YQK_WATCH_TEST") == "1", "开启 YQK_WATCH_TEST=1 验证真实一分钟提醒")
    async def test_market_watch(self):
        clip = CHECK_VIDEO
        self.assertTrue(clip.is_file())
        await self.install("yiqikan.break")
        await self.market("settings", id="yiqikan.break", settings={"minutes": 1})
        await self.command("open", input=str(clip))
        await until(lambda: self.bridge.frame_ready)
        await self.bridge.mpv.set("speed", .5)
        await asyncio.sleep(3)
        await self.command("control.pause")
        await until(lambda: self.bridge.m.get("pause"))
        clock = self.bridge.market.clock
        before = clock.elapsed
        await asyncio.sleep(2.2)
        self.assertEqual(before, clock.elapsed)
        with self.assertRaises(BridgeError):
            await self.command("market.clock")
        status = await self.market("clock")
        self.assertEqual(status["elapsed"], int(before))
        self.assertFalse(status["counting"])
        self.assertEqual(status["period"], 60)
        await self.command("control.play")
        await self.command("subscribe", topics=["toast"])
        event = json.loads(await asyncio.wait_for(self.reader.readline(), 68))
        self.assertEqual(event["type"], "ui.toast", event)
        self.assertIn("已观看 1 分钟", event["payload"]["text"])
        self.assertTrue(28 < await self.bridge.mpv.get("time-pos") < 36)
        self.assertFalse(await self.bridge.mpv.get("pause"))

    async def _subtitles(self):
        clip = CHECK_VIDEO
        if not clip.is_file():
            self.skipTest("需要便携包的 SyncCheck.mkv")
        await self.command("open", input=str(clip))
        await until(lambda: self.bridge.frame_ready)
        m = self.bridge.mpv
        await m.set("pause", True)
        sub = self.root / "私人文件名.srt"
        sub.write_text("1\n00:00:00,000 --> 00:00:10,000\n一起看 · 中文字幕\n", encoding="utf-8")
        await m.command("sub-add", str(sub), "select", "私人文件名")
        ass = self.root / "弹幕.ass"
        lines = [(0, 1, 25, 0xff00ff, "滚动弹幕 · MOVING")]
        ass.write_text(danmaku.to_ass(lines, size=60, opacity=1)[0], encoding="utf-8-sig")
        return m, str(ass)

    async def _property(self, name, expected):
        async def wait():
            while await self.bridge.mpv.get(name) != expected:
                await asyncio.sleep(.02)
        await asyncio.wait_for(wait(), 3)

    async def test_audio_presets(self):
        from yqk.market.playback import LABEL, audio_graph
        from preset_samples import signal_levels
        m = self.bridge.mpv
        await self.command("open", input=self.a)
        await m.command("af", "add", "@other:lavfi=[volume=0.9]")
        original = await m.get("af")
        volume = await m.get("volume")
        base, peak = await asyncio.to_thread(signal_levels, self.proc.args[0], self.root)
        measured = {}
        for name in ("quiet", "dialogue", "cinema"):
            pid = "yiqikan." + name
            await self.install(pid)
            settings = (await self.market("detail", id=pid))["settings"]
            graph = audio_graph(settings)
            expected = original + [dict(name="lavfi", label=LABEL, enabled=True, params={"graph": graph})]
            await self._property("af", expected)
            if name == "quiet":
                quiet_chain = expected
            measured[name] = await asyncio.to_thread(signal_levels, self.proc.args[0], self.root, graph)
            self.assertLessEqual(measured[name][1], settings["ceiling"] + .1)
            self.assertEqual(await m.get("volume"), volume)
            self.assertFalse(await m.get("pause"))
        quiet, quiet_peak = measured["quiet"]
        self.assertGreater(peak - quiet_peak, 4)
        self.assertLess(quiet[3] - quiet[2], base[3] - base[2] - 8)
        self.assertGreater(measured["dialogue"][0][1] - base[1], 2.5)
        self.assertGreater(measured["cinema"][0][0] - base[0], 1)
        print("PCM dBFS", [round(x, 2) for x in base], "->",
              {k: [round(x, 2) for x in (*v, p)] for k, (v, p) in measured.items()})
        await self.command("open", input=self.b)
        await self._property("af", expected)
        await self.market("permissions", id="yiqikan.cinema", grants=[])
        await self._property("af", original)
        await self.market("toggle", id="yiqikan.quiet", enabled=True)
        await self._property("af", quiet_chain)
        await self.market("uninstall", id="yiqikan.quiet")
        await self._property("af", original)

    async def _reattach_presets(self, revoke=False):
        m = self.bridge.mpv
        original_pid, old_entry = self.proc.pid, self.bridge.entry
        await self.drop_client()
        m.close()
        await asyncio.wait_for(self.task, 4)
        if revoke:
            from yqk.market.service import Market
            other = Market(self.root)
            for pid in ("yiqikan.quiet", "yiqikan.large-text"):
                other.dispatch("permissions", {"id": pid, "grants": []})
        self.bridge = Bridge(m.path, self.bridge.cfg, script_dir=str(self.root),
                             data_dir=str(self.root), control=True)
        self.task = asyncio.create_task(self.bridge.run())
        await until(lambda: runtime.instances(str(self.root)) or self.task.done())
        await self._connect_client()
        await until(lambda: self.bridge.frame_ready)
        self.assertEqual((self.proc.pid, self.bridge.entry), (original_pid, old_entry))

    async def test_presets_revoked_during_bridge_restart(self):
        from yqk.market.playback import SESSION
        m, _ = await self._subtitles()
        original_size, original_chain = await m.get("sub-font-size"), await m.get("af")
        await self.install("yiqikan.quiet")
        await self.install("yiqikan.large-text")
        await self._property("sub-font-size", 54)
        self.assertNotEqual(await m.get("af"), original_chain)
        await self._reattach_presets(revoke=True)
        await self._property("sub-font-size", original_size)
        await self._property("af", original_chain)
        await self._property(SESSION, {})
        self.assertFalse((await self.market("list"))["slots"])

    async def test_presets_survive_bridge_restart(self):
        # The host can restart the controller without restarting mpv. Old
        # presets must still be reversible, including manual per-file edits.
        m, _ = await self._subtitles()
        await m.set("file-local-options/sub-font-size", 39)
        before = await m.get("af")
        await self.install("yiqikan.quiet")
        await self.install("yiqikan.large-text")
        await self._property("sub-font-size", 54)
        await m.set("file-local-options/sub-pos", 83)
        await self._reattach_presets()
        self.assertEqual(await self.bridge.mpv.get("sub-font-size"), 54)
        await self.market("permissions", id="yiqikan.large-text", grants=[])
        await self.market("uninstall", id="yiqikan.quiet")
        await self._property("af", before)
        await self._property("sub-font-size", 39)
        await self._property("sub-pos", 83)
        self.assertTrue(await self.bridge.mpv.get("pause"))

    async def test_subtitle_room_survives_bridge_restart(self):
        # The controls cover the picture while the controller restarts. The
        # new one first undoes the shift, then the page reports it again.
        m, _ = await self._subtitles()
        size = await m.get("sub-font-size")

        async def cover(bottom, smooth=False):
            await self.bridge.subtitle_room.command({"top": 0, "bottom": bottom, "smooth": smooth})
        await cover(.13)
        await self._property("sub-pos", 87)
        await self.install("yiqikan.large-text")
        await self._property("sub-font-size", 54)
        self.assertEqual(await m.get("sub-pos"), 87)
        await self._reattach_presets()
        await self._property("sub-pos", 94)            # the preset's own position
        await cover(.3, smooth=True)
        await self._property("sub-pos", 70)
        await self.market("permissions", id="yiqikan.large-text", grants=[])
        await self._property("sub-font-size", size)
        self.assertEqual(await self.bridge.mpv.get("sub-pos"), 70)
        await cover(0, smooth=True)
        await self._property("sub-pos", 100)

    async def test_subtitle_presets_with_danmaku(self):
        m, ass = await self._subtitles()
        layer = "danmaku/danmaku"
        await self.bridge.set_overlay(layer, ass, "弹幕")
        await m.command("seek", 4, "absolute+exact")
        await asyncio.sleep(.2)
        primary, overlay = await m.get("sid"), await m.get("secondary-sid")
        size = await m.get("sub-font-size")

        async def image(name, mode="subtitles"):
            output = self.root / (name + ".png")
            await m.command("screenshot-to-file", str(output), mode)
            return output.read_bytes()

        video = await image("video", "video")
        both = await image("before")
        await m.set("sub-visibility", False)
        alone = await image("danmaku")
        self.assertTrue(alone != video and both != alone)
        await self.install("yiqikan.large-text")
        await self._property("sub-font-size", 54)
        await self._property("sub-back-color", "#99000000")
        self.assertTrue(alone == await image("danmaku-after"), "changed the ASS overlay")
        await m.set("sub-visibility", True)
        self.assertTrue(both != await image("styled"))
        self.assertEqual((await m.get("sid"), await m.get("secondary-sid")), (primary, overlay))
        self.assertIn("中文字幕", await m.get("sub-text"))
        self.assertIn("滚动弹幕", await m.get("secondary-sub-text"))
        await self.market("toggle", id="yiqikan.large-text", enabled=False)
        await self._property("sub-font-size", size)
        self.assertTrue(both == await image("restored"))
        await self.market("toggle", id="yiqikan.large-text", enabled=True)
        await self._property("sub-font-size", 54)
        await self.bridge.clear_overlay(layer)
        # Some mpv versions use the primary slot for an ASS overlay.
        await m.command("sub-add", ass, "select", "弹幕")
        await self._property("current-tracks/sub/codec", "ass")
        await self._property("sub-font-size", size)
        await m.set("sid", primary)
        await self._property("sub-font-size", 54)
        await m.set("file-local-options/sub-font-size", 46)
        await self.market("permissions", id="yiqikan.large-text", grants=[])
        await self._property("sub-border-style", "outline-and-shadow")
        self.assertEqual(await m.get("sub-font-size"), 46)

    async def test_preset_follows_embedded_text_only(self):
        from preset_samples import embedded_sample
        m = self.bridge.mpv
        await self.command("open", input=str(CHECK_VIDEO))
        await until(lambda: self.bridge.frame_ready)
        start = await m.get("sub-font-size")
        await self.install("yiqikan.captions")
        await self.market("detail", id="yiqikan.captions")
        self.assertEqual(await m.get("sub-font-size"), start)
        jpeg = self.root / "frame.jpg"
        await m.command("screenshot-to-file", str(jpeg), "video")
        movie = self.root / "embedded.mkv"
        movie.write_bytes(embedded_sample(jpeg.read_bytes()))
        await self.command("open", input=str(movie))
        await until(lambda: self.bridge.frame_ready)
        await m.set("pause", True)
        await self.command("control.subtitle", _origin="entry:desktop", entry=self.bridge.entry, id=1)
        await m.command("seek", 1, "absolute+exact")
        await self._property("sub-text", "Embedded text")
        await self._property("sub-font-size", 42)
        self.assertFalse(await m.get("track-list/1/external"))
        await self.market("settings", id="yiqikan.captions",
                          settings={"size": 50, "outline": 2, "position": 91, "background": .4})
        await self._property("sub-font-size", 50)
        await self._property("sub-pos", 91)
        await self.command("open", input=str(CHECK_VIDEO))
        await self._property("sub-font-size", start)
        self.assertFalse(await m.get("sid"))

    async def test_subtitle_coexist(self):
        m, ass = await self._subtitles()
        layer = "danmaku/danmaku"
        primary = await m.get("sid")
        initial = await m.get("secondary-sub-ass-override")
        await self.bridge.set_overlay(layer, ass, "B站弹幕")
        self.assertEqual(await m.get("sid"), primary)
        self.assertTrue(await m.get("secondary-sid"))
        self.assertIn(await m.get("secondary-sub-ass-override"), (False, "no"))
        for t in (1, 4):
            await m.command("seek", t, "absolute+exact")
            await asyncio.sleep(.2)
            self.assertIn("中文字幕", await m.get("sub-text"))
            self.assertIn("滚动弹幕", await m.get("secondary-sub-text"))
            if os.environ.get("YQK_SHOTS"):
                shot = Path(os.environ["YQK_SHOTS"]) / ("sub-both-%d.png" % t)
                await m.command("screenshot-to-file", str(shot), "subtitles")
        await self.command("control.sub_visibility", visible=False)
        self.assertFalse(await m.get("secondary-sub-visibility"))
        self.assertTrue(await m.get("sub-visibility"))
        await self.bridge.set_overlay(layer, ass, "B站弹幕")
        self.assertFalse(await m.get("secondary-sub-visibility"))
        await self.bridge.clear_overlay(layer)
        self.assertEqual(await m.get("sid"), primary)
        self.assertFalse(await m.get("secondary-sid"))
        self.assertEqual(await m.get("secondary-sub-ass-override"), initial)
        self.assertTrue(await m.get("secondary-sub-visibility"))
        self.assertEqual(sum(t["type"] == "sub" for t in await m.get("track-list")), 1)

    async def test_subtitle_controls(self):
        m, ass = await self._subtitles()

        async def request(kind="control.subtitles", **kw):
            return await self.command(kind, _origin="entry:desktop", **kw)

        state = await request()
        entry = state["entry"]
        self.assertTrue(state["tracks"][0]["selected"])
        self.assertNotIn("私人文件名", str(state))
        self.assertNotIn(str(self.root), str(state))
        await self.bridge.set_overlay("danmaku/danmaku", ass, "B站弹幕")
        state = await request()
        self.assertEqual(len(state["tracks"]), 1)
        sid = await m.get("secondary-sid")
        for kw in [dict(delay=100), dict(visible=1), dict(id=sid), dict(id=True)]:
            with self.assertRaises(BridgeError):
                await request("control.subtitle", entry=entry, **kw)
        state = await request("control.subtitle", entry=entry, delay=.25)
        self.assertEqual(state["delay"], .25)
        self.assertEqual(await m.get("sub-delay"), .25)
        self.assertEqual(await m.get("secondary-sub-delay"), 0)
        state = await request("control.subtitle", entry=entry, visible=False)
        self.assertFalse(state["visible"])
        self.assertTrue(await m.get("secondary-sub-visibility"))
        extra = self.root / "英文字幕.vtt"
        extra.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:09.000\nMovie night\n", encoding="utf-8")
        with self.assertRaises(BridgeError):
            await self.command("control.subtitle_file", entry=entry, path=str(extra))
        for path in [str(self.root), self.a, "https://example.org/a.srt", str(self.root / "missing.srt")]:
            with self.assertRaises(BridgeError):
                await request("control.subtitle_file", entry=entry, path=path)
        state = await request("control.subtitle_file", entry=entry, path=str(extra))
        self.assertEqual(len(state["tracks"]), 2)
        self.assertTrue(state["tracks"][-1]["selected"])
        self.assertTrue(state["visible"])
        self.assertNotIn("英文字幕", str(state))
        self.assertNotIn("英文字幕", str(self.bridge.snapshot()))
        state = await request("control.subtitle_file", entry=entry, path=str(extra))
        self.assertEqual(len(state["tracks"]), 2)
        await request("control.subtitle", entry=entry, id=1)
        self.assertEqual(await m.get("sid"), 1)
        self.assertEqual(await m.get("secondary-sid"), sid)
        await self.command("open", input=self.b)
        self.assertEqual(await m.get("sub-delay"), 0)
        with self.assertRaises(BridgeError) as stale:
            await request("control.subtitle_file", entry=entry, path=str(extra))
        self.assertEqual(stale.exception.code, "STALE_MEDIA")
        self.assertFalse(any(t["type"] == "sub" for t in await m.get("track-list")))

    async def test_subtitle_busy(self):
        m, ass = await self._subtitles()
        second = self.root / "second.srt"
        shutil.copyfile(self.root / "私人文件名.srt", second)
        await m.command("sub-add", str(second), "auto", "第二字幕")
        await m.set("secondary-sid", 2)
        with self.assertRaises(BridgeError) as err:
            await self.bridge.set_overlay("danmaku/danmaku", ass, "B站弹幕")
        self.assertEqual(err.exception.code, "SUBTITLE_BUSY")
        self.assertEqual((await m.get("sid"), await m.get("secondary-sid")), (1, 2))
        self.assertEqual(sum(t["type"] == "sub" for t in await m.get("track-list")), 2)

    async def test_quality_burst(self):
        clip = CHECK_VIDEO
        if not clip.is_file():
            self.skipTest("需要便携包的 SyncCheck.mkv")
        await self.command("open", input=str(clip))
        await until(lambda: self.bridge.frame_ready)
        # Extra local tracks use the real demuxer / decoder without a vendor account.
        for i in range(2):
            extra = self.root / ("清晰度%d.mkv" % i)
            shutil.copyfile(clip, extra)
            await self.bridge.mpv.command("video-add", str(extra), "auto")
        tracks = await self.command("control.qualities")
        ids = sorted(t["id"] for t in tracks["tracks"])
        self.assertEqual(len(ids), 3, tracks)
        first, second, third = ids
        actual = []
        original = self.bridge.mpv.command

        async def counted(*args, **kwargs):
            if args[:2] == ("set_property", "vid"):
                actual.append(args[2])
            return await original(*args, **kwargs)
        self.bridge.mpv.command = counted
        for vid in [second, first, third, second, first, third]:
            await self.command("control.quality", id=vid, entry=tracks["entry"])
        await until(lambda: self.bridge.m.get("vid") == third, 6)
        await asyncio.sleep(.3)
        self.assertIsNone(self.proc.poll())
        self.assertGreater(await self.bridge.mpv.get("time-pos"), .1)
        self.assertEqual(actual, [second, third])
        await self.command("control.quality", id=first, entry=tracks["entry"])
        await self.command("open", input=self.b)
        await asyncio.sleep(1.3)
        self.assertEqual(await self.bridge.mpv.get("path"), self.b)
        self.assertFalse(await self.bridge.mpv.get("vid"))

    @unittest.skipUnless(os.environ.get("YQK_QUALITY_TEST"), "设置 YQK_QUALITY_TEST=1 运行真实四轨长测")
    async def test_quality_cycles(self):
        # Real independent decoders. The network and a CDN cannot affect this test.
        clips = []
        for h in (360, 270, 216, 180):
            path = self.root / ("画质-%s.mkv" % h)
            await asyncio.to_thread(subprocess.run, [
                self.proc.args[0], "--no-config", "--load-scripts=no", "--no-audio",
                "--frames=1050", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=28",
                "--of=matroska", "--o=" + str(path),
                "av://lavfi:testsrc=size=%dx%d:rate=15:duration=70" % (h * 16 // 9, h)
            ], cwd=self.root, capture_output=True, check=True, timeout=32,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            clips.append(path)
        await self.command("open", input=str(clips[0]))
        b = self.bridge
        await until(lambda: b.frame_ready)
        for path in clips[1:]:
            await b.mpv.command("video-add", str(path), "auto")
        tracks = await self.command("control.qualities")
        ids = {t["height"]: t["id"] for t in tracks["tracks"]}
        self.assertEqual(set(ids), {360, 270, 216, 180})
        playing = b.item_id
        for i, height in enumerate([270, 216, 180, 360] * 6):
            if i == 8:
                await self.command("control.pause")
                await until(lambda: b.m.get("pause"))
            start = await b.mpv.get("time-pos")
            await self.command("control.quality", id=ids[height], entry=tracks["entry"])
            await until(lambda: b.m.get("height") == height and b.m.get("vid") == ids[height], 5)
            self.assertEqual(b.item_id, playing)
            self.assertEqual(b.entry, tracks["entry"])
            if i == 8:
                self.assertTrue(await b.mpv.get("pause"))
                await self.command("control.play")
            await until(lambda: b.pos is not None and b.pos >= start + .15, 4)
            self.assertIsNone(self.proc.poll())
        self.assertEqual(len(b.store.load()["items"]), 1)

    async def test_solo(self):
        loaded = await self.command("open", input=self.a, start_pos=3.5)
        self.assertEqual(loaded["status"], "loaded")
        self.assertEqual(await self.bridge.mpv.get("path"), self.a)
        await until(lambda: self.bridge.pos is not None)
        start = await self.bridge.mpv.get("time-pos")
        self.assertAlmostEqual(start, 3.5, delta=1)
        await until(lambda: self.bridge.playback_state()["ready"])
        self.assertFalse(self.bridge.playback_state()["has_video"])
        result = await self.command("queue.add", items=[{"input": self.b, "start_pos": 7}])
        await asyncio.sleep(.25)
        self.assertEqual(await self.bridge.mpv.get("path"), self.a)
        self.assertGreater(await self.bridge.mpv.get("time-pos"), start)
        self.assertEqual(self.bridge.item_id, loaded["item_id"])
        self.assertEqual(result["total"], 2)
        selected = await self.command("queue.select", id=result["ids"][0])
        self.assertEqual(selected["status"], "loaded")
        self.assertEqual(selected["item_id"], result["ids"][0])
        self.assertEqual(await self.bridge.mpv.get("path"), self.b)
        await self.command("control.pause")
        self.assertTrue(await self.bridge.mpv.get("pause"))
        await self.command("control.play")
        self.assertFalse(await self.bridge.mpv.get("pause"))

    async def test_history(self):
        long = make_wave(self.root / "长片.wav", 90)
        await self.command("open", input=long, start_pos=40)
        await until(lambda: (self.bridge.pos or 0) >= 40)
        await self.command("control.pause")
        await until(lambda: self.bridge.history.page()["items"])
        saved = (await self.command("history.list"))["items"]
        self.assertEqual(len(saved), 1)
        self.assertAlmostEqual(saved[0]["pos"], 40, delta=2)
        self.assertNotIn(self.root.name, json.dumps(saved, ensure_ascii=False))
        await self.command("open", input=self.a)
        resumed = await self.command("history.resume", id=saved[0]["id"])
        self.assertEqual(resumed["status"], "loaded")
        await until(lambda: self.bridge.pos is not None and self.bridge.m.get("path") == long)
        self.assertAlmostEqual(await self.bridge.mpv.get("time-pos"), 38, delta=1.5)
        cleared = await self.command("history.clear")
        self.assertEqual(cleared["items"], [])

    async def test_path(self):
        added = await self.command("queue.add", items=[{"input": self.a}])
        row = self.bridge.store.get(added["ids"][0])
        self.assertEqual(row["local_path"], self.a)
        for result in (await self.command("hello"), await self.command("queue.list")):
            encoded = json.dumps(result, ensure_ascii=False)
            self.assertNotIn("local_path", encoded)
            self.assertNotIn(self.root.name, encoded)

    async def test_load_failed(self):
        bad = self.root / "无法解码.wav"
        bad.write_bytes(b"invalid")
        with self.assertRaises(BridgeError) as exc:
            await self.command("open", input=str(bad))
        self.assertEqual(exc.exception.code, "LOAD_FAILED")
        self.assertEqual((await self.command("queue.list"))["total"], 0)
        self.assertEqual((await self.command("open", input=self.a))["status"], "loaded")

    async def test_client_disconnect(self):
        await self.command("open", input=self.a)
        await until(lambda: self.bridge.pos is not None)
        before = await self.bridge.mpv.get("time-pos")
        await self.drop_client()
        await asyncio.sleep(.25)
        self.assertIsNone(self.proc.poll())
        self.assertGreater(await self.bridge.mpv.get("time-pos"), before)

    async def delayed_media(self, selected=False, title=None):
        # 仅在本机提供合成音频，主动控制何时返回首个文件，避免依赖外部网络。
        started, release = asyncio.Event(), asyncio.Event()
        body = Path(self.a).read_bytes()
        if title:
            def chunk(name, data):
                return name + len(data).to_bytes(4, "little") + data + b"\0" * (len(data) % 2)
            info = chunk(b"LIST", b"INFO" + chunk(b"INAM", title.encode("utf-8") + b"\0"))
            offset = body.index(b"data")
            body = chunk(b"RIFF", body[8:offset] + info + body[offset:])

        async def serve(reader, writer):
            try:
                request = await reader.readuntil(b"\r\n\r\n")
                if request.startswith(b"GET /a.wav "):
                    started.set()
                    await release.wait()
                header = ("HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\n"
                          "Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body))
                writer.write(header.encode("ascii") + body)
                await writer.drain()
            except (OSError, asyncio.IncompleteReadError):
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(release.set)
        base = "http://127.0.0.1:%d/" % server.sockets[0].getsockname()[1]
        if selected:
            stored = await self.command("queue.add", items=[{"input": base + "a.wav"}])
            rid = self.send("queue.select", id=stored["ids"][0], trust_once=True)
        else:
            rid = self.send("open", input=base + "a.wav", trust_once=True)
        await asyncio.wait_for(started.wait(), 4)
        return rid, release, base

    async def test_queue_responsive_during_open(self):
        rid, release, _ = await self.delayed_media()
        queued = await self.command("queue.add", items=[{"input": self.b}])
        self.assertEqual(queued["total"], 1)
        release.set()
        result = await self.response()
        self.assertEqual(result["id"], rid)
        self.assertEqual(result["data"]["status"], "loaded")

    async def test_delayed_short_link_cancellation(self):
        await self.command("open", input=self.a)
        called, gate = threading.Event(), threading.Event()

        def resolve(url):
            called.set()
            gate.wait(3)
            return "https://example.invalid/video"

        with patch("yqk.bridge.expand_short_url", resolve):
            try:
                first = self.send("open", input="https://b23.tv/offline")
                await until(called.is_set)
                await self.command("control.pause")
                self.assertTrue(await self.bridge.mpv.get("pause"))
                second = self.send("open", input=self.b)
                answers = {r["id"]: r for r in [await self.response(), await self.response()]}
                self.assertTrue(answers[first]["error"]["interrupted"])
                self.assertEqual(answers[second]["data"]["status"], "loaded")
                self.assertFalse(gate.is_set())
            finally:
                gate.set()
        await until(lambda: not self.bridge._short_reads)
        await self.command("queue.list")
        self.assertIsNone(self.bridge.pending_trust)
        self.assertEqual(await self.bridge.mpv.get("path"), self.b)

    async def test_url_title_and_removal_while_waiting(self):
        await self.command("open", input=self.b)
        rid, release, base = await self.delayed_media(selected=True, title="Track A")
        page = await self.command("queue.list")
        row = next(it for it in page["items"] if it.get("uri") == base + "a.wav")
        deletion = self.send("queue.remove", id=row["id"])
        answers = {r["id"]: r for r in [await self.response(), await self.response()]}
        self.assertTrue(answers[deletion]["ok"])
        self.assertEqual(answers[rid]["error"]["code"], "LOAD_FAILED")
        self.assertTrue(answers[rid]["error"]["interrupted"])
        release.set()
        await asyncio.sleep(.3)
        self.assertTrue(await self.bridge.mpv.get("idle-active"))
        self.assertIsNone(await self.bridge.mpv.get("path"))
        self.assertIsNone(self.bridge.playback_state()["item_id"])
        self.assertFalse(self.bridge.playback_state()["loading"])
        self.assertEqual((await self.command("queue.list"))["total"], 1)
        trash = await self.command("queue.trash.list", _origin="entry:desktop")
        self.assertEqual(trash["items"][0]["id"], row["id"])
        await self.command("open", input=self.b)
        opened = await self.command("open", input=base + "b.wav", trust_once=True)
        await until(lambda: self.bridge.store.get(opened["item_id"]).get("title") == "Track A")
        self.assertEqual(self.bridge.history.session["title"], "Track A")
        self.assertEqual(self.bridge.playback_state()["title"], "Track A")

    async def test_other_media_cannot_confirm_pending_open(self):
        rid, release, base = await self.delayed_media()
        try:
            # 第一个视频尚未出数据，用户在 mpv 内打开另一个网址。
            await self.bridge.mpv.command("loadfile", base + "b.wav", "replace")
            result = await self.response()
            self.assertEqual(result["id"], rid)
            self.assertFalse(result["ok"], "其他视频的 file-loaded 被误认成第一个网址加载成功")
            await until(lambda: self.bridge.m["path"] == base + "b.wav")
        finally:
            release.set()

    async def test_unknown_domain(self):
        await self.command("open", input=self.a)
        with self.assertRaises(BridgeError) as exc:
            await self.command("open", input="https://example.invalid/test")
        self.assertEqual(exc.exception.code, "UNTRUSTED_DOMAIN")
        self.assertEqual(await self.bridge.mpv.get("path"), self.a)

    async def join_room(self):
        server = Server()
        await server.start(host="127.0.0.1", port=0)
        self.addAsyncCleanup(server.stop)
        await self.command("plugin.toggle", plugin_id="sync", enabled=True)
        await self.command("plugin.call", plugin_id="sync", action="connect", args={
            "room": "accept", "name": "review", "server": "127.0.0.1:%d" % server.port})
        await until(lambda: self.bridge.plugins["sync"].get_ui_state()["connected"])
        return server.rooms["accept"]

    async def test_room_isolation(self):
        await self.command("open", input=self.a)
        added = await self.command("queue.add", items=[{"input": self.b}])
        room = await self.join_room()
        await self.command("queue.select", id=added["ids"][0])
        await until(lambda: room.members["review"].report is not None)
        self.assertEqual(room.items, [])
        self.assertIsNone(room.members["review"].public()["file"])
        before = await self.command("queue.list")
        await self.command("plugin.call", plugin_id="sync", action="share_item",
                           args={"id": added["ids"][0], "play": False})
        await until(lambda: len(room.items) > 0)
        self.assertEqual([i.get("name") for i in room.items], [Path(self.b).name])
        self.assertNotIn(self.root.name, json.dumps(room.items))
        await self.command("plugin.call", plugin_id="sync", action="disconnect")
        self.assertEqual(await self.command("queue.list"), before)
        await self.command("plugin.toggle", plugin_id="sync", enabled=False)
        self.assertEqual(await self.command("queue.list"), before)
        self.assertEqual((await self.command("open", input=self.a))["status"], "loaded")

    async def test_direct_mpv_open_is_private(self):
        await self.command("queue.add", items=[{"input": self.a}, {"input": self.b}])
        room = await self.join_room()
        # 直接向真实播放器发 loadfile，模拟拖放文件，不经过桥的 open。
        await self.bridge.mpv.command("loadfile", self.b, "replace")
        await until(lambda: self.bridge.m["path"] == self.b)
        await until(lambda: room.members["review"].report is not None)
        self.assertEqual(room.items, [], "未主动分享，房间却收到个人片单中的文件")
        self.assertIsNone(room.members["review"].public()["file"])

    async def test_queue_request_limit(self):
        items = [{"input": "https://example.org/video/%d" % i} for i in range(51)]
        with self.assertRaises(BridgeError) as exc:
            await self.command("queue.add", items=items)
        self.assertEqual(exc.exception.code, "BAD_REQUEST")
        self.assertEqual((await self.command("queue.list"))["total"], 0)
        self.assertEqual((await self.command("queue.add", items=items[:50]))["total"], 50)


if __name__ == "__main__":
    unittest.main(verbosity=2)
