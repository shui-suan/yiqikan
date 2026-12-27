"""Read a short, public sample of comments for the current video, on demand."""
import json
import re
import time
from urllib.parse import urlsplit

from .common import BridgeError, clean_text

MAX_RESPONSE = 1024 * 1024
LIMIT = 12
MAX_ROWS = 120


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


def _read(url):
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    req = urllib.request.Request(url, headers={
        "Accept": "application/json", "User-Agent": "Yiqikan/0.1 (+https://github.com/shui-suan/yiqikan)"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=5) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("response too large")
    return json.loads(raw)


def _line(name, text, limit=500):
    body = clean_text(text, limit + 1)
    if body:
        return {"author": clean_text(name, 40) or "观众",
                "text": body if len(body) <= limit else body[:limit] + "…"}


def _bili_text(row, aid, limit):
    if (not isinstance(row, dict) or row.get("oid", aid) != aid or row.get("state", 0) != 0
            or not isinstance(row.get("content"), dict) or not isinstance(row.get("member"), dict)):
        return None
    return _line(row["member"].get("uname"), row["content"].get("message"), limit)


def _bili(video, page, result):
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
    data = _read(prefix + "/x/v2/reply?type=1&oid=%d&pn=%d&ps=10&sort=2" % (aid, page))
    if data["code"] != 0:
        raise ValueError("comments unavailable")
    rows = data["data"]["replies"] or []
    meta = data["data"].get("page") or {}
    # Anonymous visits may get only three samples regardless of the total.
    if len(rows) == 10 and meta.get("num") == page and meta.get("count", 0) > page * 10:
        result["next_page"] = page + 1
    for reply in rows:
        item = _bili_text(reply, aid, 500)
        if item:
            replies = [_bili_text(r, aid, 120) for r in (reply.get("replies") or [])[:3]]
            if any(replies):
                item["replies"] = [r for r in replies if r]
            yield item


def _acfun(video, page, result):
    data = _read("https://www.acfun.cn/rest/pc-direct/comment/listByFloor?sourceId="
                 + video + "&sourceType=3&page=%d&supportZtEmot=true" % page)
    if data["result"] != 0:
        raise ValueError("comments unavailable")
    if data.get("curPage") == page and data.get("totalPage", 0) > page:
        result["next_page"] = page + 1
    for cid in data["commentIds"] or []:
        row = data["commentsMap"].get("c" + str(cid))
        if (isinstance(row, dict) and not row.get("isDelete") and not row.get("isUpDelete")
                and str(row.get("sourceId")) == video):
            yield _line(row.get("userName"), row.get("content"))


def fetch(src, page=None):
    """Only called with the output of source(). Return text, never HTML or media URLs."""
    platform, video = src
    bili = platform == "B 站"
    url = ("https://www.bilibili.com/video/" + video + "/" if bili else "https://www.acfun.cn/v/ac" + video)
    result = {"items": [], "url": url + "#comment"}
    try:
        for item in (_bili if bili else _acfun)(video, page or 1, result):
            if item:
                result["items"].append(item)
            if len(result["items"]) >= (50 if page else LIMIT):
                break
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        result["unavailable"] = True
    return result


class Feed:
    """A single, short-lived, in-memory feed for the currently playing entry."""
    def __init__(self, entry, src):
        self.entry, self.src = entry, src
        self.items = []
        self.url = None
        self.next_page = 1
        self.expires = 0

    def read(self, after):
        if type(after) is not int or not 0 <= after <= len(self.items) or after >= MAX_ROWS:
            raise BridgeError("BAD_REQUEST", "评论列表已变化，请刷新")
        if after == len(self.items) and self.next_page:
            if self.next_page == 1 and self.src[0] == "B 站":
                response = fetch(self.src)
            else:
                response = fetch(self.src, self.next_page)
            if response.get("unavailable"):
                return {"unavailable": True, "items": [], "url": response.get("url")}
            self.url = response.get("url")
            chunk = response["items"][:MAX_ROWS - len(self.items)]
            self.items.extend(chunk)
            self.next_page = response.get("next_page") if chunk else None
            self.expires = time.monotonic() + 60
        result = {"items": self.items[after:after + LIMIT]}
        if self.url:
            result["url"] = self.url
        end = after + len(result["items"])
        if end < MAX_ROWS and (end < len(self.items) or self.next_page):
            result["next"] = end
        return result
