"""Offline, local-only Yiqikan profile archives. Never extract ZIP paths or run a player."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import tempfile
import time
import unicodedata
from urllib.parse import urlsplit
import zipfile

from . import diary, diary_posters, history, plugin, preferences, queue_store, series_memory
from .common import BridgeError, MAX_NAME, as_pos, clean_text
from .market import schema, state
from .plugins.danmaku import DanmakuPlugin

# Only named, versioned data. No tree walk, browser profile, runtime token,
# log, cache, media, installation settings, executable or recovery fragment.
MIB = 1024 * 1024
LIBRARY_SITES = "library-sites.json"
LIMITS = {
    "queue.json": min(16 * MIB, queue_store.MAX_QUEUE_BYTES),
    "history.json": 16 * MIB,
    "bookmarks.json": history.BOOKMARK_BYTES,
    diary.FILENAME: diary.MAX_BYTES,
    "market/installed.json": schema.MAX_STATE,
    "plugins.json": preferences.MAX_BYTES,
    "plugins/sync/profile.json": preferences.MAX_BYTES,
    "plugins/danmaku/settings.json": preferences.MAX_BYTES,
    "window.json": preferences.MAX_BYTES,
    "track-preferences.json": preferences.MAX_BYTES,
    "playback-preferences.json": preferences.MAX_BYTES,
    series_memory.FILENAME: preferences.MAX_BYTES,
    LIBRARY_SITES: 128 * 1024,
}
MANIFEST = "manifest.json"
MAX_ARCHIVE = 24 * MIB
MAX_MANIFEST = 160 * 1024  # Up to 500 poster digests in both files and expected.
MAX_POSTER_BYTES = diary.MAX_ITEMS * diary_posters.MAX_BYTES
PLAYERS = ("bundled", "mpv", "vlc", "mpc-hc", "mpc-be")
FORMAT = "yiqikan-profile"
PRIVACY = "未加密，可能含本机路径、私人网址、片库站点、昵称、票夹剧照、短评和备注。请勿分享。"
PLAYER_NOTICE = "仅记录引擎名，保留本机播放器设置。请在桌面重新选择并确认外部程序。"


class ProfileError(Exception):
    """Safe for the CLI. Never echo a value taken from a record or ZIP path."""


def _check(ok, message="存档格式不兼容或内容损坏"):
    if not ok:
        raise ProfileError(message)


def _path(value):
    _check(bool(value), "请指定本机路径")
    path = Path(os.path.abspath(value))
    _check(not str(path).startswith(("\\\\", "//")), "请使用本机路径")
    if os.name == "nt":
        import ctypes
        _check(ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) in (2, 3, 6),
               "请使用本机磁盘")
        for part in path.parts[1:]:
            _check(":" not in part and part == part.rstrip(" .") and
                   not re.fullmatch(r"con(in\$|out\$)?|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]",
                                    part.split(".")[0].rstrip(), re.I), "不支持的文件名")
    return path


def _regular(path, *, directory=False):
    """Check ancestors first. In particular don't resolve through a junction."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            return False
        allowed = (stat.S_ISDIR(info.st_mode) if directory or component != path
                   else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        _check(allowed and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
               "路径类型异常，拒绝链接、重解析点或非常规文件")
    return True


def _read(path, limit):
    if not _regular(path):
        return None
    with path.open("rb") as f:
        info = os.fstat(f.fileno())
        _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
               "文件类型异常或超过大小限制")
        raw = f.read(info.st_size + 1)
        _check(len(raw) == info.st_size, "读取期间文件发生变化")
        return raw


def _object(raw, limit):
    try:
        # Bound JSON object amplification as well as input bytes and nesting.
        _check(sum(raw.count(c) for c in (b",", b"{", b"[")) <= 150000, "存档结构过大")
        obj = schema.loads(raw, limit)  # UTF-8, depth, duplicate keys, NaN
        _check(isinstance(obj, dict))
        json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return obj
    except (BridgeError, ValueError, RecursionError, OverflowError):
        raise ProfileError("JSON 格式错误或超过限制") from None


def _player(root):
    raw = _read(root / "player.json", 8192)
    if raw is None:
        return "bundled"
    obj = _object(raw, 8192)
    _check(obj.keys() == {"engine", "path"} and obj["engine"] in PLAYERS[1:]
           and isinstance(obj["path"], str) and 0 < len(obj["path"]) <= 259
           and obj["path"].isprintable(), "无法识别 player.json")
    # Even a syntactically valid absolute path is not a portable trust decision.
    return obj["engine"]


def _media(row):
    if row["kind"] == "url":
        parts = urlsplit(row["uri"])
        _check(parts.scheme in ("http", "https") and parts.hostname and parts.username is None
               and "local_path" not in row)
    else:
        path = row["local_path"]
        _check("uri" not in row and (path.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", path)
                                      or path.startswith("\\\\")))


def _queue(obj):
    _check(not obj.keys() - {"v", "rev", "current_id", "items", "trash"})
    items, trash = obj["items"], obj.get("trash", [])
    _check(isinstance(items, list) and len(items) <= queue_store.MAX_ITEMS
           and isinstance(trash, list) and len(trash) <= queue_store.TRASH_LIMIT
           and type(obj.get("rev", 0)) is int and obj.get("rev", 0) >= 0)
    ids = set()
    for record in trash:
        _check(queue_store._valid_record(record) and record.keys() == {"slot", "deleted_at", "item"})
    for row in items + [r["item"] for r in trash]:
        _check(queue_store._valid_item(row) and row["id"] not in ids)
        _check(not row.keys() - {"id", "kind", "uri", "name", "local_path", "size", "dur", "title",
                                "start_pos", "target_driver", "client_item_id", "added_by", "added_at",
                                "local_no_export", "played", "local_group", "local_tags"})
        _check(row.get("target_driver", "auto") in ("auto", "mpv", "browser")
               and type(row.get("played", False)) is bool and type(row.get("local_no_export", False)) is bool
               and isinstance(row.get("added_by", ""), str) and as_pos(row.get("dur", 0)) is not None
               and type(row.get("size", 0)) is int and row.get("size", 0) >= 0)
        queue_store._labels(row)
        _media(row)
        ids.add(row["id"])
    _check(obj.get("current_id") is None or any(row["id"] == obj["current_id"] for row in items))
    return {"items": len(items), "trash": len(trash)}


def _market(obj):
    # Same closed release, overrides, permission and placement checks as LocalState.
    _check(obj.keys() == {"schema", "revision", "installed"}
           and type(obj["schema"]) is int and 1 <= obj["schema"] <= state.LATEST_FORMAT
           and type(obj["revision"]) is int and 0 <= obj["revision"] < 2**52
           and isinstance(obj["installed"], dict))
    entries = obj["installed"]
    _check(len(entries) <= schema.MAX_INSTALLED + (schema.MAX_AVATARS if obj["schema"] >= state.SPLIT_FORMAT else 0))
    active = set()
    avatars = 0
    for pid, row in entries.items():
        kind = state.validate_row(pid, row)["kind"]
        # A disabled preset still needs a reader that understands its type.
        # Don't let a restored archive invite an old client to repair it away.
        _check(obj["schema"] >= state.STATE_FORMAT[kind])
        slot = schema.slot(kind)
        if slot is None:
            avatars += 1
        elif row["enabled"]:
            _check(slot not in active)
            active.add(slot)
    _check(avatars <= schema.MAX_AVATARS and len(entries) - avatars <= schema.MAX_INSTALLED)
    return {"items": len(entries)}


def _site_text(value, limit):
    # LibrarySites.cs counts UTF-16 code units, including both halves of an emoji.
    _check(isinstance(value, str) and 0 < len(value.encode("utf-16-le")) <= 2 * limit
           and value == value.strip() and not any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")
                                                  for c in value))


def _library_sites(raw):
    # Reuse only the bridge's offline parsers. Constructing a Library performs DNS.
    from . import webdav
    _check(not raw.startswith(b"\xef\xbb\xbf"))  # the native JSON reader rejects a BOM
    rows = schema.loads(raw, LIMITS[LIBRARY_SITES])
    _check(isinstance(rows, list) and len(rows) <= 32)
    aliases = set()
    for row in rows:
        _check(isinstance(row, dict) and row.keys() == {"alias", "url", "allow_private", "allow_http"}
               and type(row["allow_private"]) is bool and type(row["allow_http"]) is bool)
        alias, url = row["alias"], row["url"]
        _site_text(alias, 32)
        _check(not re.search(r"[@:/\\?#=]", alias) and alias.casefold() not in aliases)
        aliases.add(alias.casefold())
        _site_text(url, 2048)
        parsed = webdav._split(url)
        scheme, host, _ = webdav._origin(parsed)
        _check(scheme == "https" or row["allow_http"])
        if ":" not in host:
            _check("[" not in parsed.netloc and "]" not in parsed.netloc)
            # Different URL readers can resolve short, octal and hex IPs differently.
            if all(re.fullmatch(r"[0-9]+|0x[0-9a-f]+", part) for part in host.split(".")):
                _check(str(ipaddress.IPv4Address(host)) == parsed.hostname)
        for part in webdav._parts(parsed.path):
            folded = unicodedata.normalize("NFKC", part)
            _site_text(folded, 255)
            _check("#" not in folded)
    return {"items": len(rows)}


def _is_poster(name):
    prefix = diary_posters.DIR + "/"
    return name.startswith(prefix) and bool(diary_posters.NAME.fullmatch(name[len(prefix):]))


def _limit(name):
    return diary_posters.MAX_BYTES if _is_poster(name) else LIMITS.get(name, 0)


def _poster_refs(validated_diary):
    if validated_diary is None:
        return set()
    return {diary_posters.DIR + "/" + item["id"] + ".jpg"
            for item in _object(validated_diary, diary.MAX_BYTES)["items"] if item.get("poster") is True}


def _validate(name, raw):
    if _is_poster(name):
        try:
            diary_posters.validate(raw)
        except ValueError:
            raise ProfileError("票夹剧照格式异常或超过限制") from None
        return {}
    try:
        if name == LIBRARY_SITES:
            return _library_sites(raw)
        obj = _object(raw, LIMITS[name])
        if name == "market/installed.json":
            return _market(obj)
        for key in ("v", "schema"):
            if key in obj:
                _check(type(obj[key]) is int and obj[key] == 1)
        if name == "queue.json":
            return _queue(obj)
        if name == diary.FILENAME:
            return diary.validate(obj)
        if name in ("bookmarks.json", "history.json"):
            rows = obj["items"]
            _check(not obj.keys() - {"v", "items"} and isinstance(rows, list))
            if name == "bookmarks.json":
                _check(len(rows) <= history.BOOKMARK_LIMIT and all(history._valid_bookmark(x) for x in rows))
                counts = Counter(x["media"] for x in rows)
                _check(all(n <= history.BOOKMARKS_PER_MEDIA for n in counts.values()))
            else:
                _check(len(rows) <= history.LIMIT)
                for row in rows:
                    _check(history._valid(row) and not row.keys() - {
                        "id", "key", "kind", "uri", "local_path", "name", "title", "pos", "dur", "updated", "done"})
                    _media(row)
            _check(len({row["id"] for row in rows}) == len(rows))
            return {"items": len(rows)}
        if name == series_memory.FILENAME:
            _check(series_memory.valid(obj))
            return {"items": len(obj["items"])}
        if name == "playback-preferences.json":
            from .playback_tools import valid_preferences
            _check(valid_preferences(obj))
            return {}
        if name == "track-preferences.json":
            from .track_preferences import valid_settings
            _check(valid_settings(obj))
            return {"items": len(obj.get("items", []))}
        settings = {k: v for k, v in obj.items() if k not in ("schema", "v")}
        if name == "plugins.json":
            _check(all(k in plugin.BUILTIN and type(v) is bool for k, v in settings.items()))
        elif name == "plugins/sync/profile.json":
            _check(not settings.keys() - {"name"} and clean_text(settings.get("name", ""), MAX_NAME)
                   == settings.get("name", ""))
        elif name == "plugins/danmaku/settings.json":
            if settings:
                DanmakuPlugin._validate(settings)
        elif name == "window.json":
            _check(settings.pop("dock", "none") in ("left", "right", "none")
                   and settings.pop("bars", "auto") in ("auto", "fixed")
                   and type(settings.pop("check_updates", True)) is bool)
            _check(all(k in ("player_w", "player_h", "panel_h", "panel_x", "panel_y", "player_x", "player_y")
                       and type(v) in (float, int) and abs(v) <= 2**31 - 1 for k, v in settings.items()))
        else:
            raise ProfileError("未知存档")
        return {}
    except (ProfileError, BridgeError, KeyError, AttributeError, ValueError, TypeError, OverflowError, RecursionError):
        raise ProfileError(name + " 格式不支持、记录损坏或超过限制") from None


def _sha(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()


def _unpack(raw):
    """Accept only our small, single-disk, stored-only ZIP format."""
    _check(raw and 22 <= len(raw) <= MAX_ARCHIVE, "备份不存在、已损坏或超过大小限制")
    try:
        # Bound the central directory before ZipFile constructs any ZipInfo list.
        marker, disk, start, count, total, size, offset, comment = struct.unpack("<4s4H2IH", raw[-22:])
        _check(marker == b"PK\x05\x06" and not (disk or start or comment)
               and count == total and 1 <= total <= len(LIMITS) + diary.MAX_ITEMS + 1 and size <= 65536
               and offset + size == len(raw) - 22 and raw[-42:-38] != b"PK\x06\x07")
        files = {}
        cursor = 0
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _check(len(archive.infolist()) == count)
            for info in archive.infolist():
                name = info.filename
                limit = MAX_MANIFEST if name == MANIFEST else _limit(name)
                _check(name == info.orig_filename and name not in files and 0 < info.file_size <= limit
                       and info.compress_type == zipfile.ZIP_STORED and info.file_size == info.compress_size
                       and not (info.flag_bits or info.extra or info.comment)
                       and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                       and not info.external_attr & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY))
                # Reject hidden prefixes, unlisted local entries, gaps and local
                # headers that disagree with the directory about data encoding.
                _check(info.header_offset == cursor and raw[cursor + 6:cursor + 10] == bytes(4)
                       and raw[cursor + 28:cursor + 30] == bytes(2))
                files[name] = archive.read(info)  # checks local name, size/overlap and CRC
                cursor += 30 + len(name) + info.file_size
            _check(cursor == offset)
        meta = _object(files.pop(MANIFEST), MAX_MANIFEST)
        _check(meta.keys() == {"format", "version", "created", "player", "files", "expected"}
               and meta["format"] == FORMAT and type(meta["version"]) is int and meta["version"] == 1
               and type(meta["created"]) is int and 0 < meta["created"] < 2**53
               and meta["player"] in PLAYERS and meta["files"] == {k: _sha(v) for k, v in files.items()})
        # Only a rollback can remove a file. Its digest must still match the
        # bytes created by the previous restore, even with explicit consent.
        expected = meta["expected"]
        if expected is not None:
            _check(isinstance(expected, dict) and expected and files.keys() <= expected.keys()
                   and all(_limit(k) for k in expected)
                   and sum(_is_poster(k) for k in expected) <= diary.MAX_ITEMS)
            for name, digest in expected.items():
                _check((digest is None and name in files) or
                       (isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest)))
                files.setdefault(name, None)
        _check(files or meta["player"] != "bundled")
        stats = {name: dict(bytes=len(data), **_validate(name, data))
                 for name, data in files.items() if data is not None and name in LIMITS}
        posters = files.keys() - LIMITS.keys()
        if posters:
            _check(diary.FILENAME in files)
            active = {name for name in posters if files[name] is not None}
            _check(active <= _poster_refs(files[diary.FILENAME]))
            amount = sum(len(files[k]) for k in active)
            _check(amount <= MAX_POSTER_BYTES)
            for name in active:
                _validate(name, files[name])
            if active:
                stats[diary.FILENAME].update(posters=len(active), poster_bytes=amount)
        return files, expected, dict(sha256=_sha(raw), created=meta["created"], files=stats,
                                    player=meta["player"], player_notice=PLAYER_NOTICE, privacy=PRIVACY)
    except (KeyError, ValueError, TypeError, OverflowError, zipfile.BadZipFile, struct.error, EOFError,
            NotImplementedError, RuntimeError):
        raise ProfileError("无法读取备份，请检查 ZIP 文件及版本") from None


def _save(path, files, player, expected=None):
    _check(path.suffix.lower() == ".zip" and not _regular(path), "请指定不存在的 .zip 文件")
    entries = {k: v for k, v in files.items() if v is not None}
    meta = dict(format=FORMAT, version=1, created=int(time.time()), player=player,
                files={k: _sha(v) for k, v in entries.items()}, expected=expected)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(MANIFEST, json.dumps(meta, sort_keys=True))
        for name, data in entries.items():
            archive.writestr(name, data)
    raw = buffer.getvalue()
    _, _, summary = _unpack(raw)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _regular(path.parent, directory=True)
    # Publish only a complete, verified archive. Both operations fail if
    # another writer created the destination in the meantime.
    with ExitStack() as stack:
        staged = _stage(stack, path, raw)
        _check(_read(staged, MAX_ARCHIVE) == raw, "临时备份未通过校验")
        if os.name == "nt":
            os.rename(staged, path)
        else:
            os.link(staged, path)
    _check(_read(path, MAX_ARCHIVE) == raw, "写入后的备份未通过校验")
    return dict(summary, archive=str(path))


def _generated(root, kind):
    name = "yiqikan-%s-%s-%s.zip" % (kind, time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(4))
    return root / "backups" / name


@contextmanager
def _site_lock(path):
    # Match FileMode.CreateNew + DeleteOnClose in LibrarySites.Store. A persistent
    # advisory lock file would block all future saves in the native dialog.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_TEMPORARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        yield
    finally:
        try:
            if os.name != "nt" and os.path.samestat(path.lstat(), os.fstat(fd)):
                path.unlink()
        finally:
            os.close(fd)


@contextmanager
def _locked(root, names, *, restore=False):
    found = _regular(root, directory=True)
    _check(found or restore, "数据目录不存在，请检查 --data-dir")
    with ExitStack() as stack:
        def lock(path, *, site=False):
            _regular(path)
            try:
                stack.enter_context(_site_lock(path) if site else queue_store.file_lock(str(path), timeout=0))
            except (OSError, BridgeError):
                raise ProfileError("文件被占用，请退出所有播放器和侧边栏后重试") from None

        lock(root / "runtime.lock")
        runtime = _read(root / "runtime.json", MIB)
        if runtime is not None:
            _check(_object(runtime, MIB).get("instances") == [],
                   "仍有播放器登记在运行，请退出所有实例后重试")
        for name in sorted(names):
            if _is_poster(name):
                continue  # diary.lock covers the index and every JPEG.
            path = root / name
            if name == LIBRARY_SITES:
                lock(path.with_suffix(".json.lock"), site=True)
            elif _regular(path.parent, directory=True) or restore:
                lock(path.with_suffix(".json.lock" if name == "window.json" else ".lock"))
        yield


def _snapshot(root, names):
    result = {}
    total = 0
    poster_bytes = 0
    for name in sorted(names):
        data = _read(root / name, _limit(name))
        if data is not None:
            total += len(data)
            _check(total <= MAX_ARCHIVE, "个人数据合计超过大小限制")
            if _is_poster(name):
                poster_bytes += len(data)
                _check(poster_bytes <= MAX_POSTER_BYTES, "票夹剧照合计超过大小限制")
            _validate(name, data)
        result[name] = data
    return result


def backup(data_dir, output=None):
    root = _path(data_dir)
    path = _path(output) if output is not None else _generated(root, "profile")
    with _locked(root, LIMITS):
        files = _snapshot(root, LIMITS)
        # Only names derived from validated, marked tickets. Never walk a directory.
        posters = _snapshot(root, _poster_refs(files[diary.FILENAME]))
        files.update(posters)
        _check(sum(len(v) for v in files.values() if v) <= MAX_ARCHIVE, "个人数据合计超过大小限制")
        player = _player(root)
        _check(any(files.values()) or player != "bundled", "没有可备份的个人数据，请检查 --data-dir")
        return _save(path, files, player)


def _plan(root, files, expected, summary):
    before = _snapshot(root, files)
    posters = files.keys() - LIMITS.keys()
    if posters:
        # No restoring over or deleting an unrelated orphan, even with a forged rollback.
        linked = _poster_refs(before[diary.FILENAME])
        _check(all(before[k] is None or k in linked or before[k] == files[k] for k in posters),
               "目标含未关联剧照，请先用离线体检核对")
    if expected is not None:
        _check(expected == {k: _sha(v) for k, v in before.items()},
               "回滚目标已改变，请保留现有文件并核对数据目录")
    actions = {}
    for name, data in before.items():
        if data == files[name]:
            actions[name] = "unchanged"
        elif files[name] is None:
            actions[name] = "remove"
        else:
            actions[name] = "create" if data is None else "replace"
    if posters:
        summary["poster_actions"] = dict(Counter(actions[k] for k in posters))
    summary.update(actions={k: v for k, v in actions.items() if k in LIMITS},
                   data_dir=str(root), is_rollback=expected is not None)
    return {k: v for k, v in before.items() if actions[k] != "unchanged"}


def preview(data_dir, archive):
    files, expected, summary = _unpack(_read(_path(archive), MAX_ARCHIVE))
    _plan(_path(data_dir), files, expected, summary)
    return summary


def _stage(stack, target, value):
    if value is None:
        return None
    _regular(target)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, suffix=".tmp") as f:
        path = Path(f.name)
        stack.callback(path.unlink, missing_ok=True)
        f.write(value)
        f.flush()
        os.fsync(f.fileno())
    return path


def _swap(root, name, staged, current, desired):
    target = root / name
    _check(_read(target, _limit(name)) == current, "目标在恢复期间发生变化")
    if staged is None:
        target.unlink()
    else:
        _check(_read(staged, _limit(name)) == desired, "临时文件发生变化")
        os.replace(staged, target)


def _apply(root, before, files, rollback):
    # Allocate both sets before committing. A full disk during staging leaves
    # all originals intact. Every swap is local to the destination directory.
    if any(_is_poster(k) for k in before):
        folder = root / diary_posters.DIR
        if not _regular(folder, directory=True):
            folder.mkdir(mode=0o700)
            _regular(folder, directory=True)
    with ExitStack() as stack:
        original = {k: _stage(stack, root / k, v) for k, v in before.items()}
        incoming = {k: _stage(stack, root / k, files[k]) for k in before}
        done = []
        try:
            for name in before:
                _swap(root, name, incoming[name], before[name], files[name])
                done.append(name)
            _check(_snapshot(root, done) == {k: files[k] for k in done}, "恢复后校验失败")
        except (OSError, ProfileError, KeyboardInterrupt):
            failed = False
            for name in reversed(done):
                try:
                    _swap(root, name, original[name], files[name], before[name])
                except (OSError, ProfileError):
                    failed = True
            reason = "部分文件未能复原，请检查回滚备份" if failed else "已撤销本次写入，回滚备份"
            raise ProfileError("恢复中止，%s %s" % (reason, rollback)) from None


def restore(data_dir, archive, *, confirm=False, sha256=None):
    _check(confirm is True, "请先 preview 核对目标，再用 --confirm 明确确认恢复")
    root = _path(data_dir)
    files, expected, summary = _unpack(_read(_path(archive), MAX_ARCHIVE))
    _check(sha256 is None or sha256 == summary["sha256"], "备份与预览时的摘要不符")
    with _locked(root, files, restore=True):
        before = _plan(root, files, expected, summary)
        rollback = None
        if before:
            rollback = _generated(root, "rollback")
            undo = before.copy()
            if any(_is_poster(k) for k in before):
                # Also bind a poster-only rollback to the exact diary it came from.
                undo.setdefault(diary.FILENAME, files[diary.FILENAME])
            _save(rollback, undo, _player(root), {k: _sha(files[k]) for k in undo})
            _apply(root, before, files, rollback)
        return dict(summary, rollback=str(rollback) if rollback else None)
