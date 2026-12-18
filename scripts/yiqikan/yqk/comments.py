"""Read a short, public sample of comments for the current video, on demand."""
import json
import re
import urllib.request
from urllib.parse import urlsplit

from .common import clean_text

MAX_RESPONSE = 1024 * 1024
LIMIT = 12


def source(path):
    """Never forward the player URL, its query parameters or a user-supplied host."""
    if not isinstance(path, str):
        return None
    try:
        url = urlsplit(path)
    except ValueError:
        return None
    if url.scheme not in ("http", "https"):
        return None
    host = url.netloc.lower()
    if host in ("www.bilibili.com", "m.bilibili.com", "bilibili.com"):
        video = re.fullmatch(r"/video/(BV[0-9A-Za-z]{10}|av[1-9][0-9]{0,17})/?", url.path)
        if video:
            return "B 站", video[1]
    elif host in ("www.acfun.cn", "acfun.cn", "m.acfun.cn"):
        video = re.fullmatch(r"/v/ac([1-9][0-9]{0,17})(?:_\d+)?/?", url.path)
        if video:
            return "AcFun", video[1]
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/json", "User-Agent": "Yiqikan/0.1 (+https://github.com/shui-suan/yiqikan)"})
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=5) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("response too large")
    return json.loads(raw)


def _bili(video):
    prefix = "https://api.bilibili.com"
    if video.startswith("BV"):
        data = _read(prefix + "/x/web-interface/view?bvid=" + video)
        if data["code"] != 0:
            raise ValueError("video unavailable")
        aid = data["data"]["aid"]
        if type(aid) is not int or aid <= 0:
            raise ValueError("invalid aid")
    else:
        aid = int(video[2:])
    data = _read(prefix + "/x/v2/reply?type=1&oid=%d&pn=1&ps=10&sort=2" % aid)
    if data["code"] != 0:
        raise ValueError("comments unavailable")
    for reply in data["data"]["replies"] or []:
        if reply.get("oid", aid) == aid:
            yield reply["member"].get("uname"), reply["content"].get("message")


def _acfun(video):
    data = _read("https://www.acfun.cn/rest/pc-direct/comment/listByFloor?sourceId="
                 + video + "&sourceType=3&page=1&supportZtEmot=true")
    if data["result"] != 0:
        raise ValueError("comments unavailable")
    for cid in data["commentIds"] or []:
        row = data["commentsMap"].get("c" + str(cid))
        if row and not row.get("isDelete") and not row.get("isUpDelete") and str(row.get("sourceId")) == video:
            yield row.get("userName"), row.get("content")


def fetch(src):
    """Only called with the output of source(). Return text, never HTML or media URLs."""
    platform, video = src
    bili = platform == "B 站"
    url = ("https://www.bilibili.com/video/" + video + "/" if bili else "https://www.acfun.cn/v/ac" + video)
    result = {"items": [], "url": url + "#comment"}
    try:
        for name, text in (_bili(video) if bili else _acfun(video)):
            body = clean_text(text, 501)
            if body:
                result["items"].append({"author": clean_text(name, 40) or "观众",
                                        "text": body if len(body) <= 500 else body[:500] + "…"})
            if len(result["items"]) == LIMIT:
                break
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        result["unavailable"] = True
    return result
