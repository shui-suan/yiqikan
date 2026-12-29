"""一起看离线体检、票夹剧照清理与插件降级助手。默认只读，报告不含本机路径和插件内容。"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).absolute().parents[1]
# Never import from --root, --data-dir, the manifest or the user's player.
PACKAGED = (ROOT / "app").is_dir() or (ROOT / "desktop.json").is_file()
SCRIPTS = ROOT / ("app/portable_config/scripts/yiqikan" if PACKAGED else "scripts/yiqikan")
sys.path.insert(0, str(SCRIPTS))
try:
    from yqk import components, mpvipc, profile_backup as backup
    from yqk.market import schema, state
except Exception:
    if __name__ != "__main__":
        raise
    print('{"ok":false,"error":"DOCTOR_COMPONENTS_MISSING"}')
    sys.exit(1)

# Pinned independently of the inspected installation and its checksum manifest.
MPV = "96339a3869bdbaeb4dde87bd38bada73dfdd7ac36a9b8b3139a27d947e5dc1f0"
YTDLP = "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555"
DENO_VERSION = "2.9.10"
HOST = "com.yiqikan.bridge"
ORIGIN = "chrome-extension://pjmkapoakjbehbmjiaifijhhhklkblna/"
# Match BrowserLink.cs exactly. Never interpret an installed batch script.
LAUNCHER = (b'@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
            b'set "YQK_RUNTIME_DIR=%~dp0..\\..\\data"\r\nset "YQK_BROWSER_PORTABLE=1"\r\n'
            b'"%~dp0..\\python\\python.exe" -I -B -u -X utf8 '
            b'"%~dp0..\\portable_config\\scripts\\yiqikan\\native_host.py"\r\n')
BRIDGE_FILES = ("app/python/python.exe", "app/portable_config/scripts/yiqikan/native_host.py",
                "tools/extension/manifest.json")
ENGINES = {"mpv.exe": "mpv", "vlc.exe": "vlc", "mpc-hc.exe": "mpc-hc", "mpc-hc64.exe": "mpc-hc",
           "mpc-be.exe": "mpc-be", "mpc-be64.exe": "mpc-be"}
ROOT_FILES = {"Yiqikan.exe", "desktop.json", "Microsoft.Web.WebView2.Core.dll",
              "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll"}
REQUIRED = ROOT_FILES | {"app/mpv.exe", "app/yt-dlp.exe", "app/python/python.exe",
                         "interface/index.html", "tools/doctor.py", "tools/backup_profile.py"}
OPTIONAL = {"LICENSE", "选择播放器.cmd", "先读我.txt", "Setup.cmd", "setup_media.py",
            "安利票根工坊.html", "像素工坊.html"}
MARKET = "market/installed.json"
PRESETS = {"video": "画面", "audio": "音效", "subtitle": "字幕"}
TARGETS = (5, 6, 7, 8)
LABELS = {"player": "播放器与 IPC", "yt_dlp": "yt-dlp", "deno": "Deno", "browser": "浏览器本机桥",
          "webview2": "WebView2",
          "managed": "受管文件", "plugins": "插件存档", "library_sites": "WebDAV 常用站点",
          "playback": "本机播放偏好", "bookmarks": "本机书签与片段",
          "diary": "本地观影票夹"}


def result(status, message, **fields):
    return dict(status=status, message=message, **fields)


def _data_dir(root, explicit):
    if explicit is not None:
        return backup._path(explicit)
    try:
        raw = backup._read(root / "desktop.json", 65536)
        # Don't follow a directory supplied by a configuration file, or
        # silently edit a stale default profile in a customised installation.
        if raw is None or backup._object(raw, 65536).get("data") == "data":
            return root / "data"
    except (OSError, backup.ProfileError):
        pass
    return None


def _regular(path):
    if not backup._regular(path):
        return False
    if os.name == "nt":
        for part in (*path.parents, path):
            if part.lstat().st_file_attributes & (stat.FILE_ATTRIBUTE_DEVICE | stat.FILE_ATTRIBUTE_OFFLINE):
                raise ValueError()
    return True


def _digest(path, copy=None):
    if not _regular(path):
        return None
    with path.open("rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size > 128 * backup.MIB:
            raise ValueError()
        digest = hashlib.sha256()
        count = 0
        while block := f.read(256 * 1024):
            count += len(block)
            if count > size:
                raise ValueError()
            digest.update(block)
            if copy is not None:
                copy.write(block)
        if count != size:
            raise ValueError()
    return digest.hexdigest()


def _manifest(root):
    raw = backup._read(root / "tools/managed.json", 256 * 1024)
    if not raw:
        raise ValueError()
    doc = backup._object(raw, 256 * 1024)
    if (doc.keys() != {"version", "sha256"} or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["sha256"], dict)):
        raise ValueError()
    files = doc["sha256"]
    if not REQUIRED <= files.keys() or len(files) > 512 or len({k.casefold() for k in files}) != len(files):
        raise ValueError()
    for name, digest in files.items():
        parts = name.split("/")
        if (len(name) > 240 or len(parts) > 12 or name.casefold() == "tools/managed.json"
                or (name not in ROOT_FILES | OPTIONAL and not
                    (len(parts) > 1 and parts[0] in ("app", "interface", "tools", "licenses")))
                or any(not re.fullmatch(r"[\w-][\w .-]*", part) or part.endswith((" ", "."))
                       or part.casefold() in {"data", "media", "webview", "backups", "cookies"}
                       for part in parts)
                or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)):
            raise ValueError()
        backup._path(root / name)  # reject device names before opening any files
    return files


def managed(root, external):
    files = _manifest(root)
    missing = changed = skipped = unreadable = total = 0
    for name, expected in files.items():
        path = root / name
        try:
            if _regular(path):
                total += path.stat().st_size
                if total > 512 * backup.MIB:
                    raise ValueError()
                changed += _digest(path) != expected
            elif external and name == "app/mpv.exe":
                skipped += 1
            else:
                missing += 1
        except (OSError, ValueError, backup.ProfileError):
            unreadable += 1
    msg = f"清单 {len(files)} 项，缺失 {missing}，变动 {changed}，无法核验 {unreadable}，可选跳过 {skipped}。"
    failed = missing + changed + unreadable
    if failed:
        msg += " 核对自定义配置和联网版准备步骤，必要时从可信发行包重新解压。"
    return result("error" if failed else "ok", msg, total=len(files), missing=missing,
                  changed=changed, unreadable=unreadable, skipped=skipped)


def yt_dlp(root):
    if _digest(root / "app/yt-dlp.exe") == YTDLP:
        return result("ok", "2026.10.21，固定版本校验通过。", version="2026.10.21")
    return result("error", "缺失或校验失败。联网版请核对准备步骤，离线版请重新解压。")


def deno(root):
    exe = root / "app/deno.exe"
    if not _regular(exe):
        return result("warning", "可选组件未安装，部分 YouTube 链接可能受限。", installed=False)
    if not components.verified(exe, components.DENO_SHA, 128):
        return result("error", f"未通过 {DENO_VERSION} 固定版本校验，请从可信来源重新安装。")
    return result("ok", f"{DENO_VERSION}，固定版本校验通过。", installed=True, version=DENO_VERSION)


def _registration(winreg, browser, expected):
    key = fr"Software\{browser}\NativeMessagingHosts\{HOST}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ) as handle:
            value, kind = winreg.QueryValueEx(handle, "")
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unknown"
    if kind != winreg.REG_SZ or not isinstance(value, str) or not value or "\0" in value:
        return "unknown"
    # Compare as text only. In particular, never stat an arbitrary registry target.
    return "registered" if value.lower() == str(expected).lower() else "other"


def _bridge_matches(root, manifest):
    launcher = manifest.with_name("native_host.bat")
    expected = dict(name=HOST, description="Yiqikan", path=str(launcher),
                    type="stdio", allowed_origins=[ORIGIN])
    if not _regular(manifest) or not _regular(launcher):
        return False
    if (backup._object(backup._read(manifest, 8192) or b"", 8192) != expected
            or backup._read(launcher, 4096) != LAUNCHER
            or not _regular(root / "desktop.json") or _data_dir(root, None) != root / "data"):
        return False
    files = _manifest(root)
    return all(name in files and _digest(root / name) == files[name] for name in BRIDGE_FILES)


def browser_bridge(root):
    if os.name != "nt":
        return result("warning", "仅在 Windows 上检查当前用户登记。", chrome="unknown", edge="unknown")
    import winreg
    manifest = root / "app/browser-bridge" / (HOST + ".json")
    targets = {"chrome": _registration(winreg, r"Google\Chrome", manifest),
               "edge": _registration(winreg, r"Microsoft\Edge", manifest)}
    labels = {"missing": "未登记", "other": "指向其他位置", "registered": "指向本包", "unknown": "无法核实"}
    msg = f"Chrome {labels[targets['chrome']]}，Edge {labels[targets['edge']]}。"
    if "registered" in targets.values():
        try:
            matches = _bridge_matches(root, manifest)
        except (OSError, ValueError, backup.ProfileError):
            matches = False
        if not matches:
            return result("error", msg + "本包桥接文件异常，请核对安装后重新登记。", **targets)
        msg += "本包桥接文件校验通过。"
    status = "ok" if all(v == "registered" for v in targets.values()) else "warning"
    return result(status, msg, **targets)


def webview2():
    if os.name != "nt":
        return result("warning", "仅在 Windows 上检查运行时登记。")
    import winreg
    key = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as handle:
                value, kind = winreg.QueryValueEx(handle, "pv")
            if (kind == winreg.REG_SZ and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){3}", value)
                    and any(map(int, value.split(".")))):
                return result("ok", f"检测到运行时登记 {value}。", version=value)
        except OSError:
            pass
    return result("error", "未检测到有效登记，请检查 Microsoft Edge WebView2 运行时。")


def _file_version(path):
    """Read the numeric VS_FIXEDFILEINFO only. Never load the chosen application."""
    if os.name != "nt":
        return None
    kind = ctypes.c_ulong()
    if not ctypes.windll.kernel32.GetBinaryTypeW(str(path), ctypes.byref(kind)) or kind.value not in (0, 6):
        raise ValueError()
    version = ctypes.WinDLL("version.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    size = version.GetFileVersionInfoSizeExW(2, str(path), None)
    if not 0 < size <= backup.MIB:
        return None
    data = ctypes.create_string_buffer(size)
    ptr, count = ctypes.POINTER(ctypes.c_uint32)(), ctypes.c_uint()
    if (not version.GetFileVersionInfoExW(2, str(path), 0, size, data)
            or not version.VerQueryValueW(data, "\\", ctypes.byref(ptr), ctypes.byref(count))
            or count.value < 16 or ptr[0] != 0xFEEF04BD):
        return None
    numbers = (ptr[2] >> 16, ptr[2] & 65535, ptr[3] >> 16, ptr[3] & 65535)
    return ".".join(map(str, numbers)) if any(numbers) else None


async def _ipc(pipe):
    client = mpvipc.MpvIpc(pipe)
    try:
        await client.connect(timeout=3)
        return await client.command("get_property", "mpv-version", timeout=1.5)
    finally:
        client.close()


def _probe(path):
    # Copy just the pinned bytes into an empty directory. No DLLs, configs,
    # scripts, PATH search or environment options from the inspected package.
    buf = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetTempPathW(len(buf), buf) < len(buf):
        raise ValueError()
    parent = backup._path(buf.value)
    if not backup._regular(parent, directory=True):
        raise ValueError()
    with tempfile.TemporaryDirectory(prefix="yiqikan-doctor-", dir=parent) as temp:
        exe = Path(temp) / "mpv.exe"
        with exe.open("xb") as out:
            if _digest(path, out) != MPV:
                raise ValueError()
        pipe = r"\\.\pipe\yiqikan-doctor-" + secrets.token_hex(16)
        args = [str(exe), "--no-config", "--load-scripts=no", "--ytdl=no", "--idle=yes", "--force-window=no",
                "--terminal=no", "--vo=null", "--ao=null", "--input-ipc-server=" + pipe]
        with subprocess.Popen(args, cwd=temp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                              env={"SystemRoot": os.environ["SystemRoot"], "PATH": "", "TEMP": temp, "TMP": temp}) as p:
            try:
                return asyncio.run(_ipc(pipe))
            finally:
                if p.poll() is None:
                    p.kill()
                p.wait(timeout=3)


def player(root, data, *, probe_ipc=False):
    raw = backup._read(data / "player.json", 8192)
    bundled = root / "app/mpv.exe"
    if raw is not None:
        saved = backup._object(raw, 8192)
        text = saved.get("path")
        if (saved.keys() != {"path", "engine"} or not isinstance(text, str) or len(text) > 259
                or not text.isprintable() or not Path(text).is_absolute() or ".." in Path(text).parts):
            raise ValueError()
        path = backup._path(text)
        engine = ENGINES.get(path.name.lower())
        if not engine or saved["engine"] != engine or path == bundled or not _regular(path):
            raise ValueError()
        version = _file_version(path)
        msg = f"外部 {engine}，文件版本{version or '未知'}。未启动外部程序，IPC 未实测。"
        if engine == "mpv":
            msg += " 引擎需 0.38 或以上，请用「选择播放器」复核。"
        return result("warning", msg, engine=engine, version=version, ipc="unverified")
    if _digest(bundled) != MPV:
        return result("error", "内置 mpv 缺失或校验失败，未启动。请完成组件准备或重新选择播放器。",
                      engine="bundled", ipc="skipped")
    if not probe_ipc:
        return result("ok", "内置 mpv 0.42.0 校验通过，未启动 IPC 实测。",
                      engine="bundled", version="0.42.0", ipc="skipped")
    if os.name != "nt":
        return result("warning", "内置 mpv 0.42.0 校验通过，仅在 Windows 上实测 IPC。",
                      engine="bundled", version="0.42.0", ipc="skipped")
    try:
        value = _probe(bundled)
        if isinstance(value, str) and re.match(r"mpv v?0\.42\.0(?:[-\s]|$)", value):
            return result("ok", "内置 mpv 0.42.0，JSON IPC 应答正常。", engine="bundled",
                          version="0.42.0", ipc="ok")
    except (OSError, ValueError, mpvipc.MpvError, subprocess.SubprocessError, asyncio.TimeoutError):
        pass
    return result("error", "内置 mpv 0.42.0，IPC 探测失败。请检查运行权限和临时空间。",
                  engine="bundled", version="0.42.0", ipc="failed")


def _state(data):
    raw = backup._read(data / MARKET, schema.MAX_STATE)
    if raw is None:
        return None, state.empty()
    obj = backup._object(raw, schema.MAX_STATE)
    if type(obj.get("schema")) is int and obj["schema"] > state.LATEST_FORMAT:
        raise NewerFormat()
    # Fail closed, including a damaged single row, duplicate key or understated reader floor.
    backup._market(obj)
    return raw, obj


class NewerFormat(Exception):
    pass


def _inventory(rows):
    counts = Counter(state.metadata(row)["kind"] for row in rows.values())
    return {kind: counts[kind] for kind in PRESETS}


def _describe(counts):
    return "、".join(f"{label} {counts[k]}" for k, label in PRESETS.items())


def plugins(data):
    raw, obj = _state(data)
    rows = obj["installed"]
    version = obj["schema"] if raw is not None else None
    counts = _inventory(rows)
    msg = "尚未安装插件。" if version is None else f"格式 {version}，共 {len(rows)} 项（{_describe(counts)}，含停用项）。"
    if version is not None and version >= 6:
        if version >= 8:
            msg += " 退到格式 7 需卸载画面预设。"
        if version >= 7:
            msg += " 退到格式 6 需卸载画面、音效和字幕预设。"
        msg += " 退到 v0.12.0（格式 5）还要将总数减至 32 项以内。停用无效。"
    return result("ok", msg, schema=version, installed=len(rows), presets=counts)


def playback(data):
    series = backup.series_memory.FILENAME
    if _regular(data / series):
        backup._validate(series, backup._read(data / series, backup.LIMITS[series]))
    name = "playback-preferences.json"
    path = data / name
    if not _regular(path):
        return result("ok", "使用默认播放偏好。")
    backup._validate(name, backup._read(path, backup.LIMITS[name]))
    return result("ok", "解码、片头片尾记忆、快进步长、回看提示和影院拟音设置格式正常。")


def bookmarks(data):
    name = "bookmarks.json"
    path = data / name
    raw = backup._read(path, backup.LIMITS[name]) if _regular(path) else None
    count = backup._validate(name, raw)["items"] if raw is not None else 0
    msg = f"已核对 {count} 条书签，时间与片段格式正常。" if count else "尚未保存书签。"
    return result("ok", msg, items=count)


def library_sites(data):
    # A read-only check, even while the native writer owns the temporary lock.
    name = backup.LIBRARY_SITES
    path = data / name
    raw = backup._read(path, backup.LIMITS[name]) if _regular(path) else None
    count = backup._validate(name, raw)["items"] if raw is not None else 0
    if _regular(path.with_suffix(".json.lock")):
        return result("warning", "站点写锁存在，请退出所有客户端后重新检查。")
    msg = f"已保存 {count} 个站点，格式正常。未连接片库。" if count else "尚未保存站点。"
    return result("ok", msg, items=count)


def _poster_inventory(data):
    """Fail closed on unsafe or corrupt images. Never derive a path from a directory listing."""
    name = backup.diary.FILENAME
    path = data / name
    raw = backup._read(path, backup.LIMITS[name]) if _regular(path) else None
    info = backup._validate(name, raw) if raw is not None else dict(items=0)
    refs = backup._poster_refs(raw)
    images = backup.diary_posters
    stale = {}
    total = count = ignored = 0
    if backup._regular(data / images.DIR, directory=True):
        for filename in sorted(images.list_names(data)):
            match = images.NAME.fullmatch(filename)
            if not match:
                ignored += 1
                continue
            ticket = match.group(1)
            if not _regular(data / images.DIR / (ticket + ".jpg")):
                raise ValueError()
            image = images.read(data, ticket)
            if images.DIR + "/" + filename in refs:
                count += 1
                total += len(image)
            else:
                stale[ticket] = backup._sha(image)
    if total > backup.MAX_POSTER_BYTES:
        raise ValueError()
    info.update(posters=count, poster_bytes=total, missing_posters=len(refs) - count,
                orphan_posters=len(stale), ignored_files=ignored)
    return raw, info, stale


def diary(data):
    raw, info, stale = _poster_inventory(data)
    message = "尚未保存票夹。" if raw is None else f"共 {info['items']} 张票，{info['posters']} 张剧照。"
    if info["missing_posters"]:
        message += f"缺少 {info['missing_posters']} 张剧照，仍可查看票根。"
    if stale:
        message += (f"有 {len(stale)} 张未关联剧照。" if raw is not None
                    else "找不到票夹索引，请先恢复票夹，保留剧照。")
    if info["ignored_files"]:
        message += "已跳过其他文件。"
    warn = stale or info["missing_posters"] or info["ignored_files"]
    return result("warning" if warn else "ok", message, **info)


def clean_posters(data, *, confirm=False, sha256=None):
    """Preview without creating locks. Rebuild the plan under both writer locks before unlinking."""
    def scan():
        raw, info, stale = _poster_inventory(data)
        if raw is None and stale:
            raise ValueError()
        digest = backup._sha(json.dumps([backup._sha(raw), stale], sort_keys=True).encode())
        return raw, info, stale, digest

    images = backup.diary_posters
    removed = 0
    try:
        if confirm is not True:
            _, info, stale, digest = scan()
            return dict(info, ok=True, changed=False, sha256=digest,
                        message=f"可清理 {len(stale)} 张未关联剧照，尚未删除。")
        with backup._locked(data, [backup.diary.FILENAME]):
            raw, _, stale, digest = scan()
            index = data / backup.diary.FILENAME
            if sha256 is not None and digest != sha256:
                raise ValueError()
            if stale:
                prior = index.lstat()
                if backup._read(index, backup.diary.MAX_BYTES) != raw:
                    raise ValueError()
            for ticket, expected in stale.items():
                current = index.lstat()
                if (not os.path.samestat(prior, current) or prior.st_mtime_ns != current.st_mtime_ns
                        or prior.st_size != current.st_size
                        or backup._sha(images.read(data, ticket)) != expected):
                    raise ValueError()
                images.remove(data, ticket)
                removed += 1
        return dict(ok=True, changed=bool(removed), removed=removed, message=f"已清理 {removed} 张未关联剧照。")
    except (OSError, ValueError, backup.ProfileError):
        return dict(ok=False, changed=bool(removed), removed=removed,
                    message=f"清理已停止，已删除 {removed} 张。请退出播放器，核对票夹与剧照后重新预览。")


def check(root, data, *, probe_ipc=False):
    def inspect(call, message):
        try:
            return call()
        except NewerFormat:
            return result("error", "存档来自更新版本，请在对应新版中处理。")
        except Exception:
            # No paths, registry values, argv, exception details or child logs.
            return result("error", message)

    uncertain = result("error", "无法确认数据位置，请用 --data-dir 指定本机数据目录。")
    selected = uncertain if data is None else inspect(
        lambda: player(root, data, probe_ipc=probe_ipc), "播放器设置或文件异常，请重新选择可信的本机播放器。")
    external = selected.get("engine") in ENGINES.values() and selected["status"] != "error"
    checks = {
        "player": selected,
        "yt_dlp": inspect(lambda: yt_dlp(root), "解析器文件不可读或不安全，请重新解压。"),
        "deno": inspect(lambda: deno(root), "组件文件不可读或不安全，请核对安装。"),
        "browser": inspect(lambda: browser_bridge(root), "无法核验本机桥，请核对登记与组件文件。"),
        "webview2": inspect(webview2, "无法读取运行时登记，请检查 WebView2。"),
        "managed": inspect(lambda: managed(root, external), "完整性清单缺失、异常或不可读，请重新解压可信发行包。"),
        "plugins": uncertain if data is None else inspect(
            lambda: plugins(data), "存档异常或不可读。保留原件，请用新版检查插件存档。"),
        "playback": uncertain if data is None else inspect(
            lambda: playback(data), "播放偏好异常或不可读。请保留原件，检查解码、片头片尾记忆、快进步长和回看提示设置。"),
        "bookmarks": uncertain if data is None else inspect(
            lambda: bookmarks(data), "书签格式、片段区间异常或文件不可读，请保留原件并检查备份。"),
        "library_sites": uncertain if data is None else inspect(
            lambda: library_sites(data), "站点文件异常或不可读。请保留原件，仍可使用临时连接。"),
        "diary": uncertain if data is None else inspect(
            lambda: diary(data), "票夹或剧照异常、不可读，请保留原件并检查备份。"),
    }
    return dict(ok=all(item["status"] != "error" for item in checks.values()), command="check", checks=checks)


def _plan(data, target):
    if type(target) is not int or target not in TARGETS:
        raise ValueError()
    raw, obj = _state(data)
    rows = obj["installed"]
    remove = {k: row for k, row in rows.items()
              if state.metadata(row)["kind"] in PRESETS and state.STATE_FORMAT[state.metadata(row)["kind"]] > target}
    keep = {k: row for k, row in rows.items() if k not in remove}
    kinds = [state.metadata(row)["kind"] for row in keep.values()]
    floor = state.SPLIT_FORMAT if len(keep) > schema.MAX_INSTALLED else 1
    after = max([floor] + [state.STATE_FORMAT[kind] for kind in kinds])
    counts = _inventory(remove)
    version = obj["schema"] if raw is not None else None
    plan = dict(ok=True, command="preview", target=target, before=version, after=after if remove else version,
                sha256=backup._sha(raw), remove=counts, disabled=sum(not row["enabled"] for row in remove.values()),
                remaining=len(keep), changed=False)
    msg = f"目标格式 {target}。待卸载 {_describe(counts)}，其中停用 {plan['disabled']} 项。"
    if after > target:
        excess = len(keep) - schema.MAX_INSTALLED
        return dict(plan, ok=False, excess=excess, message=msg + f" 卸载后仍超出上限 {excess} 项，请先手动精简。"), None
    if not remove:
        if obj["schema"] > target:
            return dict(plan, ok=False, message="存档标记过高但没有可卸载的预设，请在新版中核对。"), None
        return dict(plan, message="已兼容目标格式，无需操作。"), None
    updated = dict(installed=keep, schema=after, revision=(obj["revision"] + 1) % 2**52 or 1)
    new = json.dumps(updated, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    backup._validate(MARKET, new)
    msg += f" 将保留 {len(keep)} 项，降至格式 {after}。被卸载项的设置、授权和旧版本一并移除。"
    return dict(plan, message=msg), (raw, new)


def preview(data, target):
    return _plan(data, target)[0]


def downgrade(data, target, *, confirm=False, sha256=None):
    if confirm is not True:
        return dict(ok=False, command="downgrade", changed=False, message="请先预览并用 --confirm 明确确认。")
    plan, changes = _plan(data, target)
    plan["command"] = "downgrade"
    if sha256 is not None and sha256 != plan["sha256"]:
        return dict(plan, ok=False, message="与预览时的存档不一致，请重新预览。")
    if changes is None:
        return plan
    raw, new = changes
    try:
        # Only this file is in the rollback archive. The same lock order and
        # compare-before-replace rules as backup_profile.py protect later edits.
        with backup._locked(data, [MARKET]):
            if backup._read(data / MARKET, schema.MAX_STATE) != raw:
                return dict(plan, ok=False, message="插件存档已变动，请重新预览。")
            archive = backup._generated(data, "doctor")
            original, desired = {MARKET: raw}, {MARKET: new}
            backup._save(archive, original, "bundled", {MARKET: backup._sha(new)})
            plan["backup"] = archive.name
            backup._apply(data, original, desired, archive)
        return dict(plan, changed=True, message=f"已备份并卸载{_describe(plan['remove'])}。当前格式 {plan['after']}。")
    except (OSError, backup.ProfileError, KeyboardInterrupt):
        if "backup" not in plan:
            return dict(plan, ok=False, message="未写入。请退出所有实例，检查文件占用、备份目录权限和可用空间。")
        try:
            restored = backup._read(data / MARKET, schema.MAX_STATE) == raw
        except (OSError, backup.ProfileError):
            restored = False
        msg = "已核对原存档未变。" if restored else "未能确认复原，请保留备份并核对存档。"
        return dict(plan, ok=False, changed=False if restored else None, message="写入中止。" + msg)


def display(report, as_json=False):
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif "checks" in report:
        print("一起看 · 离线体检")
        for name, item in report["checks"].items():
            status = {"ok": "通过", "warning": "提示", "error": "异常"}[item["status"]]
            print(f"【{status}】{LABELS[name]}  {item['message']}")
    else:
        print(report["message"])
        if report.get("backup"):
            print("私密备份（数据目录的 backups 中，请勿分享）", report["backup"])


def interactive(root, data):
    def finish(ok):
        if ok:  # The .cmd launcher pauses separately on non-zero exit.
            try:
                input("\n按回车退出 > ")
            except EOFError:
                pass
        return ok

    report = check(root, data)
    display(report)
    if report["checks"].get("diary", {}).get("orphan_posters"):
        plan = clean_posters(data)
        display(plan)
        if plan["ok"] and plan["orphan_posters"]:
            if input("退出所有窗口后输入大写 CLEAN 永久删除未关联剧照，回车跳过 > ").strip() == "CLEAN":
                completed = clean_posters(data, confirm=True, sha256=plan["sha256"])
                display(completed)
                if not completed["ok"]:
                    return finish(False)
    if (report["checks"]["plugins"].get("schema") or 0) < 6:
        return finish(report["ok"])
    choice = input("\n降级预检。输入目标格式 5（v0.12.0）、6 或 7，直接回车退出 > ").strip()
    if choice not in ("5", "6", "7"):
        return report["ok"]
    plan = preview(data, int(choice))
    display(plan)
    if not plan["ok"] or not any(plan["remove"].values()):
        return finish(plan["ok"])
    print("请先退出所有窗口和关联播放器。将自动备份插件存档，私密备份请勿分享。")
    if input("输入大写 REMOVE 确认卸载，其他输入取消 > ").strip() != "REMOVE":
        print("已取消。")
        return finish(True)
    completed = downgrade(data, int(choice), confirm=True, sha256=plan["sha256"])
    display(completed)
    return finish(completed["ok"])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can include raw command-line arguments.
        raise UsageError()


class UsageError(Exception):
    pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = Parser(prog="doctor.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("command", nargs="?", choices=["check", "interactive", "preview", "downgrade", "clean-posters"],
                        default="check")
    parser.add_argument("--root", help="便携包默认检查自身。从源码运行时请指定含 Yiqikan.exe 的便携包根目录")
    parser.add_argument("--data-dir", help="本机数据目录，默认为便携版下的 data")
    parser.add_argument("--target", type=int, choices=TARGETS, help="旧客户端支持的最高插件格式")
    parser.add_argument("--confirm", action="store_true", help="明确确认卸载或清理")
    parser.add_argument("--sha256", help="要求与预览摘要一致")
    parser.add_argument("--json", action="store_true", help="输出脱敏 JSON")
    parser.add_argument("--probe-ipc", action="store_true", help="仅 check 时启动已校验的内置 mpv 副本实测 IPC")
    try:
        args = parser.parse_args(argv)
        if ((args.command in ("preview", "downgrade")) != (args.target is not None)
                or (args.command not in ("downgrade", "clean-posters") and (args.confirm or args.sha256 is not None))
                or (args.command == "clean-posters" and not args.confirm and args.sha256 is not None)
                or (args.command != "check" and args.probe_ipc)
                or (args.command == "interactive" and args.json)
                or (args.sha256 is not None and not re.fullmatch("[a-f0-9]{64}", args.sha256))):
            raise UsageError()
        root = backup._path(ROOT if args.root is None else args.root)
        data = _data_dir(root, args.data_dir)
        if args.command == "interactive":
            return 0 if interactive(root, data) else 1
        if args.command == "check":
            report = check(root, data, probe_ipc=args.probe_ipc)
        elif data is None:
            report = dict(ok=False, message="无法确认数据位置，请用 --data-dir 指定本机数据目录。")
        elif args.command == "preview":
            report = preview(data, args.target)
        elif args.command == "clean-posters":
            report = clean_posters(data, confirm=args.confirm, sha256=args.sha256)
        else:
            report = downgrade(data, args.target, confirm=args.confirm, sha256=args.sha256)
    except UsageError:
        display(dict(ok=False, message="参数错误，请运行 doctor.py --help 查看用法。"), "--json" in argv)
        return 2
    except NewerFormat:
        report = dict(ok=False, message="存档来自更新版本，请使用对应新版。")
    except (KeyboardInterrupt, EOFError):
        report = dict(ok=False, message="操作已中止，请核对存档和备份。")
    except Exception:
        report = dict(ok=False, message="请检查本机目录、读写权限、插件存档格式及内容，保留原件。")
    display(report, "--json" in argv)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
