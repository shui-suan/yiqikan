"""Only refresh the two pinned programs in this portable copy, never a supplied path."""
import asyncio
import hashlib
import os
from pathlib import Path
import stat

from .common import BridgeError

DENO_SHA = "428008ea031e5de664a50d321e1f628bde45d6d40d333e861868b1af412340b2"


def verified(exe, expected, limit=64):
    """Recheck after installation, including ancestors and the opened file."""
    if not exe.is_absolute() or exe.drive.startswith("\\") or ".." in exe.parts or ";" in str(exe):
        return False
    try:
        for part in reversed(exe.parents):
            info = part.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return False
        info = exe.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit * 1024 * 1024
                or getattr(info, "st_file_attributes", 0) & 0x400):
            return False
        digest = hashlib.sha256()
        with exe.open("rb") as src:
            if not os.path.samestat(info, os.fstat(src.fileno())):
                return False
            for chunk in iter(lambda: src.read(256 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == expected
    except OSError:
        return False


def directory():
    app = Path(__file__).absolute().parents[4]
    if app.name.lower() != "app":
        raise BridgeError("COMPONENT_UNAVAILABLE", "请使用完整的便携版程序。")
    return app


async def refresh(bridge, component, startup=False):
    from .flat_series import _TOOL_SHA256
    if (bridge.engine != "mpv" or "yiqikan-desktop-" not in str(bridge.mpv.path)
            or not os.environ.get("YQK_DESKTOP_YTDLP") or component not in ("yt-dlp", "deno")):
        raise BridgeError("COMPONENT_UNAVAILABLE", "此播放器不支持在线组件。")
    exe = directory() / (component + ".exe")
    deno = component == "deno"
    if startup and not os.path.lexists(exe):
        return False
    valid = await asyncio.get_running_loop().run_in_executor(
        None, verified, exe, DENO_SHA if deno else _TOOL_SHA256, 128 if deno else 64)
    if not valid and not (deno and startup):
        raise BridgeError("COMPONENT_INTEGRITY", "组件校验失败，请在插件中心修复。")
    key = "ytdl-raw-options" if deno else "script-opts"
    options = await bridge.mpv.get(key)
    if not isinstance(options, dict):
        return False
    updated = dict(options)
    if deno:
        if valid:
            updated.pop("no-js-runtimes", None)
            updated["js-runtimes"] = "deno:" + exe.as_posix()
        else:
            # Don't let yt-dlp auto-discover a damaged local binary.
            updated.pop("js-runtimes", None)
            updated["no-js-runtimes"] = ""
    else:
        updated["ytdl_hook-ytdl_path"] = exe.as_posix()
    if not await bridge.mpv.set(key, updated):
        return False
    if not deno and not await bridge.mpv.set("ytdl", True):
        await bridge.mpv.set(key, options)
        return False
    if deno:
        bridge._managed_deno = valid
        bridge._deno_warned = False
    else:
        # The bridge is a separate process. Future opens and flat playlist
        # lookups in this same session must stop using its startup snapshot.
        os.environ["YQK_DESKTOP_YTDLP"] = "bundled"
    return valid
