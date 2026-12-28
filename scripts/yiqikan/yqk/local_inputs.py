"""Local playlist input and video-frame capture. Neither operation uses room APIs."""
import os
import secrets
import stat
import tempfile
import time

from .common import BridgeError, bare_filename
from .local_video import MAX_VIDEOS, VIDEO_EXTENSIONS, _checked
from .mpvipc import MpvError

PLAYLIST_BYTES = 512 * 1024
PLAYLIST_TYPES = (".m3u", ".m3u8")


def checked_file(path, extensions):
    """Accept only native regular files. Do not echo a rejected path to the UI."""
    checked = _checked(path, extensions=extensions)
    if checked:
        try:
            with open(checked, "rb") as stream:
                head = stream.read(4096)
            head = (head[3:] if head.startswith(b"\xef\xbb\xbf") else head).lstrip().lower()
            if head.startswith((b"#extm3u", b"#ext-x-", b"[playlist]", b"file:", b"http:", b"https:", b"edl://")):
                checked = None
        except OSError:
            checked = None
    if not checked:
        raise BridgeError("BAD_REQUEST", "请选择受支持的本机文件，不接受网络路径或链接")
    return checked


def _invalid():
    return BridgeError("INVALID_PLAYLIST", "片单只能包含本目录或子目录中的本机视频，未添加任何条目")


def _limit():
    return BridgeError("PLAYLIST_TOO_LARGE", "片单最多 512 KiB、200 个视频，请分批导入")


def _read_list(path):
    before = os.lstat(path)
    if before.st_size > PLAYLIST_BYTES:
        raise _limit()
    with open(path, "rb") as f:
        if not os.path.samestat(before, os.fstat(f.fileno())):
            raise _invalid()
        raw = f.read(PLAYLIST_BYTES + 1)
    if len(raw) > PLAYLIST_BYTES:
        raise _limit()
    if not _checked(path, extensions=PLAYLIST_TYPES) or not os.path.samestat(before, os.lstat(path)):
        raise _invalid()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        if path.lower().endswith(".m3u8"):
            raise BridgeError("INVALID_PLAYLIST", "请将 M3U8 片单保存为 UTF-8") from None
        text = raw.decode("gb18030")
    if any(ord(c) < 32 and c not in "\t\r\n" for c in text):
        raise _invalid()
    lines = [line.strip() for line in text.splitlines()]
    # A master playlist may name *local* variants or segments. Check the
    # entire document for HLS directives before inspecting any of its paths.
    if any(line.upper().startswith("#EXT-X-") for line in lines):
        raise BridgeError("HLS_PLAYLIST", "这是 HLS 流清单，请使用视频网址打开，不能作为本机剧集导入")
    rows = [line for line in lines if line and not line.startswith("#")]
    if len(rows) > MAX_VIDEOS:
        raise _limit()
    if not rows:
        raise _invalid()
    return rows


def _resolve(base, row):
    # Never URL-decode, expand environment variables, or let normpath hide
    # parent traversal. Accept .\Episode.mkv and absolute names in this tree.
    row = row.replace("\\", "/")
    if row.startswith("//") or len(row) > 4096:
        raise _invalid()
    drive, tail = os.path.splitdrive(row)
    if (drive and not tail.startswith("/")) or (not drive and os.name == "nt" and row.startswith("/")):
        raise _invalid()
    parts = (tail[1:] if tail.startswith("/") else tail).split("/")
    if not all(p == "." or bare_filename(p) for p in parts):
        raise _invalid()
    candidate = os.path.normpath(os.path.join(base, row))
    if os.path.commonpath((base, candidate)) != base:
        raise _invalid()
    try:
        return checked_file(candidate, VIDEO_EXTENSIONS)
    except BridgeError:
        raise _invalid() from None


def scan_playlist(path):
    from .queue_store import make_item

    path = _checked(path, extensions=PLAYLIST_TYPES)
    if not path:
        raise BridgeError("BAD_REQUEST", "请选择本机 .m3u 或 .m3u8 片单，不接受网络路径或链接")
    base = os.path.dirname(path)
    try:
        rows = _read_list(path)
        result = []
        for row in rows:
            video = _resolve(base, row)
            try:
                item = make_item({"input": video})
            except BridgeError:
                raise _invalid() from None
            if item["kind"] != "file" or item["local_path"] != video:
                raise _invalid()
            result.append(item)
        return result
    except (OSError, ValueError):
        raise _invalid() from None


def _screen_dir(data):
    # Check the parent before mkdir so even a failed operation cannot create
    # a directory via an existing junction.
    base = _checked(os.path.abspath(data), folder=True)
    if not base:
        raise ValueError()
    folder = os.path.join(base, "screenshots")
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    if not _checked(folder, folder=True):
        raise ValueError()
    return folder


async def capture(b, payload):
    """Write one video-only PNG below the private data root. No caller-chosen names."""
    if payload != {}:
        raise BridgeError("BAD_REQUEST", "截图不接受参数")
    if not b.frame_ready or not b.m.get("path") or b.loading or b.m.get("vid") is False:
        raise BridgeError("NO_VIDEO", "请等画面出现后再截图")
    if time.monotonic() < getattr(b, "_next_screenshot", 0):
        raise BridgeError("BUSY", "截图太快了，请稍后再试")
    b._next_screenshot = time.monotonic() + 0.5
    name = time.strftime("Yiqikan-%Y%m%d-%H%M%S-") + secrets.token_hex(6) + ".png"
    try:
        folder = _screen_dir(b.store.dir)
        before = os.lstat(folder)
        with tempfile.TemporaryDirectory(dir=folder, prefix="capture-") as tmp:
            frame = os.path.join(tmp, "frame.png")
            await b.mpv.command("screenshot-to-file", frame, "video")
            if not _checked(frame, extensions=(".png",)) or not os.path.samestat(before, os.lstat(folder)):
                raise ValueError()
            info = os.lstat(frame)
            if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                raise ValueError()
            with open(frame, "rb") as f:
                if info.st_size < 45 or f.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise ValueError()
                f.seek(-12, os.SEEK_END)
                if f.read() != b"\0\0\0\0IEND\xaeB\x60\x82":
                    raise ValueError()
            dst = os.path.join(folder, name)
            if os.path.lexists(dst):
                raise FileExistsError()
            os.rename(frame, dst)
    except (OSError, ValueError, MpvError):
        raise BridgeError("SCREENSHOT_FAILED", "无法保存画面，请检查视频状态、磁盘空间和截图目录权限") from None
    return {"filename": name}
