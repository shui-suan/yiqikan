"""User-chosen intro and credits offsets. No scanning, titles or URLs in storage."""
import hashlib
import os
import re
from urllib.parse import parse_qs, urlsplit

from . import preferences
from .common import BridgeError
from .next_episode import episode
from .queue_store import file_lock, write_json

FILENAME = "series-memory.json"
LIMIT = 400
MAX_SECONDS = 600


def key(source):
    """Group explicit episodes inside a directory. Never group by origin/CDN alone."""
    if not isinstance(source, str) or not source or len(source) > 8192:
        return None
    if os.path.isabs(source):
        folder, name = os.path.split(os.path.normcase(os.path.normpath(source)))
        pair = episode(name)
        if not folder or not name:
            return None
        group = "file\0" + folder + "\0" + ("series:" + pair[0] if pair else "folder")
    else:
        try:
            url = urlsplit(source)
            if url.scheme not in ("http", "https") or url.username is not None:
                return None
            host = url.hostname or ""
            if host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com"):
                match = re.fullmatch(r"/(?:video/(BV[a-zA-Z0-9]{10}|av[0-9]+)|bangumi/play/(ss[0-9]+))/?", url.path)
                if not match:
                    return None
                group = "bili:" + (match[1] or match[2])
            elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
                lists = parse_qs(url.query, max_num_fields=64).get("list", [])
                if len(lists) != 1 or not re.fullmatch(r"PL[A-Za-z0-9_-]{8,80}", lists[0]):
                    return None
                group = "youtube:" + lists[0]
            else:
                return None
        except ValueError:
            return None
    return hashlib.sha256(group.encode("utf-8", "surrogatepass")).hexdigest()


def valid_times(pair):
    return (isinstance(pair, dict) and pair.keys() == {"intro", "outro"}
            and all(type(t) is int and 0 <= t <= MAX_SECONDS for t in pair.values())
            and any(pair.values()))


def valid(data):
    return (isinstance(data, dict) and data.keys() == {"v", "items"}
            and type(data["v"]) is int and data["v"] == 1
            and isinstance(data["items"], dict) and len(data["items"]) <= LIMIT
            and all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) and valid_times(pair)
                    for k, pair in data["items"].items()))


def get(path, group):
    data = preferences.load(path)
    return data["items"].get(group) if valid(data) else None


def put(path, group, pair):
    if not isinstance(group, str) or not re.fullmatch("[0-9a-f]{64}", group) or (
            pair is not None and not valid_times(pair)):
        raise BridgeError("BAD_REQUEST", "请检查本剧片头和片尾秒数")
    try:
        with file_lock(os.path.splitext(path)[0] + ".lock", timeout=.1):
            data, damaged = preferences._read(path)
            if damaged is not None or data and not valid(data):
                raise BridgeError("STORAGE_ERROR", "本剧记忆文件异常，已保留原件，请先体检")
            items = data.get("items", {})
            items.pop(group, None)
            if pair is not None:
                items[group] = pair
                if len(items) > LIMIT:
                    del items[next(iter(items))]
            write_json(path, {"v": 1, "items": items})
    except OSError:
        raise BridgeError("STORAGE_ERROR", "本剧记忆保存失败，请检查写入权限") from None
