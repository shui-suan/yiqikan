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
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("yiqikan.danmaku")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


class DanmakuError(Exception):
    pass


def is_bilibili(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "bilibili.com" or host.endswith(".bilibili.com")


def _get(url, proxy="", timeout=12):
    handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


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
    raw = _get("https://comment.bilibili.com/%d.xml" % int(cid), proxy)
    for wbits in (-zlib.MAX_WBITS, 16 + zlib.MAX_WBITS, zlib.MAX_WBITS):
        try:
            raw = zlib.decompress(raw, wbits)
            break
        except zlib.error:
            continue
    return raw.decode("utf-8", "replace")


def parse(xml_text):
    """[(time, mode, size, color, text)] sorted by time."""
    root = ET.fromstring(_BAD_XML.sub("", xml_text))
    out = []
    for d in root.iter("d"):
        attrs = (d.get("p") or "").split(",")
        text = (d.text or "").strip()
        if len(attrs) < 4 or not text:
            continue
        try:
            out.append((float(attrs[0]), int(attrs[1]), int(attrs[2]), int(attrs[3]), text))
        except ValueError:
            continue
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
    scroll = [None] * n_lanes      # (start, width, speed)
    top = [0.0] * n_lanes          # busy-until for top-fixed lanes
    bottom = [0.0] * n_lanes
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
                if prev is None:
                    lane = i
                    break
                ps, pw, pv = prev
                tail_in = t >= ps + (pw + gap) / pv            # previous one fully on screen
                no_catch = t >= ps + duration - width / speed   # we never catch its tail
                if tail_in and no_catch:
                    lane = i
                    break
            if lane is None:
                dropped += 1
                continue
            scroll[lane] = (t, w, speed)
            y = int(lane * lane_h)
            x1, x2 = (width, -int(w)) if mode != 6 else (-int(w), width)
            lines.append("Dialogue: 0,%s,%s,D,,0,0,0,,{\\an7\\move(%d,%d,%d,%d)%s\\fs%d}%s"
                         % (_ass_time(t), _ass_time(t + duration), x1, y, x2, y, col, fs, esc))
        elif mode in (4, 5):
            busy = bottom if mode == 4 else top
            lane = next((i for i, until in enumerate(busy) if t >= until), None)
            if lane is None:
                dropped += 1
                continue
            busy[lane] = t + fixed_duration
            if mode == 5:
                pos = "\\an8\\pos(%d,%d)" % (width // 2, int(lane * lane_h))
            else:
                pos = "\\an2\\pos(%d,%d)" % (width // 2, int(height - lane * lane_h - 10))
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


def build(url, cache_dir, proxy="", **ass_opts):
    """Download + convert; returns (path, title, kept, dropped). Cached for an hour."""
    cid, title = resolve(url, proxy)
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha256(json.dumps(ass_opts, sort_keys=True).encode()).hexdigest()[:16] if ass_opts else ""
    path = os.path.join(cache_dir, "%d%s.ass" % (int(cid), "-" + key if key else ""))
    if os.path.isfile(path) and time.time() - os.path.getmtime(path) < 3600:
        return path, title, None, None
    items = parse(fetch_xml(cid, proxy))
    text, kept, dropped = to_ass(items, **ass_opts)
    with tempfile.NamedTemporaryFile(mode="w", dir=cache_dir, suffix=".tmp", delete=False,
                                     encoding="utf-8-sig") as f:
        f.write(text)
    os.replace(f.name, path)
    return path, title, kept, dropped


def clean_cache(cache_dir, max_age=86400):
    try:
        for fn in os.listdir(cache_dir):
            p = os.path.join(cache_dir, fn)
            if fn.endswith((".ass", ".tmp")) and time.time() - os.path.getmtime(p) > max_age:
                os.remove(p)
    except OSError:
        pass
