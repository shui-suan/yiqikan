# -*- coding: utf-8 -*-
"""Danmaku: cid lookup (with fake API answers), XML parsing, ASS layout."""
import json
import os
import re
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import check, PASSED  # noqa: E402
from yqk import danmaku  # noqa: E402

VIEW = {"code": 0, "data": {"title": "合集标题", "cid": 111,
                            "pages": [{"cid": 111, "page": 1, "part": "第一集"},
                                      {"cid": 222, "page": 2, "part": "第二集"},
                                      {"cid": 333, "page": 3, "part": "第三集"}]}}
SEASON = {"code": 0, "result": {"title": "某番", "episodes": [
    {"id": 1001, "cid": 9001, "share_copy": "第1话"}, {"id": 1002, "cid": 9002, "share_copy": "第2话"}]}}
XML = """<?xml version="1.0" encoding="UTF-8"?><i><chatserver>chat.bilibili.com</chatserver>
<d p="1.0,1,25,16777215,0,0,0,0">第一条&amp;转义</d>
<d p="1.1,1,25,16777215,0,0,0,0">第二条{\\b1}</d>
<d p="1.2,1,25,16711680,0,0,0,0">红色的长长长长长长长长长长长长长长弹幕</d>
<d p="2.0,5,25,16777215,0,0,0,0">顶部</d>
<d p="2.0,4,25,65280,0,0,0,0">底部绿色</d>
<d p="3.0,7,25,16777215,0,0,0,0">[高级弹幕跳过]</d>
<d p="0.5,1,25,16777215,0,0,0,0">最早\x01的一条</d>
</i>"""
calls = []


def fake_get(url, proxy="", timeout=12):
    calls.append(url)
    if "web-interface/view" in url:
        return json.dumps(VIEW).encode()
    if "pgc/view/web/season" in url:
        return json.dumps(SEASON).encode()
    if "comment.bilibili.com" in url:
        c = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
        return c.compress(XML.encode()) + c.flush()
    raise AssertionError(url)


def lanes_ok(ass, width=1920, duration=9.0):
    """Simulate every scrolling line and make sure none overlap in a lane."""
    rows = {}
    for m in re.finditer(r"Dialogue: 0,(\d+):(\d+):([\d.]+),[^,]+,D,,0,0,0,,\{\\an7\\move\((-?\d+),(\d+),(-?\d+),\d+\)", ass):
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        x1, y, x2 = int(m.group(4)), int(m.group(5)), int(m.group(6))
        w = -x2
        rows.setdefault(y, []).append((t, w, (width + w) / duration))
    for y, items in rows.items():
        items.sort()
        for (t1, w1, v1), (t2, w2, v2) in zip(items, items[1:]):
            for k in range(0, 91):
                T = t2 + (t1 + duration - t2) * k / 90.0
                if T < t2 or T > t1 + duration:
                    continue
                tail1 = width - v1 * (T - t1) + w1
                head2 = width - v2 * (T - t2)
                if head2 < tail1 - 1:
                    return False
    return True


def main():
    danmaku._get = fake_get
    check(danmaku.resolve("https://www.bilibili.com/video/BV17Ky6zqETA/?p=3")[0] == 333, "BV + p=3 -> cid of part 3")
    cid, title = danmaku.resolve("https://www.bilibili.com/video/BV17Ky6zqETA/")
    check(cid == 111 and "P1" in title, "BV without p -> part 1 (%s)" % title)
    check(danmaku.resolve("https://www.bilibili.com/video/BV17Ky6zqETA/?p=99")[0] == 333, "p beyond the end -> last part")
    check(danmaku.resolve("https://www.bilibili.com/video/av170001?p=2")[0] == 222 and "aid=170001" in calls[-1],
          "av id supported")
    check(danmaku.resolve("https://www.bilibili.com/bangumi/play/ep1002")[0] == 9002, "bangumi episode -> its cid")
    check(danmaku.resolve("https://www.bilibili.com/bangumi/play/ss555")[0] == 9001, "bangumi season -> first episode")
    try:
        danmaku.resolve("https://www.youtube.com/watch?v=x")
        check(False, "non-bilibili rejected")
    except danmaku.DanmakuError:
        check(True, "non-bilibili rejected")

    items = danmaku.parse(danmaku.fetch_xml(333))
    check(len(items) == 7 and items[0][4] == "最早的一条", "deflated XML parsed, control chars dropped, sorted by time")
    check(any(t == "第一条&转义" for *_, t in items), "XML entities decoded")
    ass, kept, dropped = danmaku.to_ass(items)
    check(kept == 6 and dropped == 0, "advanced danmaku skipped, others kept (%d/%d)" % (kept, dropped))
    check("第二条\\{\\\u2060b1}" in ass and "{\\b1}" not in ass.split("[Events]")[1], "ASS tags inside danmaku text neutralised")
    check("\\c&H0000FF&" in ass, "red colour converted to ASS BGR")
    check("\\an8\\pos(960," in ass and "\\an2\\pos(960," in ass, "top and bottom danmaku positioned")

    # dense burst: lanes must never overlap, extra ones get dropped
    burst = [(i * 0.05, 1, 25, 0xFFFFFF, "弹幕" * (1 + i % 7)) for i in range(400)]
    ass, kept, dropped = danmaku.to_ass(burst)
    check(lanes_ok(ass), "no overlapping danmaku in any lane (kept %d, dropped %d)" % (kept, dropped))
    check(dropped > 0 and kept > 50, "too dense -> some dropped instead of overlapping")

    tmp = tempfile.mkdtemp()
    path, title, kept, _ = danmaku.build("https://www.bilibili.com/video/BV17Ky6zqETA/?p=2", tmp)
    check(os.path.basename(path) == "222.ass" and open(path, encoding="utf-8-sig").read().startswith("[Script Info]"),
          "build() writes <cid>.ass")
    n = len(calls)
    danmaku.build("https://www.bilibili.com/video/BV17Ky6zqETA/?p=2", tmp)
    check(not any("comment.bilibili.com" in u for u in calls[n:]), "second build uses the cache")
    custom, _, _, _ = danmaku.build("https://www.bilibili.com/video/BV17Ky6zqETA/?p=2", tmp,
                                    size=32, opacity=0.6)
    with open(custom, encoding="utf-8-sig") as f:
        text = f.read()
    check(custom != path and ",32,&H66FFFFFF" in text, "style changes invalidate rendered ASS")
    print("\nALL %d DANMAKU CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    main()
