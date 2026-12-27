"""Read a public YouTube playlist using only the shipped flat metadata tool."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from .common import BridgeError, as_pos
from .media import EXTRACTOR_HINT
from .public_list import MAX_ITEMS, safe_title

# This is the same reviewed binary as the online installer. Never look up a
# command in the user's working directory, a URL, a preference or PATH.
_TOOL_SHA256 = "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555"
_LIST = re.compile(r"PL[-_a-zA-Z0-9]{16,32}")
_ID = re.compile(r"[-_a-zA-Z0-9]{11}")
MAX_BYTES = 2 * 1024 * 1024


def source(parts, query):
    lists = query.get("list", [])
    if (parts.path not in ("/playlist", "/watch") or len(lists) != 1
            or not _LIST.fullmatch(lists[0])):
        raise BridgeError("SERIES_URL", "请选择公开的 YouTube 播放列表")
    return "youtube", lists[0]


def _tool():
    if os.environ.get("YQK_DESKTOP_YTDLP") == "adjacent":
        player = Path(os.environ.get("YQK_DESKTOP_MPV", ""))
        if (player.is_absolute() and not player.drive.startswith("\\") and ".." not in player.parts
                and player.name.lower() == "mpv.exe" and ";" not in str(player)):
            return player.with_name("yt-dlp.exe")
        raise BridgeError("SERIES_TOOL", EXTRACTOR_HINT)
    return Path(__file__).resolve().parents[4] / "yt-dlp.exe"


def _checked_tool():
    if os.environ.get("YQK_DESKTOP_YTDLP") == "missing":
        raise BridgeError("SERIES_TOOL", EXTRACTOR_HINT)
    try:
        exe = _tool()
        if os.environ.get("YQK_DESKTOP_YTDLP") == "adjacent":
            for folder in reversed(exe.parents):
                attrs = folder.lstat()
                if not stat.S_ISDIR(attrs.st_mode) or getattr(attrs, "st_file_attributes", 0) & 0x400:
                    raise BridgeError("SERIES_TOOL", EXTRACTOR_HINT)
        info = exe.lstat()
        if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size < 64 * 1024 * 1024
                and not getattr(info, "st_file_attributes", 0) & 0x400):
            digest = hashlib.sha256()
            with exe.open("rb") as f:
                for chunk in iter(lambda: f.read(128 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() == _TOOL_SHA256:
                return exe
    except OSError:
        pass
    raise BridgeError("SERIES_TOOL", EXTRACTOR_HINT)


def _options(key):
    if not _LIST.fullmatch(key):
        raise BridgeError("SERIES_URL", "播放列表编号无效")
    return ["--ignore-config", "--no-plugin-dirs", "--no-remote-components", "--no-js-runtimes",
            "--no-cache-dir", "--simulate", "--flat-playlist", "--abort-on-error", "--encoding", "utf-8",
            "--socket-timeout", "4", "--retries", "0", "--extractor-retries", "0", "--proxy", "",
            "--playlist-end", str(MAX_ITEMS + 1), "--ies", "youtube:tab,youtube:playlist",
            "--print", "%(.{id,title,duration,availability,playlist_count})j",
            "--", "https://www.youtube.com/playlist?list=" + key]


async def _collect(process):
    rows, total = [], 0
    while True:
        line = await process.stdout.readline()
        if not line:
            break
        total += len(line)
        entry = json.loads(line)
        count = entry.get("playlist_count")
        if (total > MAX_BYTES or len(rows) >= MAX_ITEMS or
                (type(count) is int and count > MAX_ITEMS)):
            raise BridgeError("SERIES_LIMIT", "播放列表超过 200 条或元数据过大")
        vid = entry.get("id")
        if not isinstance(vid, str) or not _ID.fullmatch(vid) or entry.get("availability") not in (None, "public"):
            raise BridgeError("SERIES_UNAVAILABLE", "播放列表中含不可用或非公开的视频")
        rows.append(dict(url="https://www.youtube.com/watch?v=" + vid,
                         title=safe_title(entry.get("title"), "YouTube 视频"),
                         duration=as_pos(entry.get("duration")) or None))
    if await process.wait() or not rows:
        raise BridgeError("SERIES_UNAVAILABLE", "请确认播放列表可公开访问，稍后重试")
    return rows


async def lookup(key):
    exe = await asyncio.get_running_loop().run_in_executor(None, _checked_tool)
    env = {k: v for k, v in os.environ.items()
           if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE")}
    try:
        proc = await asyncio.create_subprocess_exec(
            str(exe), *_options(key), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd=exe.parent, env=env, limit=65536,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            return await _collect(proc)
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(proc.communicate(), 2)
    except BridgeError:
        raise
    except Exception:
        # Do not expose the command, stderr, machine paths or upstream text.
        raise BridgeError("SERIES_UNAVAILABLE", "读取公开播放列表失败") from None
