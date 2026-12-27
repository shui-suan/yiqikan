"""Explicit, desktop-only lookup of public series metadata.

Bilibili uses the same public JSON service as the danmaku reader. Never resolve
media streams, invoke extractors with private options, or follow arbitrary
redirects. A caller selects positions in these results before queueing.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from http.client import HTTPSConnection
import json
import re
import threading
from urllib.parse import parse_qs, urlsplit

from .common import BridgeError, MAX_URI, as_pos, now
from .danmaku import UA
from .media import normalize_url
from .public_list import safe_title

MAX_ITEMS = 200
MAX_BYTES = 2 * 1024 * 1024   # aggregate for all pages of one lookup
TIMEOUT = 12
SOCKET_TIMEOUT = 4
MAX_JOBS = 2
CACHE_SIZE = 8
CACHE_SECONDS = 60

_WEB = "https://www.bilibili.com"
_NUMBER = r"[1-9][0-9]{0,17}"
_VIDEO = rf"BV[A-Za-z0-9]{{10}}|av{_NUMBER}"


def _source(url):
    invalid = BridgeError("SERIES_URL", "请选择 B 站视频、番剧、合集或 YouTube 公开播放列表")
    if (not isinstance(url, str) or len(url) > MAX_URI or not url.isprintable()
            or "\\" in url or any(c.isspace() for c in url)):
        raise invalid
    try:
        parts = urlsplit(url)
        query = parse_qs(parts.query, max_num_fields=64, keep_blank_values=True)
    except ValueError:
        raise invalid from None
    host, path = parts.netloc.lower(), parts.path
    if parts.scheme not in ("http", "https"):
        raise invalid
    if host == "b23.tv" and re.fullmatch(r"/[a-zA-Z0-9_-]{1,64}/?", path):
        return "short", path
    # Read only the IDs below. Never pass the original query to the network.
    if host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        from .flat_series import source
        return source(parts, query)
    if host == "space.bilibili.com":
        match = re.fullmatch(rf"/({_NUMBER})/lists/({_NUMBER})/?", path)
        if match and query.get("type", ["season"]) in (["season"], ["series"]):
            return query.get("type", ["season"])[0], match[1], match[2]
        match = re.fullmatch(rf"/({_NUMBER})/channel/(collection|series)detail/?", path)
        if match and len(query.get("sid", [])) == 1 and re.fullmatch(_NUMBER, query["sid"][0]):
            return ("season" if match[2] == "collection" else "series"), match[1], query["sid"][0]
    if host in ("www.bilibili.com", "bilibili.com", "m.bilibili.com"):
        match = re.fullmatch(rf"/(?:list|medialist/play)/({_NUMBER})/?", path)
        if match and "sid" in query:
            mode = query.get("type", ["series"])
            if (len(query["sid"]) != 1 or not re.fullmatch(_NUMBER, query["sid"][0])
                    or mode not in (["season"], ["series"])):
                raise invalid
            return mode[0], match[1], query["sid"][0]
        if match and query.get("business") in (["space_series"], ["space_collection"]):
            ids = query.get("business_id", [])
            if len(ids) != 1 or not re.fullmatch(_NUMBER, ids[0]):
                raise invalid
            return ("season" if query["business"] == ["space_collection"] else "series"), match[1], ids[0]
        match = re.fullmatch(rf"/bangumi/play/(ss|ep)({_NUMBER})/?", path)
        if match:
            return match[1], match[2]
    elif host != "player.bilibili.com" or path != "/player.html":
        raise invalid
    if not (path.startswith("/video/") or re.fullmatch("/list/[0-9a-zA-Z_-]{1,64}/?", path)
            or host == "player.bilibili.com"):
        raise invalid
    match = re.fullmatch(rf"/video/({_VIDEO})/", urlsplit(normalize_url(url)).path)
    if match:
        return "video", match[1]
    raise invalid


def _require(ok):
    if not ok:
        raise BridgeError("SERIES_UNAVAILABLE", "分集列表暂时不可用，请确认视频可公开访问后重试")


def _limit(count):
    if count > MAX_ITEMS:
        raise BridgeError("SERIES_LIMIT", f"超过 {MAX_ITEMS} 集，请选择更短的合集")


def _row(path, title, duration):
    duration = as_pos(duration)
    return dict(url=_WEB + path, title=title, duration=duration or None)


def _archive(episode):
    # Ignore all API-supplied URLs, including cover, share and streaming URLs.
    vid = episode.get("bvid") or "av" + str(episode.get("aid"))
    _require(isinstance(vid, str) and re.fullmatch(_VIDEO, vid))
    arc = episode.get("arc") or {}
    title = safe_title(episode.get("title") or arc.get("title"), vid)
    page = episode.get("page") or {}
    number = page.get("page", 1)
    _require(type(number) is int and 1 <= number <= 999999)
    path = "/video/" + vid + "/" + ("?p=%d" % number if number > 1 else "")
    return _row(path, title, episode.get("duration") or page.get("duration") or arc.get("duration"))


def _episodes(data):
    episodes = data["episodes"]
    _require(isinstance(episodes, list))
    _limit(len(episodes))
    rows = []
    for ep in episodes:
        eid = str(ep.get("id") or ep.get("ep_id"))
        _require(re.fullmatch(_NUMBER, eid))
        label = safe_title(ep.get("share_copy") or ep.get("long_title") or ep.get("title"), "EP" + eid)
        ms = as_pos(ep.get("duration"))
        rows.append(_row("/bangumi/play/ep" + eid, label, ms / 1000 if ms else None))
    return rows


def _parts(data, vid):
    # AV and BV aliases must not create two queue entries for one episode.
    if vid.startswith("av") and data.get("aid") is not None:
        _require(str(data["aid"]) == vid[2:])
    if data.get("bvid"):
        canonical = data["bvid"]
        _require(re.fullmatch(r"BV[A-Za-z0-9]{10}", canonical))
        _require(vid.startswith("av") or vid == canonical)
        vid = canonical
    pages = data["pages"]
    _require(isinstance(pages, list) and pages)
    _limit(len(pages))
    if data.get("videos"):
        _limit(data["videos"])
        _require(data["videos"] == len(pages))
    season = data.get("ugc_season")
    if len(pages) == 1 and season and season.get("sections"):
        _limit(season.get("ep_count", 0))
        rows = []
        for section in season["sections"]:
            items = section["episodes"]
            _limit(len(rows) + len(items))
            rows.extend(_archive(item) for item in items)
        if rows:
            _require(not season.get("ep_count") or season["ep_count"] == len(rows))
            return rows
    rows = []
    for number, page in enumerate(pages, 1):
        _require(type(page.get("page")) is int and page["page"] == number)
        path = "/video/" + vid + "/" + ("?p=%d" % number if number > 1 else "")
        title = (safe_title(page.get("part"), f"P{number}") if len(pages) > 1
                 else safe_title(data.get("title"), vid))
        rows.append(_row(path, title, page.get("duration")))
    return rows


class _Lookup:
    """One worker for a bounded set of requests, no proxy, cookies or redirects."""

    def __init__(self):
        self.deadline = now() + TIMEOUT
        self.left = MAX_BYTES
        self.cancel = threading.Event()
        self.task = None
        self.waiters = 0

    def _remaining(self):
        left = self.deadline - now()
        if left <= 0 or self.cancel.is_set():
            raise TimeoutError
        return min(SOCKET_TIMEOUT, left)

    def _read(self, path, *, short=False):
        host = "b23.tv" if short else "api.bilibili.com"
        conn = HTTPSConnection(host, timeout=self._remaining())
        try:
            conn.request("HEAD" if short else "GET", path, headers={
                "User-Agent": UA, "Referer": _WEB + "/", "Accept-Encoding": "identity"})
            with conn.getresponse() as res:
                if short:
                    _require(res.status in (301, 302, 303, 307, 308))
                    return _source(res.getheader("Location"))
                _require(res.status == 200 and res.getheader("Content-Encoding", "identity") == "identity")
                body = bytearray()
                while True:
                    self._remaining()
                    chunk = res.read1(min(32768, self.left + 1))
                    if not chunk:
                        break
                    self.left -= len(chunk)
                    if self.left < 0:
                        raise BridgeError("SERIES_LIMIT", "分集数据过大，请选择更短的合集")
                    body.extend(chunk)
        finally:
            conn.close()
        doc = json.loads(body.decode("utf-8"))
        _require(type(doc.get("code")) is int and doc["code"] == 0)
        return doc.get("data") or doc.get("result")

    def _archives(self, kind, mid, sid):
        rows = []
        # Both endpoints accept 30 entries per page. Bound requests even if
        # an upstream response fails to advance or misstates its page size.
        for number in range(1, (MAX_ITEMS + 29) // 30 + 1):
            if kind == "series":
                path = f"/x/series/archives?mid={mid}&series_id={sid}&pn={number}&ps=30"
            else:
                path = (f"/x/polymer/web-space/seasons_archives_list?mid={mid}"
                        f"&season_id={sid}&page_num={number}&page_size=30")
            data = self._read(path)
            page, items = data["page"], data["archives"]
            if number == 1:
                total = page["total"]
            _require(page["total"] == total)
            _require(type(total) is int and total > 0 and isinstance(items, list) and 1 <= len(items) <= 30)
            _limit(total)
            _require(page.get("page_num", page.get("num")) == number and len(rows) + len(items) <= total)
            rows.extend(_archive(item) for item in items)
            if len(rows) == total:
                return rows
        _require(False)

    def fetch(self, source):
        try:
            if source[0] == "short":
                source = self._read(source[1], short=True)
            kind, key = source[:2]
            if kind == "video":
                query = "bvid=" + key if key.startswith("BV") else "aid=" + key[2:]
                rows = _parts(self._read("/x/web-interface/view?" + query), key)
            elif kind in ("ss", "ep"):
                query = ("season_id=" if kind == "ss" else "ep_id=") + key
                rows = _episodes(self._read("/pgc/view/web/season?" + query))
            else:
                _require(kind in ("season", "series"))
                rows = self._archives(*source)
            _require(rows and len({item["url"] for item in rows}) == len(rows))
            return rows
        except BridgeError:
            raise
        except TimeoutError:
            raise BridgeError("SERIES_TIMEOUT", "读取分集超时，请稍后重试") from None
        except Exception:
            # JSON failures, TLS, malformed fields and site messages may
            # include sensitive text. Never echo them into the desktop UI.
            raise BridgeError("SERIES_UNAVAILABLE", "暂时无法读取公开分集列表") from None


class SeriesResolver:
    """Share metadata by canonical public ID only. No persistence or room traffic."""

    def __init__(self, bridge):
        self._cache = OrderedDict()
        self._jobs = {}
        self._workers = set()
        self._closed = False

    def close(self):
        self._closed = True
        self._cache.clear()
        for job in self._jobs.values():
            job.cancel.set()
            job.task.cancel()
        self._jobs.clear()

    def _done(self, worker):
        self._workers.discard(worker)
        if not worker.cancelled():
            worker.exception()  # Also consume failures of expired or cancelled lookups.

    async def _run(self, job, worker):
        try:
            return await asyncio.wait_for(asyncio.shield(worker), TIMEOUT)
        except asyncio.TimeoutError:
            job.cancel.set()
            raise BridgeError("SERIES_TIMEOUT", "读取分集超时，请稍后重试") from None

    async def resolve(self, url):
        if self._closed:
            raise asyncio.CancelledError
        key = _source(url)
        stamp, rows = self._cache.get(key, (0, None))
        if rows is not None and now() - stamp < CACHE_SECONDS:
            self._cache.move_to_end(key)
            return [row.copy() for row in rows]
        job = self._jobs.get(key)
        if job is None:
            if len(self._workers) >= MAX_JOBS:
                raise BridgeError("SERIES_BUSY", "分集列表读取中，请稍后再试")
            job = self._jobs[key] = _Lookup()
            if key[0] == "youtube":
                from .flat_series import lookup
                worker = asyncio.create_task(lookup(key[1]))
            else:
                worker = asyncio.get_running_loop().run_in_executor(None, job.fetch, key)
            self._workers.add(worker)
            worker.add_done_callback(self._done)
            job.task = asyncio.create_task(self._run(job, worker))
            if key[0] == "youtube":
                # Native extraction is cancellable, unlike a blocking DNS request.
                job.task.add_done_callback(lambda _: worker.cancel())
        job.waiters += 1
        try:
            rows = await asyncio.shield(job.task)
            if self._closed:
                raise asyncio.CancelledError
            self._cache[key] = now(), rows
            self._cache.move_to_end(key)
            if len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
            return [row.copy() for row in rows]
        finally:
            job.waiters -= 1
            if not job.waiters:
                self._jobs.pop(key, None)
                job.cancel.set()
                job.task.cancel()
