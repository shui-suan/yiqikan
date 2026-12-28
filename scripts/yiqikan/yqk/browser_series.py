"""Public browser previews with separate tokens from the desktop and file imports."""
import re
from urllib.parse import quote, unquote

from .collections_api import Collections, require
from .common import MAX_URI, BridgeError, live_page
from .media import normalize_url
from .public_list import public_url
from .queue_store import PAGE_ITEMS


# Only accept the exact addresses built by the extension, including in standby.
# In particular, a signed playback URL cannot be turned into a resolver input.
_LIST = re.compile(
    r"https://(?:space\.bilibili\.com/[1-9][0-9]{0,17}/lists/[1-9][0-9]{0,17}\?type=(?:season|series)"
    r"|www\.youtube\.com/playlist\?list=PL[-_a-zA-Z0-9]{16,32})")


def browser_url(url):
    """Browser-only additions. Keep the public list file format and playback trust rules unchanged."""
    if not isinstance(url, str) or not url.isascii() or len(url) > MAX_URI:
        return None
    if re.fullmatch(r"https://www\.twitch\.tv/videos/[1-9][0-9]{0,18}", url):
        return url
    if url.startswith(("https://www.youtube.com/", "https://www.twitch.tv/")) and live_page(url):
        # Encoded Unicode channel names are allowed. Reject aliases and extra parameters.
        if (quote(unquote(url), safe=":/@") == url and not {".", ".."}.intersection(url.split("/"))
                and normalize_url(url) == url):
            return url
        return None
    return public_url(url)


def browser_title(url):
    if url.startswith("https://www.twitch.tv/"):
        title = ("Twitch 回放 · " if "/videos/" in url else "Twitch 直播 · ") + url.rsplit("/", 1)[1]
    elif url.endswith("/live"):
        title = "YouTube 频道直播 · " + unquote(url.split("/")[-2])
    elif "youtube.com/" in url:
        title = "YouTube · " + url.rsplit("=", 1)[1]
    elif "live.bilibili.com/" in url:
        title = "B站直播 · " + url.rsplit("/", 1)[1]
    else:
        path, _, part = url.partition("?p=")
        title = "B站 · " + path.rstrip("/").rsplit("/", 1)[1] + (" P" + part if part else "")
    return title


def browser_series(bridge, kind, payload):
    """Expose only public browser actions, never the generic desktop collection API."""
    if kind == "browser.series.tabs":
        # Validate all pages before the one queue-only room submission. Nothing
        # supplied by the browser can select a row or change playback.
        urls, session = payload.get("urls"), payload.get("room_session")
        require(payload.keys() == {"urls", "room_session"} and isinstance(urls, list)
                and 1 <= len(urls) <= PAGE_ITEMS)
        if any(not isinstance(url, str) or browser_url(url) != url for url in urls):
            raise BridgeError("INVALID_MEDIA", "只能加入公开播放页，请重新收集")
        require(len(set(urls)) == len(urls))
        room = bridge.plugins.get("sync")
        if not room or not isinstance(session, str) or not 1 <= len(session) <= 128:
            raise BridgeError("STALE_ROOM", "请重新确认当前房间")
        return room.publish_series(session, [dict(url=url, title=browser_title(url)) for url in urls])
    if kind == "browser.series.resolve":
        require(payload.keys() == {"url"} and type(payload["url"]) is str)
        url = payload["url"]
        if not (_LIST.fullmatch(url) or url.startswith("https://www.bilibili.com/") and public_url(url) == url):
            raise BridgeError("SERIES_URL", "请打开 B 站视频、合集或 YouTube 公开播放列表")
    elif kind == "browser.series.add":
        fields = {"token", "indices", "target"}
        if payload.get("target") == "room":
            fields.add("room_session")
        require(payload.keys() == fields)
    else:
        require(kind == "browser.series.page")
    if getattr(bridge, "_browser_lists", None) is None:
        bridge._browser_lists = Collections(bridge)
    return bridge._browser_lists.command(kind[len("browser."):], payload)
