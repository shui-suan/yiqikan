"""播控和顶栏压住画面边缘时，把字幕往里挪开，收起后放回原位。

位置只用 mpv 的 sub-pos，普通字幕、ASS 和图形字幕都认。写进当前影片自己的选项，换片由 mpv 还原。
字幕样式预设也要写 sub-pos，所以它读写位置都经过这里：它管字幕原来该在哪，这里只管让开多少。
"""
from __future__ import annotations

import asyncio
import math

from .common import BridgeError, as_number
from .mpvipc import MpvError

NAMES = {"sub-pos": ("sub", ""),                # 下面那条，双字幕时放在上面的那条。后面是查它的轨道和选项用的名字
         "secondary-sub-pos": ("sub2", "secondary-")}
FRAMED = {"ass", "ssa", "hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}      # 按影片画面排的，不进黑边
MEMORY = "user-data/yiqikan-subtitle-room"      # 桥接中途重开时，凭它认出哪些位置是我们挪过的
MOST = .6                                       # 盖住的比例最多认这么多
AWAY, BACK, STEP = .14, .19, .016               # 让开快一点，放回去和播控一起收


def _same(a, b):
    return math.isclose(a, b, abs_tol=.01)


def _in_picture(covered, view, below):
    """盖住窗口的百分之几，换成盖住影片画面的百分之几。先被黑边挡掉的不算。"""
    height, above, under = [as_number(view.get(k)) or 0 for k in ("h", "mt", "mb")] if isinstance(view, dict) else (0, 0, 0)
    film = height - above - under
    if height <= 0 or film <= 0:
        return covered
    return max(0, covered / 100 * height - (under if below else above)) / film * 100


class SubtitleRoom:
    def __init__(self, bridge):
        self.b = bridge
        self.top = self.bottom = 0.             # 上下各被盖住百分之几
        self.low, self.high = 0., 100.          # 字的下沿：放在顶上的至少到这儿，放在底下的最多到这儿
        self.entry = None
        self.held = {}                          # 属性 -> [原来的位置, 最后写进去的位置]
        self._goal = {}                         # 正在挪的：属性 -> (原来的位置, 终点)
        self._task = None
        self._note = None

    async def command(self, params):
        top, bottom = as_number(params.get("top")), as_number(params.get("bottom"))
        if (params.keys() - {"smooth"} != {"top", "bottom"} or type(params.get("smooth", False)) is not bool
                or top is None or bottom is None or not (0 <= top <= MOST and 0 <= bottom <= MOST)):
            raise BridgeError("BAD_REQUEST", "请检查播放工具参数")
        self.top, self.bottom = round(top * 100, 1), round(bottom * 100, 1)
        await self.refresh(params.get("smooth", False))
        return {}

    def aim(self, base):
        """原来在 base 的字幕现在该放哪儿。没被盖住的不动。"""
        if base > 50:
            return max(50., min(base, self.high)) if self.bottom else base
        return min(50., max(base, self.low)) if self.top else base

    def base(self, name, actual):
        """读到的位置如果是我们挪出来的，还原成原来的。别人后来改过的照他的算。"""
        pair = self.held.get(name) if self.entry == self.b.entry else None
        return pair[0] if pair and _same(actual, pair[1]) else actual

    def keep(self, name, base, value):
        """预设刚把位置写成 value，它原本要的是 base。"""
        if self.entry != self.b.entry:
            self._forget()
        self.held[name] = [base, value]
        self._tidy()

    def settle(self):
        """马上停到终点。预设读写位置之前先叫一声，免得读到半路上的数。"""
        self._stop()
        if self.entry != self.b.entry:
            self._forget()
            return
        for name, (base, goal) in self._goal.items():
            self._write(name, base, goal)
        self._goal = {}
        self._tidy()

    async def refresh(self, smooth=False):
        """按现在盖住的多少重新摆。换片以后也来一次，新影片的位置是没挪过的。"""
        self._stop()                            # 从停下的地方接着走
        self._goal = {}
        if type(self.b.entry) is not int:
            return
        if self.entry != self.b.entry:
            self._forget()
        if not (self.top or self.bottom or self.held):
            return
        start = {}
        for name in NAMES:
            actual = as_number(await self._read(name))
            if actual is None:                  # 旧播放器没有这一项
                continue
            base = self.base(name, actual)
            if self.bottom if base > 50 else self.top:
                await self._measure(name, base > 50)
            goal = self.aim(base)
            if _same(actual, goal):
                self.held[name] = [base, actual]
            else:
                start[name], self._goal[name] = actual, (base, goal)
        self._tidy()
        if smooth and self._goal:
            self._task = asyncio.ensure_future(self._glide(start))
        else:
            self.settle()

    async def _read(self, name):
        try:
            return await self.b.mpv.command("get_property", name, timeout=.5)
        except MpvError:
            return None

    async def _measure(self, name, below):
        """这条字幕要让到哪儿。普通字幕按整个窗口排，ASS 和图形字幕按影片画面排，黑边已经够宽就不用让。"""
        track, prefix = NAMES[name]
        codec, style, view = [await self._read(k) for k in (
            "current-tracks/%s/codec" % track, prefix + "sub-ass-override", "osd-dimensions")]
        covered = self.bottom if below else self.top
        if codec in FRAMED and not (codec in ("ass", "ssa") and style in ("force", "strip")):
            covered = _in_picture(covered, view, below)
        if below:
            self.high = round(100 - covered, 1) if covered else 150.
            return
        if not covered:
            self.low = 0.
            return
        # 位置说的是字的下沿。放在顶上的字幕，让开顶栏以后还要让出自己的高度
        said, size, margin = [await self._read(k) for k in (prefix + "sub-text", "sub-font-size", "sub-margin-y")]
        lines = min(3, said.count("\n") + 1) if isinstance(said, str) and said.strip() else 2
        letters = lines * (as_number(size) or 38) * 1.25 / 7.2          # 字号按 720 高的画面算
        self.low = round((covered + letters) / (1 - min(200, as_number(margin) or 0) / 720), 1)

    async def adopt(self):
        """桥接重开而播放器还在放：上一次挪开的先放回去，再等页面说现在盖住多少。"""
        note = await self.b.mpv.get(MEMORY)
        bases = note.get("base") if isinstance(note, dict) and note.get("entry") == self.b.entry else None
        if not isinstance(bases, dict):
            return
        self.entry = self.b.entry
        for name in NAMES:
            base, actual = as_number(bases.get(name)), as_number(await self.b.mpv.get(name))
            if base is not None and 0 <= base <= 150 and actual is not None:
                self.held[name] = [base, actual]
        await self.refresh()

    async def _glide(self, start):
        loop = asyncio.get_running_loop()
        began, back = loop.time(), all(_same(base, goal) for base, goal in self._goal.values())
        while True:
            k = min(1., (loop.time() - began) / (BACK if back else AWAY))
            ease = 1 - (1 - k) ** 3
            for name, (base, goal) in self._goal.items():
                self._write(name, base, goal if k == 1 else round(start[name] + (goal - start[name]) * ease, 2))
            if k == 1:
                break
            await asyncio.sleep(STEP)
        self._task, self._goal = None, {}
        self._tidy()

    def _write(self, name, base, value):
        self.held[name] = [base, value]
        self.b.mpv.send_nowait("set_property", "file-local-options/" + name, value)

    def _stop(self):
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def _forget(self):
        self.entry, self.held, self._goal = self.b.entry, {}, {}

    def _tidy(self):
        """回到原位的不再记着。还挪着的，把原来的位置在播放器里留一份。"""
        self.held = {k: v for k, v in self.held.items() if k in self._goal or not _same(*v)}
        bases = {k: v[0] for k, v in self.held.items()}
        bases.update((k, base) for k, (base, _) in self._goal.items())
        note = {"entry": self.entry, "base": bases} if bases else {}
        if note != (self._note or {}):
            self._note = note
            self.b.mpv.send_nowait("set_property", MEMORY, note)
