# -*- coding: utf-8 -*-
"""Private player sessions. The bridge serializes commands.

VLC 3.x on Windows uses ReadConsoleInput for RC, so a subprocess pipe is
insufficient. Its Lua HTTP interface gets a fresh loopback port and password.
MPC-HC and MPC-BE use MpcApi.h's /slave protocol, with no network listener.
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
from urllib.parse import urlencode


def create_remote(kind, path):
    if kind == "vlc":
        return _Vlc(path)
    if kind in ("mpc-hc", "mpc-be"):
        return _Mpc(path, be=kind == "mpc-be")
    raise ValueError("不支持的播放器")


VIDEO_EXTENSIONS = frozenset("""
    .mp4 .mkv .webm .avi .mov .flv .ts .mts .m2ts .m4v .mpg .mpeg .wmv .asf .3gp
    .ogv .vob .rmvb .mxf
""".split())
_MEDIA = VIDEO_EXTENSIONS.union(".mp3 .flac .m4a .aac .wav .ogg .opus .wma .aiff .ac3".split())


def validate_media(uri):
    """Only absolute regular media files. Reject device paths, UNC, ADS,
    mapped network drives, reparse points, playlists, URLs and command text.
    """
    error = ValueError("此播放器仅支持本机音视频文件")
    # Windows permits CJK full-width spaces. Keep the filename unchanged,
    # and continue to reject controls, newlines and invisible format markers.
    if (not isinstance(uri, str) or not uri.replace("\u3000", " ").isprintable() or uri != uri.strip()
            or uri.startswith(("\\", "//")) or "|" in uri):
        raise error
    path = Path(uri)
    if (not path.is_absolute() or path.drive.startswith("\\") or ".." in path.parts
            or ":" in uri[len(path.drive):]
            or path.suffix.lower() not in _MEDIA):
        raise error
    if os.name == "nt":
        if (ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6)
                or any(s.endswith((" ", ".")) or re.fullmatch(
                    r"(?i)(?:CON|NUL|AUX|PRN|COM[0-9¹²³]|LPT[0-9¹²³])", s.split(".")[0].rstrip())
                    for s in path.parts[1:])):
            raise error
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x1440:
                raise error
    except OSError:
        raise error from None
    if not stat.S_ISREG(info.st_mode):
        raise error
    return str(path)


async def _worker(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(None, fn, *args)


def _number(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("无效的播放参数")
    return value


class _Child:
    def __init__(self, path):
        self.path = Path(path)
        self.process = None
        self.volume = 100
        self.muted = False

    def _launch(self, executable, *args):
        if self.process is not None:
            raise RuntimeError("播放器已启动")
        # Popen keeps a handle to this instance. No PID lookup or process-name
        # cleanup. Don't send media, credentials or child diagnostics to logs.
        try:
            self.process = subprocess.Popen(
                [str(executable), *args], cwd=str(executable.parent),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            raise ConnectionError("无法启动播放器") from None

    def _check(self):
        if self.process is None or self.process.poll() is not None:
            raise ConnectionError("播放器已关闭")

    async def close(self):
        process = self.process
        if process is not None:
            if process.poll() is None:
                try:
                    process.terminate()
                    await _worker(process.wait, 2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    await _worker(process.wait)
                except ProcessLookupError:
                    pass
            self.process = None

    # VLC's status doesn't expose mute. BE only supports relative volume.
    # Keep a separate target so dragging the slider while muted stays silent.
    async def set_volume(self, value):
        value = min(100, int(_number(value)))
        if not self.muted:
            await self._volume(value)
        self.volume = value

    async def set_muted(self, muted):
        await self._volume(0 if muted else self.volume)
        self.muted = bool(muted)

    def _changed(self):
        # Do not return any properties of an unrelated manually opened file.
        return dict(changed=True, loaded=False, paused=True, ended=False,
                    position=0., duration=0., rate=1., volume=self.volume, muted=self.muted)


# VLC 3's stock HTTP status exposes the subtitle delay but not the
# selected track. Use the bundled HTTP module with two fixed templates in
# this process's own web root. Only the subtitle query adds read-only
# spu-es values. No script, path or command is supplied by the web view.
_VLC_STATUS = """<?vlc
local h = require "httprequests"
local allowed = {in_play=true, pl_stop=true, pl_empty=true, pl_forcepause=true,
                 pl_forceresume=true, seek=true, volume=true, rate=true,
                 audiodelay=true, subdelay=true, subtitle_track=true}
if allowed[_GET["command"]] then h.processcommands() end
local s = h.getstatus(false)
if _GET["subs"] == "1" then
    local i = vlc.object.input()
    if i then
        s.spu_ids, s.spu_names = vlc.var.get_list(i, "spu-es")
        s.spu = vlc.var.get(i, "spu-es")
    end
end
h.printTableAsJson(s)
?>"""
_VLC_PLAYLIST = """<?vlc
local h = require "httprequests"
h.printTableAsJson(h.playlisttable())
?>"""

_LANGUAGES = {"english": "eng", "chinese": "zho", "japanese": "jpn", "korean": "kor",
              "german": "deu", "french": "fra", "spanish": "spa", "russian": "rus",
              "italian": "ita", "portuguese": "por", "cantonese": "yue", "mandarin": "cmn",
              "中文": "zho", "英语": "eng", "日语": "jpn", "韩语": "kor", "简体中文": "zho",
              "繁體中文": "zho", "日本語": "jpn", "英語": "eng"}


def _subtitle_row(i, label, selected):
    # Player labels may be arbitrary text, paths or URLs. Return only
    # known language codes, never the player's own title or a filename.
    lang = ""
    for tag in re.findall(r"[\[(]([^\[\]()]{1,24})[\])]", label):
        name = tag.lower()
        if name in _LANGUAGES.values() or name == "chi":
            lang = name
            break
        if name in _LANGUAGES:
            lang = _LANGUAGES[name]
    if not lang:
        lang = _LANGUAGES.get(re.split(r"[,\s]", label.lower(), maxsplit=1)[0], "")
    return dict(type="sub", id=i, lang=lang, selected=selected)


def _vlc_subtitles(data):
    ids, labels, current = data.get("spu_ids"), data.get("spu_names"), data.get("spu")
    if (type(ids) is not list or type(labels) is not list or len(ids) != len(labels)
            or len(ids) > 129 or type(current) is not int
            or any(type(i) is not int or not -1 <= i <= 0x7fffffff for i in ids)
            or any(type(s) is not str or len(s) > 2048 for s in labels)
            or len(set(ids)) != len(ids) or (current != -1 and current not in ids)):
        raise ConnectionError("VLC 未提供可确认的字幕列表")
    # IDs sent to the desktop are dense and one-based, like MPC.
    rows = {}
    for native, label in zip(ids, labels):
        if native != -1:
            rows[native] = _subtitle_row(len(rows) + 1, label, native == current)
    if len(rows) > 128:
        raise ConnectionError("VLC 字幕轨过多")
    return rows


class _Vlc(_Child):
    def __init__(self, path):
        super().__init__(path)
        self._playing = False
        self._target = self._item = None
        self._duration = 0.0
        self._seek_sample = self._precise_length = None
        self._auth = self._web = None

    async def start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self._port = sock.getsockname()[1]
        password = secrets.token_hex(24)
        self._auth = "Basic " + base64.b64encode((":" + password).encode()).decode()
        try:
            self._web = tempfile.TemporaryDirectory(prefix="yiqikan-vlc-")
            root = Path(self._web.name)
            requests = root / "requests"
            requests.mkdir()
            (requests / "status.json").write_text(_VLC_STATUS, encoding="ascii")
            (requests / "playlist.json").write_text(_VLC_PLAYLIST, encoding="ascii")
            self._launch(self.path, "--ignore-config", "--no-one-instance",
                         "--intf=dummy", "--extraintf=http", "--http-host=127.0.0.1",
                         "--http-port=%d" % self._port, "--http-password=" + password,
                         "--http-src=" + root.as_posix(),
                         "--no-media-library", "--no-volume-save", "--no-video-title-show", "--quiet")
            deadline = asyncio.get_running_loop().time() + 12
            while True:
                self._check()
                try:
                    await self._command()
                    return
                except ConnectionError:
                    if asyncio.get_running_loop().time() > deadline:
                        raise ConnectionError("无法连接 VLC 本机控制接口") from None
                    await asyncio.sleep(.1)
        except BaseException:
            await self.close()
            raise

    def _request(self, endpoint):
        # A single direct connection. Never use proxy settings, cookies or
        # redirects, and never put the Basic credential into a URL.
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=2)
        try:
            if os.name == "nt":
                # A process can claim the ephemeral port between bind() and
                # launching VLC. Verify ownership before sending credentials.
                if not self.process or not _owns_listener(self._port, self.process.pid):
                    raise ConnectionError
            conn.request("GET", "/requests/" + endpoint,
                         headers={"Authorization": self._auth})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError
            data = json.loads(raw)
            if not isinstance(data, dict) or ("state" not in data and endpoint != "playlist.json"):
                raise ValueError
            return data
        except (http.client.HTTPException, ValueError, OSError, RecursionError):
            raise ConnectionError("VLC 本机控制接口无响应") from None
        finally:
            conn.close()

    async def _command(self, command=None, **params):
        self._check()
        query = "?" + urlencode(dict(command=command, **params)) if command else ""
        return await _worker(self._request, "status.json" + query)

    async def load(self, uri):
        uri = validate_media(uri)
        await self.stop()
        target = Path(uri).as_uri()
        # VLC 3's Matroska demuxer can acknowledge a paused seek while
        # displaying the old frame indefinitely. Select its bundled FFmpeg
        # demuxer just for this container. No caller-supplied media options.
        options = {"option": ":demux=avformat"} if Path(uri).suffix.lower() in (".mkv", ".webm") else {}
        await self._command("in_play", input=target, **options)
        self._target = target

    async def _verify(self, item):
        # in_play can reply while the previous item is still being removed.
        # Verify the URI once before accepting the id for subsequent polls.
        if self._item is None:
            root = await _worker(self._request, "playlist.json")
            for group in root.get("children", []):
                for entry in group.get("children", []):
                    if entry.get("uri") == self._target:
                        self._item = str(entry.get("id"))
                        break
        return self._item is not None and self._item == str(item)

    async def status(self):
        data = await self._command()
        active = self._target is not None and data["state"] in ("playing", "paused")
        duration = max(0.0, float(data.get("length", 0)))
        position = max(0.0, float(data.get("time", 0)))
        # VLC 3 floors 'time' and 'length'. A paused, exact whole-second
        # seek gives us a fractional position at a known time. Only accept
        # lengths consistent with both fields and the player's current item.
        fraction = float(data.get("position", -1))
        loaded = active and (duration > 0 or position > 0 or fraction > 0)
        if loaded:
            if not await self._verify(data.get("currentplid")):
                return self._changed()
            if duration and 0 <= fraction <= 1:
                if (self._seek_sample and data["state"] == "paused"
                        and position == self._seek_sample and fraction > 0):
                    estimate = self._seek_sample / fraction
                    if duration <= estimate < duration + 1:
                        self._precise_length = estimate
                self._seek_sample = None
                if self._precise_length and duration <= self._precise_length < duration + 1:
                    duration = self._precise_length
                position = max(position, duration * fraction)
            self._playing = True
            self._duration = duration
        ended = self._playing and data["state"] == "stopped"
        if ended:
            position = duration = self._duration
        raw_volume = int(data.get("volume", -1))
        if raw_volume >= 0 and not self.muted:
            self.volume = round(raw_volume * 100 / 256)
        return dict(position=position, duration=duration, paused=data["state"] != "playing",
                    rate=float(data.get("rate", 1)), volume=self.volume, muted=self.muted,
                    ended=ended, loaded=loaded)

    async def set_paused(self, paused):
        self._seek_sample = None
        await self._command("pl_forcepause" if paused else "pl_forceresume")

    async def audio_delay(self, value=None):
        async def read():
            data = await self._command()
            if (not self._target or data.get("state") not in ("playing", "paused")
                    or not await self._verify(data.get("currentplid"))):
                raise ConnectionError("影片已切换")
            result = data.get("audiodelay")
            if type(result) not in (int, float) or not math.isfinite(result):
                raise ConnectionError("此版本 VLC 不提供声音延迟读数")
            return result

        current = await read()
        if value is None:
            return current
        if type(value) not in (int, float) or not -10 <= value <= 10:
            raise ValueError("无效的声音延迟")
        await self._command("audiodelay", val="%.3f" % value)
        actual = await read()
        if abs(actual - value) > .001:
            raise ConnectionError("播放器未确认延迟调整")
        return actual

    async def subtitle_tracks(self, target=None, delay=None):
        async def read():
            self._check()
            data = await _worker(self._request, "status.json?subs=1")
            if (not self._target or data.get("state") not in ("playing", "paused")
                    or not await self._verify(data.get("currentplid"))):
                raise ConnectionError("影片已切换")
            value = data.get("subtitledelay")
            if type(value) not in (int, float) or not -30 <= value <= 30:
                value = None
            return _vlc_subtitles(data), value

        rows, value = await read()
        if target is not None:
            if type(target) is not int or not 0 <= target <= len(rows) or delay is not None:
                raise ValueError("无效的字幕轨")
            native = list(rows)[target - 1] if target else -1
            await self._command("subtitle_track", val=native)
            confirmed, value = await read()
            if list(confirmed) != list(rows) or any(r["selected"] != (i == native) for i, r in confirmed.items()):
                raise ConnectionError("VLC 未确认切换字幕")
            rows = confirmed
        elif delay is not None:
            if type(delay) not in (float, int) or not -30 <= delay <= 30 or value is None:
                raise ValueError("无效的字幕延迟")
            if not any(r["selected"] for r in rows.values()):
                raise ConnectionError("请先选择字幕")
            await self._command("subdelay", val="%.3f" % delay)
            confirmed, value = await read()
            if rows != confirmed or value is None or abs(value - delay) > .0005:
                raise ConnectionError("VLC 未确认字幕延迟")
        return list(rows.values()), value

    async def seek(self, seconds):
        seconds = _number(seconds)
        self._seek_sample = None
        # Lua's parsetime("12.34") means 34s. Percentages accept decimals.
        if self._duration and not seconds.is_integer():
            value = "%.7f%%" % min(100, seconds * 100 / self._duration)
        else:
            value = str(round(seconds))
        await self._command("seek", val=value)
        if seconds.is_integer():
            self._seek_sample = seconds

    async def set_rate(self, rate):
        await self._command("rate", val=str(_number(rate)))

    async def _volume(self, value):
        await self._command("volume", val=round(value * 256 / 100))

    async def stop(self):
        self._playing = False
        self._target = self._item = None
        self._duration = 0.0
        self._seek_sample = self._precise_length = None
        await self._command("pl_stop")
        await self._command("pl_empty")

    async def close(self):
        try:
            await super().close()
        finally:
            self._auth = None
            if self._web:
                self._web.cleanup()
                self._web = None


def _portable_copy(exe, target):
    """Both MPC forks select portable mode by existence of <exe>.ini."""
    def plain(path, predicate=stat.S_ISREG):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        return (predicate(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x1440
                and (stat.S_ISDIR(info.st_mode) or info.st_nlink == 1))

    if not plain(exe):
        raise ConnectionError("MPC 程序不可用")
    dest = target / exe.name
    shutil.copyfile(exe, dest)
    # Copy only runtime dependencies. Users may keep unrelated files, saved
    # settings and playlists beside their executable.
    for name in ("D3DX9_43.dll", "d3dcompiler_47.dll", "MediaInfo.dll"):
        if plain(exe.parent / name):
            shutil.copyfile(exe.parent / name, target / name)
    lav = (r"LAV(Audio|Splitter|Video)\.ax|LAVFilters\.Dependencies\.manifest|"
           r"(avcodec|avdevice|avfilter|avformat|avutil|swresample|swscale)-lav-\d+\.dll|"
           r"(IntelQuickSyncDecoder|libbluray)\.dll")
    for name, allowed in (("LAVFilters", lav), ("LAVFilters64", lav),
                          ("MPCVR", r"MpcVideoRenderer(64)?\.ax"),
                          ("Lang", r"mpcresources\.[a-z_-]+\.dll")):
        folder = exe.parent / name
        if plain(folder, stat.S_ISDIR):
            (target / name).mkdir()
            for file in folder.iterdir():
                if re.fullmatch(allowed, file.name, re.I | re.ASCII) and plain(file):
                    shutil.copyfile(file, target / name / file.name)
    dest.with_suffix(".ini").write_text(
        "[Settings]\nKeepHistory=0\nUpdaterAutoCheck=0\nEnableWebServer=0\n"
        "VolumeStep=1\nUseSearchInFolder=0\nSearchInDirAfterPlayBack=0\n"
        "[WebServer]\nEnableWebServer=0\n", encoding="utf-8-sig")
    return dest


if os.name == "nt":
    from ctypes import wintypes as wt

    def _owns_listener(port, pid):
        # IP Helper, TCP_TABLE_OWNER_PID_LISTENER. Each IPv4 row is six
        # DWORDs: state, local addr/port, remote addr/port, owning PID.
        table = ctypes.windll.iphlpapi.GetExtendedTcpTable
        size = wt.DWORD()
        if table(None, ctypes.byref(size), False, socket.AF_INET, 3, 0) != 122:
            return False
        rows = (wt.DWORD * (size.value // 4))()
        if table(rows, ctypes.byref(size), False, socket.AF_INET, 3, 0):
            return False
        loopback = socket.htonl(0x7f000001)
        matches = [(rows[i+1], rows[i+5]) for i in range(1, 1 + 6 * rows[0], 6)
                   if (rows[i+2] & 0xffff) == socket.htons(port) and rows[i+1] in (0, loopback)]
        return matches == [(loopback, pid)]

    _user = ctypes.WinDLL("user32", use_last_error=True)
    _WNDPROC = ctypes.WINFUNCTYPE(wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    _COPYDATA = 0x004A

    class _Data(ctypes.Structure):
        _fields_ = [("command", wt.WPARAM), ("length", wt.DWORD), ("data", wt.LPVOID)]

    _user.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    _user.CreateWindowExW.restype = wt.HWND
    _set_proc = getattr(_user, "SetWindowLongPtrW", _user.SetWindowLongW)
    _set_proc.argtypes = [wt.HWND, ctypes.c_int, _WNDPROC]
    _set_proc.restype = wt.LPARAM
    _user.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _user.DefWindowProcW.restype = wt.LPARAM
    _user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _user.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    _user.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                                          wt.UINT, wt.UINT, ctypes.POINTER(wt.WPARAM)]
    _user.SendMessageTimeoutW.restype = wt.LPARAM

    def _pid(hwnd):
        pid = wt.DWORD()
        _user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    class _MpcWindow(threading.Thread):
        """Pump replies on a separate thread. MPC sends synchronous notifications
        while handling commands, including the reply to GETCURRENTPOSITION.
        """
        def __init__(self, callback):
            super().__init__(name="yiqikan-mpc", daemon=True)
            self.loop = asyncio.get_running_loop()
            self.ready = asyncio.Event()
            self.callback = callback
            self.hwnd = None

        def run(self):
            proc = _WNDPROC(self._receive)  # retain through the last message
            hwnd = _user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None)
            if hwnd and _set_proc(hwnd, -4, proc):  # HWND_MESSAGE, GWLP_WNDPROC
                self.hwnd = hwnd
            self.loop.call_soon_threadsafe(self.ready.set)
            if not self.hwnd:
                return
            message = wt.MSG()
            while _user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                _user.DispatchMessageW(ctypes.byref(message))

        def _receive(self, hwnd, message, sender, param):
            if message == _COPYDATA and sender and param:
                item = _Data.from_address(param)
                if item.data and 2 <= item.length <= 131072 and item.length % 2 == 0:
                    raw = ctypes.string_at(item.data, item.length)
                    if raw.endswith(b"\0\0"):
                        self.loop.call_soon_threadsafe(self.callback, sender, item.command,
                                                       raw[:-2].decode("utf-16-le", "replace"))
                        return 1
                return 0
            if message == 2:  # WM_DESTROY
                _user.PostQuitMessage(0)
            return _user.DefWindowProcW(hwnd, message, sender, param)

        def send(self, peer, pid, command, text):
            if not peer or _pid(peer) != pid:
                raise ConnectionError("MPC 窗口已关闭")
            buf = ctypes.create_unicode_buffer(text)
            data = _Data(command, ctypes.sizeof(buf), ctypes.addressof(buf))
            result = wt.WPARAM()
            if not _user.SendMessageTimeoutW(peer, _COPYDATA, self.hwnd, ctypes.addressof(data),
                                             0x22, 2000, ctypes.byref(result)):
                raise ConnectionError("MPC 控制接口无响应")

        async def close(self):
            await self.ready.wait()
            if self.hwnd and self.is_alive():
                _user.PostMessageW(self.hwnd, 0x10, 0, 0)  # WM_CLOSE
                await _worker(self.join, 2)


def _mpc_audio(value):
    # Never forward a stream title: filenames and arbitrary metadata are
    # common. Only recognize known short language codes, not free text.
    if value in ("-1", "-2"):
        return []
    parts = re.split(r"(?<!\\)\|", value)
    if not 2 <= len(parts) <= 129 or not re.fullmatch(r"[0-9]{1,3}", parts[-1]):
        return None
    current = int(parts.pop())
    if current >= len(parts):
        return None
    tracks = []
    for i, label in enumerate(parts):
        lang = re.search(r"[\[(](jpn|eng|zho|chi|cmn|yue|kor|deu|fra|spa|rus|ita|por)[\])]", label, re.I)
        tracks.append(dict(type="audio", id=i+1, selected=i == current,
                           lang=lang[1].lower() if lang else ""))
    return tracks


def _mpc_subtitles(value, be):
    if value in ("-1", "-2"):
        return []
    parts = re.split(r"(?<!\\)\|", value)
    if not 1 <= len(parts) <= 130 or any(not s or len(s) > 2048 for s in parts):
        return None
    # Disabled: HC appends -1; BE omits the selected-index field entirely.
    if re.fullmatch(r"-1|[0-9]{1,3}", parts[-1]):
        current = int(parts.pop())
        if not parts or current >= len(parts):
            return None
    elif be:
        current = -1
    else:
        return None
    # LAV adds a final synthetic off option on HC. Keep other indices intact.
    if not be and parts[-1] == "S: No subtitles":
        parts.pop()
    if len(parts) > 128:
        return None
    return [_subtitle_row(i + 1, label, i == current) for i, label in enumerate(parts)]


class _Mpc(_Child):
    def __init__(self, path, *, be=False):
        super().__init__(path)
        self._be = be
        self._folder = self._window = self._peer = None
        self._audio_api = False
        self._level = self.volume
        self._reset()

    def _reset(self):
        self.loaded = self.ended = False
        self.paused = True
        self.position = self.duration = 0.0
        self.rate = 1.0
        self._target = None
        self._verified = None
        self._audio = self._subs = None

    async def start(self):
        if os.name != "nt":
            raise OSError("MPC 播放器需要 Windows")
        self._folder = tempfile.TemporaryDirectory(prefix="yiqikan-mpc-")
        self._connected = asyncio.Event()
        try:
            copy = asyncio.create_task(_worker(_portable_copy, self.path, Path(self._folder.name)))
            try:
                exe = await asyncio.shield(copy)
            except asyncio.CancelledError:
                # Do not tear down the temporary directory under a copying thread.
                await asyncio.gather(copy, return_exceptions=True)
                raise
            self._window = _MpcWindow(self._notify)
            self._window.start()
            await self._window.ready.wait()
            if not self._window.hwnd:
                raise ConnectionError("无法建立 MPC 控制窗口")
            self._launch(exe, "/new", "/slave", str(ctypes.c_int(self._window.hwnd).value))
            deadline = asyncio.get_running_loop().time() + 12
            while not self._connected.is_set():
                self._check()
                if asyncio.get_running_loop().time() > deadline:
                    raise ConnectionError("无法连接 MPC 控制接口")
                await asyncio.sleep(.05)
            await self._send(0xA0003009)  # GETVOLUME (newer HC)
            await self._send(0xA000300A)  # GETMUTE
        except BaseException:
            await self.close()
            raise

    def _notify(self, sender, command, value):
        if not self.process or self.process.poll() is not None:
            return
        try:
            if command == 0x50000000:  # CONNECT
                if int(value) & 0xffffffff == sender and _pid(sender) == self.process.pid:
                    self._peer = sender
                    self._connected.set()
            elif self._peer == sender:
                self._update(command, value)
        except (ValueError, OverflowError):
            pass  # ignore malformed or partial notifications

    def _update(self, command, value):
        if command == 0x50000001:  # STATE
            self.loaded = value == "2"
            self._verified = None
        elif command == 0x50000002:  # PLAYMODE
            self.paused = value != "0"
            if not self.paused:
                self.ended = False
        elif command == 0x50000003:  # NOWPLAYING, metadata may contain escaped |
            self.duration = _number(value.rsplit("|", 1)[-1].replace(",", "."))
        elif command == 0x50000004:  # LISTSUBTITLETRACKS
            self._subs = _mpc_subtitles(value, self._be)
        elif command == 0x50000005:  # AUDIOTRACKS
            self._audio = _mpc_audio(value)
        elif command == 0x50000006:  # PLAYLIST: files | selected index
            parts = value.split("|")
            self._verified = (len(parts) >= 2 and parts[-1] == "0"
                              and os.path.normcase(parts[0]) == self._target)
        elif command in (0x50000007, 0x50000008):  # CURRENTPOSITION, NOTIFYSEEK
            self.position = _number(value.replace(",", "."))
        elif command == 0x50000009:  # NOTIFYENDOFSTREAM
            self.ended = True
        elif command == 0x5000000B:  # DISCONNECT
            self._peer = None
        elif command == 0x5000000E:  # CURRENTVOLUME
            self.volume = int(value)
            self._audio_api = True
        elif command == 0x5000000F:  # CURRENTMUTE
            self.muted = value == "1"

    async def _send(self, command, value=""):
        self._check()
        await _worker(self._window.send, self._peer, self.process.pid, command, value)

    async def load(self, uri):
        uri = validate_media(uri)
        self._reset()
        self._target = os.path.normcase(uri)
        await self._send(0xA0000000, uri)  # OPENFILE

    async def status(self):
        await self._send(0xA0003004)  # GETCURRENTPOSITION
        # BE can send a display label instead of a path in NOWPLAYING.
        # Ask for the actual path on every new load, including manual opens.
        if self.loaded and self._verified is None:
            await self._send(0xA0003003)  # GETPLAYLIST
        if self.loaded and self._verified and not self.duration:
            await self._send(0xA0003002)  # GETNOWPLAYING
        # STATE can arrive between the request and its playlist reply.
        # A missing reply is not a confirmed switch. Report no media until
        # verified and let the adapter's bounded load/stop timeout apply.
        if self.loaded and self._verified is not True:
            result = self._changed()
            result["changed"] = self._verified is False
            return result
        return dict(position=self.position, duration=self.duration, paused=self.paused,
                    rate=self.rate, volume=self.volume, muted=self.muted,
                    ended=self.ended, loaded=self.loaded)

    async def set_paused(self, paused):
        await self._send(0xA0000005 if paused else 0xA0000004)

    async def audio_tracks(self, target=None):
        async def read():
            self._audio = None
            await self._send(0xA0003001)  # GETAUDIOTRACKS
            if not self.loaded or not self._verified or self._audio is None:
                raise ConnectionError("播放器没有可确认的音轨列表")
            return self._audio

        tracks = await read()
        if target is not None:
            if type(target) is not int or not 1 <= target <= len(tracks):
                raise ValueError("无效的音轨编号")
            await self._send(0xA0002004, str(target - 1))  # SETAUDIOTRACK, zero-based
            tracks = await read()
            if target > len(tracks) or not tracks[target - 1]["selected"]:
                raise ConnectionError("播放器未确认切换音轨")
        return tracks

    async def subtitle_tracks(self, target=None, delay=None):
        async def read():
            self._subs = None
            await self._send(0xA0003000)  # GETSUBTITLETRACKS
            if not self.loaded or not self._verified or self._subs is None:
                raise ConnectionError("播放器没有可确认的字幕列表")
            return self._subs

        if delay is not None:
            raise ValueError("此播放器无法确认字幕延迟")
        tracks = await read()
        if target is not None:
            if type(target) is not int or not 0 <= target <= len(tracks):
                raise ValueError("无效的字幕轨")
            await self._send(0xA0002005, str(target - 1))  # SETSUBTITLETRACK, -1 disables
            confirmed = await read()
            if len(tracks) != len(confirmed) or any(t["selected"] != (t["id"] == target) for t in confirmed):
                raise ConnectionError("播放器未确认切换字幕")
            tracks = confirmed
        return tracks, None

    async def seek(self, seconds):
        target = _number(seconds)
        await self._send(0xA0002000, "%.3f" % target)
        # HC occasionally consumes a paused SETPOSITION just after a rate
        # change without sending NOTIFYSEEK or moving the playhead. Recheck
        # the actual graph before retrying. Never replay over a manual seek,
        # a new file, or a resume. An accepted seek needs no extra polling.
        if self.loaded and self._verified and self.paused and abs(self.position - target) > .15:
            previous = self.position
            for delay in (.04, .10):
                await asyncio.sleep(delay)
                if not (self.loaded and self._verified and self.paused):
                    break
                await self._send(0xA0003004)
                if (not self.loaded or not self._verified or not self.paused
                        or abs(self.position - previous) > .005):
                    break
                await self._send(0xA0002000, "%.3f" % target)
                if abs(self.position - target) <= .15:
                    break
        self.ended = False

    async def set_rate(self, rate):
        # Neither fork has GETSPEED. SETSPEED can start a paused graph.
        paused = self.paused
        rate = _number(rate)
        await self._send(0xA0004008, "%.6f" % rate)
        if paused:
            await self.set_paused(True)
        self.rate = rate

    async def _volume(self, value):
        # Older HC and BE provide only +/- commands. The private INI starts
        # at 100 with a one-percent step.
        while self._level != value:
            increase = self._level < value
            await self._send(0xA0004003 if increase else 0xA0004004)
            self._level += 1 if increase else -1

    async def set_volume(self, value):
        if self._audio_api:
            await self._send(0xA0003010, str(min(100, int(_number(value)))))
        else:
            await super().set_volume(value)

    async def set_muted(self, muted):
        if self._audio_api:
            await self._send(0xA0003011, "1" if muted else "0")
        else:
            await super().set_muted(muted)

    async def stop(self):
        await self._send(0xA0000002)  # CLOSEFILE
        await self._send(0xA0001001)  # CLEARPLAYLIST
        self._reset()

    async def close(self):
        try:
            if self.process and self.process.poll() is None and self._peer:
                try:
                    await self._send(0xA0004006)  # CLOSEAPP
                    await _worker(self.process.wait, 2)
                except (ConnectionError, subprocess.TimeoutExpired):
                    pass
        finally:
            await super().close()
            if self._window:
                await self._window.close()
                self._window = self._peer = None
            if self._folder:
                await _worker(self._folder.cleanup)
                self._folder = None
