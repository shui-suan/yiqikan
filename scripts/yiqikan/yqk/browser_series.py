"""Public browser previews with separate tokens from the desktop and file imports."""
import re

from .collections_api import Collections, require
from .common import BridgeError
from .public_list import public_url


# Only accept the exact addresses built by the extension, including in standby.
# In particular, a signed playback URL cannot be turned into a resolver input.
_LIST = re.compile(
    r"https://(?:space\.bilibili\.com/[1-9][0-9]{0,17}/lists/[1-9][0-9]{0,17}\?type=(?:season|series)"
    r"|www\.youtube\.com/playlist\?list=PL[-_a-zA-Z0-9]{16,32})")


def browser_series(bridge, kind, payload):
    """Expose only resolve/page/add, never the generic desktop collection API."""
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
