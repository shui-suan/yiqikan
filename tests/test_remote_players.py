# -*- coding: utf-8 -*-
"""Local protocol tests. Optional native smoke tests use YQK_TEST_VLC,
YQK_TEST_MPC_HC and YQK_TEST_MPC_BE (absolute executable paths).
"""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import remote_players as players  # noqa: E402


class Files(unittest.TestCase):
    def test_local_only(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root).resolve()
            media = folder / "一 部+%#影片　猫と私.MkV"
            media.touch()
            self.assertEqual(players.validate_media(str(media)), str(media))
            playlist = folder / "x.m3u8"
            playlist.touch()
            fake = folder / "directory.mp4"
            fake.mkdir()
            for uri in (None, "", "--no-video", "-foo.mp4", "video.mp4", "dvd://",
                        r"\\server\share\file.mp4", r"\\.\pipe\file.mp4",
                        "https://cdn.invalid/x.mp4?secret", "file:///x.mp4", media.as_uri(),
                        str(playlist), str(fake), str(folder / "missing.mp4"), str(media) + ":data.mp4",
                        str(folder / "a\r\nb.mp4"), str(folder / ".." / folder.name / media.name)):
                with self.assertRaises(ValueError) as error:
                    players.validate_media(uri)
                self.assertNotIn("secret", str(error.exception))
                self.assertNotIn(str(root), str(error.exception))
            link = folder / "link.mp4"
            try:
                link.symlink_to(media)
            except OSError:
                return
            with self.assertRaises(ValueError):
                players.validate_media(str(link))

    def test_mpc_copy_is_private(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            exe = Path(source) / "mpc-be64.exe"
            exe.write_bytes(b"fixture")
            old = exe.with_suffix(".ini")
            old.write_text("EnableWebServer=1")
            libs = exe.parent / "LAVFilters64"
            libs.mkdir()
            (libs / "LAVVideo.ax").touch()
            (libs / "unrelated.dll").touch()
            (libs / "history.ini").touch()
            dest = players._portable_copy(exe, Path(target))
            self.assertEqual(old.read_text(), "EnableWebServer=1")
            self.assertIn("EnableWebServer=0", dest.with_suffix(".ini").read_text(encoding="utf-8-sig"))
            self.assertTrue((dest.parent / libs.name / "LAVVideo.ax").is_file())
            self.assertFalse((dest.parent / libs.name / "unrelated.dll").exists())
            self.assertFalse((dest.parent / libs.name / "history.ini").exists())


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_vlc_start_failure_drops_private_web_root(self):
        player = players.create_remote("vlc", "vlc.exe")
        roots = []

        def fail(_exe, *args):
            roots.append(Path(next(v.split("=", 1)[1] for v in args if v.startswith("--http-src="))))
            self.assertTrue((roots[0] / "requests/status.json").is_file())
            raise ConnectionError("startup failed")

        player._launch = fail
        with self.assertRaises(ConnectionError):
            await player.start()
        self.assertFalse(roots[0].exists())
        self.assertIsNone(player._web)
        self.assertIsNone(player._auth)
        await player.close()

    async def test_vlc_http(self):
        calls = []
        data = {"state": "stopped", "volume": 128}
        redirect = False

        async def respond(reader, writer):
            request = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            url = urlsplit(request[0].split()[1])
            calls.append((request, url.path, parse_qs(url.query)))
            if url.path.endswith("playlist.json"):
                listing = [{"children": [{"uri": media.as_uri(), "id": "2"}]}]
                body = json.dumps({"children": listing}).encode()
            else:
                body = json.dumps(data).encode()
            status = "302 Found\r\nLocation: /must-not-follow" if redirect else "200 OK"
            writer.write(("HTTP/1.1 %s\r\nContent-Length: %d\r\n\r\n" %
                          (status, len(body))).encode() + body)
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(respond, "127.0.0.1", 0)
        player = players.create_remote("vlc", "vlc.exe")
        proc = Mock(pid=os.getpid())
        proc.poll.return_value = None
        launch_args = []

        def launch(exe, *args):
            launch_args.extend(args)
            player._port = server.sockets[0].getsockname()[1]
            player.process = proc

        async with server:
            try:
                with patch.object(player, "_launch", launch), patch.dict(
                        os.environ, HTTP_PROXY="http://127.0.0.1:1", NO_PROXY=""):
                    await player.start()
                web = Path(next(s.split("=", 1)[1] for s in launch_args if s.startswith("--http-src=")))
                password = next(s.split("=", 1)[1] for s in launch_args if s.startswith("--http-password="))
                auth = base64.b64encode((":" + password).encode()).decode()
                self.assertEqual({p.name for p in (web / "requests").iterdir()}, {"playlist.json", "status.json"})
                for endpoint in (web / "requests").iterdir():
                    template = endpoint.read_text(encoding="ascii")
                    self.assertNotIn(str(web), template)
                    self.assertNotIn("_GET[\"input\"]", template)
                    self.assertNotIn(auth, template)
                    self.assertNotIn(password, template)
                for option in ("--ignore-config", "--no-one-instance", "--no-media-library",
                               "--no-volume-save", "--http-host=127.0.0.1"):
                    self.assertIn(option, launch_args)
                self.assertGreaterEqual(len(password), 32)
                self.assertIn("Authorization: Basic " + auth, calls[-1][0])
                self.assertNotIn(password, calls[-1][0][0])
                if os.name == "nt":
                    proc.pid = 0
                    with self.assertRaises(ConnectionError):
                        await player.status()
                    proc.pid = os.getpid()
                with self.assertRaises(ValueError):
                    await player.load("http://invalid/secret.mp4")
                self.assertEqual(len(calls), 1)
                with tempfile.TemporaryDirectory() as root:
                    media = Path(root).resolve() / "一 部+%#影片.mkv"
                    media.touch()
                    await player.load(str(media))
                self.assertEqual(calls[-1][1], "/requests/status.json")
                self.assertEqual(calls[-1][2], {"command": ["in_play"], "input": [media.as_uri()],
                                                "option": [":demux=avformat"]})
                data.update(state="playing", length=60, position=.125, time=7, rate=1.25, currentplid=2)
                self.assertEqual(await player.status(), dict(loaded=True, position=7.5, duration=60,
                                 rate=1.25, volume=50, muted=False, ended=False, paused=False))
                for paused, command in ((True, "pl_forcepause"), (False, "pl_forceresume")):
                    await player.set_paused(paused)
                    self.assertEqual(calls[-1][2]["command"], [command])
                await player.seek(1.5)
                self.assertEqual(calls[-1][2]["val"], ["2.5000000%"])
                await player.seek(8.)
                self.assertEqual(calls[-1][2]["val"], ["8"])
                await player.set_rate(1.5)
                self.assertEqual(calls[-1][2]["val"], ["1.5"])
                await player.set_muted(True)
                await player.set_volume(25)
                self.assertEqual(calls[-1][2]["val"], ["0"])
                await player.set_muted(False)
                self.assertEqual(calls[-1][2]["val"], ["64"])
                data.update(currentplid=5)
                self.assertTrue((await player.status())["changed"])
                data.update(state="stopped", length=0, time=0)
                self.assertTrue((await player.status())["ended"])
                await player.stop()
                self.assertFalse((await player.status())["ended"])
                redirect = True
                first = len(calls)
                with self.assertRaises(ConnectionError) as error:
                    await player.status()
                self.assertEqual(len(calls), first + 1)
                self.assertNotIn(password, str(error.exception))
                self.assertNotIn(auth, str(error.exception))
            finally:
                await player.close()
                await player.close()
        proc.terminate.assert_called_once()
        self.assertFalse(web.exists())

    async def test_vlc_subtitles_only_verified_ids_and_readback(self):
        player = players.create_remote("vlc", "vlc.exe")
        player._item, player._target = "1", "file:///test.mkv"
        proc = player.process = Mock()
        proc.poll.return_value = None
        data = dict(state="paused", currentplid=1, spu_ids=[-1, 0, 17], spu=-1,
                    spu_names=["Disable", r"C:\private\captions.srt [Chinese]", "Track 2 [English]"],
                    subtitledelay=-.05)
        writes = []
        change = True

        def request(path):
            self.assertEqual(path, "status.json?subs=1")
            return data

        async def command(cmd, **params):
            writes.append((cmd, params))
            if change:
                if cmd == "subtitle_track":
                    data["spu"] = params["val"]
                else:
                    data["subtitledelay"] = float(params["val"])

        player._request, player._command = request, command
        rows, delay = await player.subtitle_tracks()
        self.assertEqual(delay, -.05)
        self.assertEqual([(t["id"], t["lang"], t["selected"]) for t in rows],
                         [(1, "zho", False), (2, "eng", False)])
        self.assertNotIn("private", str(rows))
        for target in (-1, 3, "1", False, 17):
            with self.assertRaises(ValueError):
                await player.subtitle_tracks(target)
        for delay in (True, 31, -31, float("nan"), ".25"):
            with self.assertRaises(ValueError):
                await player.subtitle_tracks(delay=delay)
        with self.assertRaises(ConnectionError):
            await player.subtitle_tracks(delay=.05)
        self.assertFalse(writes)
        self.assertTrue((await player.subtitle_tracks(2))[0][1]["selected"])
        self.assertEqual(writes[-1], ("subtitle_track", dict(val=17)))
        self.assertEqual((await player.subtitle_tracks(delay=.25))[1], .25)
        self.assertEqual(writes[-1], ("subdelay", dict(val="0.250")))
        change = False
        with self.assertRaises(ConnectionError):
            await player.subtitle_tracks(1)
        with self.assertRaises(ConnectionError):
            await player.subtitle_tracks(delay=-.25)
        change = True
        self.assertFalse(any(r["selected"] for r in (await player.subtitle_tracks(0))[0]))
        self.assertEqual(writes[-1], ("subtitle_track", dict(val=-1)))
        writes.clear()
        with self.assertRaises(ConnectionError):
            players._vlc_subtitles(dict(state="paused", currentplid=1, subtitledelay=0))
        for bad in (dict(spu_ids=None), dict(spu_ids=[-1, 2, 2]), dict(spu=8),
                    dict(spu_ids=[-1, 0, True]), dict(spu_names=["x"]), dict(spu_names=None)):
            with self.assertRaises(ConnectionError):
                players._vlc_subtitles(dict(data, **bad))
        data["currentplid"] = 2
        with self.assertRaises(ConnectionError):
            await player.subtitle_tracks(1)
        self.assertFalse(writes)

    async def test_mpc_subtitles_handles_hc_and_be_disabled_states(self):
        for kind in ("mpc-hc", "mpc-be"):
            hc = kind == "mpc-hc"
            player = players.create_remote(kind, "player.exe")
            player.loaded = player._verified = True
            selected = 0
            change = True
            writes = []

            async def send(cmd, arg=""):
                nonlocal selected
                if cmd == 0xA0003000:
                    names = (r"S: private\|name [eng] (ass)|S: 日本語 [jpn] (ass)|S: No subtitles"
                             if hc else r"English [Default]|Japanese (jpn), C:\private")
                    suffix = "" if not hc and selected == -1 else "|" + str(selected)
                    player._update(0x50000004, names + suffix)
                else:
                    writes.append((cmd, arg))
                    if change:
                        selected = int(arg)

            player._send = send
            rows, delay = await player.subtitle_tracks()
            self.assertEqual([t["lang"] for t in rows], ["eng", "jpn"])
            self.assertNotIn("private", str(rows))
            self.assertIsNone(delay)
            for target in (False, -1, "1", 3):
                with self.assertRaises(ValueError):
                    await player.subtitle_tracks(target)
            with self.assertRaises(ValueError):
                await player.subtitle_tracks(delay=.1)
            self.assertFalse(writes)
            self.assertTrue((await player.subtitle_tracks(2))[0][1]["selected"])
            self.assertFalse(any(r["selected"] for r in (await player.subtitle_tracks(0))[0]))
            self.assertEqual(writes, [(0xA0002005, "1"), (0xA0002005, "-1")])
            change = False
            with self.assertRaises(ConnectionError):
                await player.subtitle_tracks(1)
            player._verified = False
            with self.assertRaises(ConnectionError):
                await player.subtitle_tracks(1)
            self.assertEqual(len(writes), 3)
            self.assertEqual(players._mpc_subtitles("-1", not hc), [])
            for malformed in ("", "A|2", "a||b|0", "x|" * 129 + "0"):
                self.assertIsNone(players._mpc_subtitles(malformed, not hc))

    async def test_vlc_delay_requires_matching_item_and_readback(self):
        player = players.create_remote("vlc", "vlc.exe")
        player._item = "1"
        player._target = "file:///test.mkv"
        data = dict(state="paused", currentplid=1, audiodelay=.05)
        calls = []

        async def command(cmd=None, **kwargs):
            if cmd:
                calls.append((cmd, kwargs))
            return data

        player._command = command
        self.assertEqual(await player.audio_delay(), .05)
        for value in (float("nan"), True, 11, "-1", -11):
            with self.assertRaises(ValueError):
                await player.audio_delay(value)
        self.assertFalse(calls)
        with self.assertRaises(ConnectionError):
            await player.audio_delay(-.05)
        self.assertEqual(calls, [("audiodelay", {"val": "-0.050"})])
        data["currentplid"] = 2
        with self.assertRaises(ConnectionError):
            await player.audio_delay(.05)
        self.assertEqual(len(calls), 1)

    async def test_vlc_fractional_length_needs_a_consistent_paused_anchor(self):
        player = players.create_remote("vlc", "vlc.exe")
        player._item, player._target = "1", "file:///test.mkv"
        data = dict(state="paused", currentplid=1, time=16, length=42, position=16 / 42.534)
        calls = []

        async def command(cmd=None, **kwargs):
            if cmd:
                calls.append(kwargs)
            return data

        player._command = command
        await player.seek(16)
        self.assertAlmostEqual((await player.status())["duration"], 42.534)
        await player.seek(31.75)
        self.assertAlmostEqual(float(calls[-1]["val"].rstrip("%")), 31.75 * 100 / 42.534)
        await player.stop()
        self.assertIsNone(player._precise_length)
        player._item, player._target = "1", "file:///other.mkv"
        data["state"] = "playing"
        await player.seek(16)
        self.assertEqual((await player.status())["duration"], 42)

    async def test_mpc_audio_ignores_titles_and_confirms_switch(self):
        player = players.create_remote("mpc-be", "mpc-be64.exe")
        player.loaded = player._verified = True
        current = 0
        calls = []

        async def send(cmd, arg=""):
            if cmd == 0xA0003001:
                player._update(0x50000005, r"private\|track [jpn]|C:\private\xx (zho)|" + str(current))
            else:
                calls.append((cmd, arg))

        player._send = send
        tracks = await player.audio_tracks()
        self.assertEqual([t["lang"] for t in tracks], ["jpn", "zho"])
        self.assertNotIn("private", str(tracks))
        for value in (True, 0, 3, "1"):
            with self.assertRaises(ValueError):
                await player.audio_tracks(value)
        self.assertFalse(calls)
        with self.assertRaises(ConnectionError):
            await player.audio_tracks(2)
        self.assertEqual(calls, [(0xA0002004, "1")])
        current = 1
        self.assertTrue((await player.audio_tracks(2))[1]["selected"])
        player._verified = None
        with self.assertRaises(ConnectionError):
            await player.audio_tracks(2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(players._mpc_audio("-2"), [])
        for malformed in ("", "x|1", "x|-1", "x|" * 129 + "0", "x|not-a-number"):
            self.assertIsNone(players._mpc_audio(malformed))

    async def test_mpc_paused_seek_rechecks_dropped_command_without_overwriting_manual_changes(self):
        player = players.create_remote("mpc-hc", "mpc-hc64.exe")
        for case in ("normal", "lost", "manual", "new-item", "resume", "never-confirmed"):
            player.paused = player.loaded = player._verified = True
            player.position = 5.35
            seek_count = 0

            async def send(cmd, arg=""):
                nonlocal seek_count
                if cmd == 0xA0002000:
                    seek_count += 1
                    if case == "normal" or (case == "lost" and seek_count == 2):
                        player._update(0x50000008, arg)
                elif cmd == 0xA0003004:
                    if case == "manual":
                        player._update(0x50000007, "8.5")
                    elif case == "new-item":
                        player._update(0x50000001, "1")
                    elif case == "resume":
                        player._update(0x50000002, "0")

            player._send = send
            await player.seek(11)
            self.assertEqual(seek_count, {"lost": 2, "never-confirmed": 3}.get(case, 1), case)
            if case in ("normal", "lost"):
                self.assertEqual(player.position, 11)
            if case == "manual":
                self.assertEqual(player.position, 8.5)

    async def test_mpc_messages(self):
        player = players.create_remote("mpc-be", "mpc-be64.exe")
        sent = []

        async def send(cmd, arg=""):
            sent.append((cmd, arg))
            if cmd == 0xA0003004:
                player._update(0x50000007, "2,125")
            elif cmd == 0xA0003003:
                player._update(0x50000006, "a.mkv|0")

        player._send = send
        player._target = "a.mkv"
        player._update(0x50000001, "2")
        player._update(0x50000002, "0")
        player._update(0x50000003, r"title\|abc|||a.mkv|12.75")
        self.assertEqual(await player.status(), dict(loaded=True, position=2.125, duration=12.75,
                         rate=1, volume=100, muted=False, ended=False, paused=False))
        await player.seek(7.125)
        await player.set_paused(True)
        player._update(0x50000002, "1")
        await player.set_rate(1.25)
        self.assertEqual(sent[-4:], [(0xA0002000, "7.125"), (0xA0000005, ""),
                                     (0xA0004008, "1.250000"), (0xA0000005, "")])
        player._update(0x50000009, "")
        self.assertTrue((await player.status())["ended"])
        await player.set_volume(98)
        self.assertEqual(sent[-2:], [(0xA0004004, "")] * 2)
        player._update(0x5000000E, "98")
        await player.set_volume(52)
        await player.set_muted(True)
        self.assertEqual(sent[-2:], [(0xA0003010, "52"), (0xA0003011, "1")])
        player._update(0x50000006, "other.mkv|0")
        self.assertTrue((await player.status())["changed"])
        await player.stop()
        self.assertFalse((await player.status())["loaded"])

    @unittest.skipUnless(os.name == "nt", "Win32")
    async def test_copydata_windows(self):
        received = asyncio.Queue()
        a = players._MpcWindow(lambda *args: received.put_nowait(args))
        b = players._MpcWindow(lambda *args: received.put_nowait(args))
        a.start()
        b.start()
        try:
            await asyncio.gather(a.ready.wait(), b.ready.wait())
            with self.assertRaises(ConnectionError):
                a.send(b.hwnd, 0, 0xA0000000, "reject")
            await players._worker(a.send, b.hwnd, os.getpid(), 0xA0000000, "视频🎥.mp4")
            self.assertEqual(await asyncio.wait_for(received.get(), 1),
                             (a.hwnd, 0xA0000000, "视频🎥.mp4"))
        finally:
            await asyncio.gather(a.close(), b.close())
        self.assertFalse(a.is_alive() or b.is_alive())


class Native(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, kind):
        path = os.environ.get("YQK_TEST_" + kind.upper().replace("-", "_"))
        if not path:
            self.skipTest("Optional native executable not configured")
        with tempfile.TemporaryDirectory() as root:
            media = Path(root).resolve() / "中文　猫と私 +%#.wav"
            with wave.open(str(media), "wb") as stream:
                stream.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                stream.writeframes(bytes(44100 * 4 * 12))
            player = players.create_remote(kind, path)

            async def wait(predicate):
                for _ in range(60):
                    state = await player.status()
                    if predicate(state):
                        return state
                    await asyncio.sleep(.05)
                self.fail("Timed out waiting for player state %r" % state)

            try:
                await player.start()
                proc = player.process
                portable = player._folder.name if kind != "vlc" else player._web.name
                if kind == "vlc":
                    # Even the read-only query must be private to the adapter.
                    import http.client
                    conn = http.client.HTTPConnection("127.0.0.1", player._port, timeout=2)
                    try:
                        conn.request("GET", "/requests/status.json?subs=1")
                        self.assertEqual(conn.getresponse().status, 401)
                    finally:
                        conn.close()
                await player.load(str(media))
                await wait(lambda s: s["loaded"] and s["position"] > 0 and s["duration"] == 12)
                await player.set_paused(True)
                await wait(lambda s: s["paused"])
                self.assertEqual((await player.subtitle_tracks())[0], [])
                await player.seek(5.35)
                await wait(lambda s: abs(s["position"] - 5.35) < .2)
                await player.set_rate(1.25)
                await wait(lambda s: s["paused"] and abs(s["rate"] - 1.25) < .01)
                await player.set_volume(37)
                await wait(lambda s: s["volume"] == 37)
                await player.set_muted(True)
                await wait(lambda s: s["muted"])
                await player.set_muted(False)
                await player.seek(11)
                await player.set_paused(False)
                await wait(lambda s: s["ended"])
                await player.stop()
                await wait(lambda s: not s["loaded"] and not s["ended"])
            finally:
                await player.close()
            self.assertIsNotNone(proc.poll())
            self.assertFalse(Path(portable).exists())

    async def test_vlc(self):
        await self.exercise("vlc")

    async def test_hc(self):
        await self.exercise("mpc-hc")

    async def test_be(self):
        await self.exercise("mpc-be")


if __name__ == "__main__":
    unittest.main()
