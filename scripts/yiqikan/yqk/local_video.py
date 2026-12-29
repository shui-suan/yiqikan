"""Only paths selected in native dialogs. No playlists, links or network shares."""
import os
import re
import stat

from .common import BridgeError, bare_filename

VIDEO_EXTENSIONS = frozenset((".mkv", ".mp4", ".webm", ".avi", ".mov", ".flv", ".ts", ".m2ts",
                              ".wmv", ".m4v", ".mpg", ".mpeg", ".rmvb", ".ogv"))
MAX_ENTRIES = 4096
MAX_VIDEOS = 200


def _checked(path, folder=False, *, extensions=VIDEO_EXTENSIONS):
    """Validate a desktop choice without resolving URLs, playlists, UNC or linked paths."""
    if (not isinstance(path, str) or not 1 <= len(path) <= 4096 or not os.path.isabs(path)
            or path.replace("\\", "/").startswith("//")
            or not folder and os.path.splitext(path)[1].lower() not in extensions):
        return None
    drive, tail = os.path.splitdrive(path)
    parts = tail.replace("/", os.sep).split(os.sep)[1:]
    if not parts or not all(bare_filename(p) for p in parts):
        return None
    root = drive + os.sep
    if os.name == "nt":
        import ctypes
        # Drive letters can also point at network shares. Don't stat those.
        if (len(drive) != 2 or not drive[0].isascii() or not drive[0].isalpha() or drive[1] != ":"
                or (os.path.isreserved(path) if hasattr(os.path, "isreserved") else
                    any(re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]|conin\$|conout\$)",
                                     p.partition(".")[0].rstrip()) for p in parts))
                or ctypes.windll.kernel32.GetDriveTypeW(root) not in (2, 3, 5, 6)):
            return None
    try:
        for part in parts:
            root = os.path.join(root, part)
            info = os.lstat(root)
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return None
    except (OSError, ValueError):
        return None
    if folder:
        return root if stat.S_ISDIR(info.st_mode) else None
    return root if stat.S_ISREG(info.st_mode) and info.st_size else None


def local_video(path):
    return _checked(path)


def long_local_path(path):
    """Expand an existing local DOS alias for comparison, never follow a link.

    Normal paths, missing files, network drives and virtual DAV keys keep their
    original spelling. Avoid resolving the filesystem on ordinary comparisons.
    """
    if os.name != "nt" or "~" not in path or not re.search(r"~[0-9]", path):
        return path
    import ctypes
    try:
        ext = os.path.splitext(path)[1].lower()
        if not _checked(path, extensions=(ext,)):
            return path
        buf = ctypes.create_unicode_buffer(4097)
        n = ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf))
        if 0 < n < len(buf) and buf.value != path:
            full = buf.value
            if (_checked(full, extensions=(os.path.splitext(full)[1].lower(),))
                    and os.path.samestat(os.lstat(path), os.lstat(full))):
                return full
    except (OSError, ValueError):
        pass
    return path


def local_path_key(path):
    return os.path.normcase(long_local_path(path))


def _natural_key(name):
    parts = re.split(r"([0-9]+)", name.casefold())
    return tuple(int(part) if i % 2 else part for i, part in enumerate(parts)), name


def scan_folder(path):
    """Shallow enumeration for a single desktop operation, outside the event loop."""
    from .queue_store import make_item

    root = _checked(path, folder=True)
    if not root:
        raise BridgeError("INVALID_FOLDER", "请选择本机的普通视频文件夹，不能使用链接或共享目录")
    try:
        before = os.lstat(root)
        names = []
        with os.scandir(root) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_ENTRIES:
                    raise BridgeError("FOLDER_LIMIT", "目录超过 4096 项，请选择单季文件夹")
                if os.path.splitext(entry.name)[1].lower() in VIDEO_EXTENSIONS:
                    names.append(entry.name)
        prepared = []
        for name in sorted(names, key=_natural_key):
            video = local_video(os.path.join(root, name))
            if not video:
                continue
            if len(prepared) >= MAX_VIDEOS:
                raise BridgeError("FOLDER_LIMIT", "每次最多导入 200 个视频，请选择单季文件夹")
            prepared.append(make_item({"input": video}))
        if not _checked(root, folder=True) or not os.path.samestat(before, os.lstat(root)):
            raise BridgeError("INVALID_FOLDER", "文件夹已变更，请重新选择")
    except (OSError, ValueError, UnicodeError):
        raise BridgeError("INVALID_FOLDER", "无法读取这个文件夹，请检查访问权限") from None
    if not prepared:
        raise BridgeError("NO_VIDEOS", "当前文件夹没有可导入的本机视频，不读取子目录")
    return prepared
