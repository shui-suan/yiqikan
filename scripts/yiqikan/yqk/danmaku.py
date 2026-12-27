# -*- coding: utf-8 -*-
"""Bilibili danmaku: find the cid for a video part / episode, download the XML
and turn it into an ASS subtitle with non-overlapping lanes.

All functions here are blocking; call them from an executor.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import logging
import os
import re
import time
import zlib
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("yiqikan.danmaku")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
MAX_RESPONSE = 4 * 1024 * 1024
MAX_XML = 8 * 1024 * 1024
MAX_ITEMS = 30000


class DanmakuError(Exception):
    pass


def is_bilibili(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "bilibili.com" or host.endswith(".bilibili.com")


def _get(url, proxy="", timeout=12):
    import urllib.request

    handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise DanmakuError("弹幕数据过大")
        return raw


def _json(url, proxy):
    data = json.loads(_get(url, proxy).decode("utf-8", "replace"))
    if data.get("code") not in (0, None):
        raise DanmakuError("B站接口返回 %s：%s" % (data.get("code"), data.get("message")))
    return data


def resolve(url, proxy=""):
    """Return (cid, title) for a video page (BV/av + ?p=) or a bangumi episode."""
    parts = urlsplit(url)
    path = parts.path
    m = re.search(r"/video/(BV[0-9A-Za-z]{10}|av(\d+))", path, re.IGNORECASE)
    if m:
        if m.group(2):
            api = "https://api.bilibili.com/x/web-interface/view?aid=" + m.group(2)
        else:
            api = "https://api.bilibili.com/x/web-interface/view?bvid=" + m.group(1)
        data = _json(api, proxy)["data"]
        pages = data.get("pages") or []
        p = (parse_qs(parts.query).get("p") or ["1"])[0]
        idx = int(p) - 1 if p.isdigit() and int(p) >= 1 else 0
        if pages:
            page = pages[min(idx, len(pages) - 1)]
            title = data.get("title", "")
            if len(pages) > 1:
                title += "  P%d %s" % (page.get("page", idx + 1), page.get("part", ""))
            return page["cid"], title
        return data["cid"], data.get("title", "")
    m = re.search(r"/bangumi/play/(ep|ss)(\d+)", path, re.IGNORECASE)
    if m:
        kind, num = m.group(1).lower(), m.group(2)
        api = "https://api.bilibili.com/pgc/view/web/season?" + ("ep_id=" if kind == "ep" else "season_id=") + num
        result = _json(api, proxy).get("result") or {}
        eps = result.get("episodes") or []
        for sec in result.get("section") or []:
            eps = eps + (sec.get("episodes") or [])
        if not eps:
            raise DanmakuError("找不到这一集")
        ep = next((e for e in eps if str(e.get("id") or e.get("ep_id")) == num), eps[0]) if kind == "ep" else eps[0]
        title = "%s %s" % (result.get("title", ""), ep.get("share_copy") or ep.get("long_title") or ep.get("title", ""))
        return ep["cid"], title.strip()
    raise DanmakuError("不是 B 站视频地址")


def fetch_xml(cid, proxy=""):
    return _decode(_wire(cid, proxy))


def _wire(cid, proxy):
    return _get("https://comment.bilibili.com/%d.xml" % int(cid), proxy)


def _decode(raw):
    if len(raw) > MAX_RESPONSE:
        raise DanmakuError("弹幕数据过大")
    if raw.startswith(b"\xef\xbb\xbf") or raw.lstrip().startswith(b"<"):
        return raw.decode("utf-8-sig", "replace")
    for wbits in (-zlib.MAX_WBITS, 16 + zlib.MAX_WBITS, zlib.MAX_WBITS):
        try:
            decoder = zlib.decompressobj(wbits)
            xml = decoder.decompress(raw, MAX_XML + 1)
        except zlib.error:
            continue
        if len(xml) > MAX_XML:
            raise DanmakuError("弹幕解压后过大")
        if decoder.eof:
            return xml.decode("utf-8-sig", "replace")
    raise DanmakuError("弹幕数据不完整")


def parse(xml_text):
    """[(time, mode, size, color, text)] sorted by time."""
    import xml.etree.ElementTree as ET

    xml_text = _BAD_XML.sub("", xml_text)
    if (len(xml_text) > MAX_XML or xml_text.count("<") > 100000
            or "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text):
        raise DanmakuError("弹幕文档无效")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise DanmakuError("弹幕文档不完整") from exc
    out = []
    for d in root.iter("d"):
        attrs = (d.get("p") or "")[:128].split(",", 4)
        text = (d.text or "").strip()
        if len(attrs) < 4 or not text or len(text) > 512:
            continue
        try:
            t, mode, size, color = float(attrs[0]), int(attrs[1]), int(attrs[2]), int(attrs[3])
        except ValueError:
            continue
        if not (0 <= t < 100 * 3600 and 1 <= mode <= 9 and 0 <= size <= 256 and 0 <= color <= 0xffffff):
            continue
        out.append((t, mode, size, color, text))
        if len(out) >= MAX_ITEMS:
            break
    out.sort(key=lambda x: x[0])
    return out


def _ass_time(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def _escape(text):
    text = text.replace("\\", "\\⁠").replace("{", "\\{")
    return re.sub(r"[\r\n]+", " ", text)


def _width(text, size):
    w = 0.0
    for ch in text:
        w += size if ord(ch) > 0x2E80 else size * 0.56
    return w


def to_ass(items, width=1920, height=1080, font="Microsoft YaHei", size=46, duration=9.0,
           area=0.75, opacity=0.85, fixed_duration=4.5, gap=20):
    alpha = "%02X" % int(round(255 * (1 - max(0.1, min(1.0, opacity)))))
    lane_h = size * 1.2
    n_lanes = max(1, int(height * area // lane_h))
    scroll = [None] * n_lanes      # (start, width, speed, reverse)
    fixed = [0.0] * n_lanes        # top and bottom use the same permitted area
    lines = []
    kept = dropped = 0
    for t, mode, fsize, color, text in items:
        esc = _escape(text)
        col = "" if color == 0xFFFFFF else "\\c&H%02X%02X%02X&" % (color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF)
        fs = size if fsize >= 25 or fsize == 0 else int(size * 0.8)
        if mode in (1, 2, 3, 6):
            w = _width(text, fs)
            speed = (width + w) / duration
            lane = None
            for i, prev in enumerate(scroll):
                if fixed[i] > t:
                    continue
                if prev is None:
                    lane = i
                    break
                ps, pw, pv, reverse = prev
                if reverse != (mode == 6) and t < ps + duration:
                    continue
                tail_in = t >= ps + (pw + gap) / pv            # previous one fully on screen
                no_catch = t >= ps + duration - width / speed   # we never catch its tail
                if tail_in and no_catch:
                    lane = i
                    break
            if lane is None:
                dropped += 1
                continue
            scroll[lane] = (t, w, speed, mode == 6)
            y = int(lane * lane_h)
            x1, x2 = (width, -int(w)) if mode != 6 else (-int(w), width)
            lines.append("Dialogue: 0,%s,%s,D,,0,0,0,,{\\an7\\move(%d,%d,%d,%d)%s\\fs%d}%s"
                         % (_ass_time(t), _ass_time(t + duration), x1, y, x2, y, col, fs, esc))
        elif mode in (4, 5):
            order = range(n_lanes) if mode == 5 else reversed(range(n_lanes))
            lane = next((i for i in order if t >= fixed[i] and
                         (scroll[i] is None or t >= scroll[i][0] + duration)), None)
            if lane is None:
                dropped += 1
                continue
            fixed[lane] = t + fixed_duration
            if mode == 5:
                pos = "\\an8\\pos(%d,%d)" % (width // 2, int(lane * lane_h))
            else:
                pos = "\\an2\\pos(%d,%d)" % (width // 2, min(height, int((lane + 1) * lane_h)))
            lines.append("Dialogue: 0,%s,%s,D,,0,0,0,,{%s%s\\fs%d}%s"
                         % (_ass_time(t), _ass_time(t + fixed_duration), pos, col, fs, esc))
        else:
            continue        # advanced / code danmaku are skipped
        kept += 1
    header = (
        "[Script Info]\nTitle: Bilibili danmaku (yiqikan)\nScriptType: v4.00+\nWrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\nPlayResX: %d\nPlayResY: %d\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: D,%s,%d,&H%sFFFFFF,&H%sFFFFFF,&H%s000000,&H00000000,-1,0,0,0,100,100,0,0,1,1.6,0,7,0,0,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    ) % (width, height, font, size, alpha, alpha, alpha)
    return header + "\n".join(lines) + "\n", kept, dropped


class SessionSource:
    """One active video. Used serially in the plugin's worker, never persisted."""
    def __init__(self):
        self.key = self.info = self.parsed = self.compressed = None
        self.expires = 0

    def lookup(self, url, proxy):
        key = hashlib.sha256(url.encode("utf-8")).digest()
        if self.key != key or time.monotonic() >= self.expires:
            self.info = resolve(url, proxy)
            self.key = key
            self.expires = time.monotonic() + 3600
            self.parsed = self.compressed = None
        return self.info

    def items(self, cid, proxy):
        if self.parsed is not None:
            return self.parsed
        raw = self.compressed or _wire(cid, proxy)
        items = parse(_decode(raw))
        if len(items) <= 5000 and sum(len(x[4]) for x in items) <= 250000:
            self.parsed = items
        else:
            self.compressed = raw
        return items


def build(url, cache_dir, proxy="", source=None, **ass_opts):
    """Download + convert; returns (path, title, kept, dropped). Cached for an hour."""
    cid, title = source.lookup(url, proxy) if source else resolve(url, proxy)
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha256(b"v2:" + json.dumps(ass_opts, sort_keys=True).encode()).hexdigest()[:16] if ass_opts else ""
    path = os.path.join(cache_dir, "%d%s.ass" % (int(cid), "-" + key if key else ""))
    if os.path.isfile(path) and time.time() - os.path.getmtime(path) < 3600:
        return path, title, None, None
    items = source.items(cid, proxy) if source else parse(fetch_xml(cid, proxy))
    text, kept, dropped = to_ass(items, **ass_opts)
    tmp = tempfile.NamedTemporaryFile(mode="w", dir=cache_dir, suffix=".tmp", delete=False,
                                      encoding="utf-8-sig")
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, path)
    except OSError:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    return path, title, kept, dropped


def clean_cache(cache_dir, max_age=86400):
    try:
        for fn in os.listdir(cache_dir):
            p = os.path.join(cache_dir, fn)
            if fn.endswith((".ass", ".tmp")) and time.time() - os.path.getmtime(p) > max_age:
                os.remove(p)
    except OSError:
        pass
