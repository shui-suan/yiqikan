"""One local viewing session. Only a confirmed player position advances it.

Media positions are local seconds. All event times, including replies, stay on
the author's timeline: local = ticket + offset. No room or player writes here.
"""
from bisect import bisect_right
from decimal import Decimal

from .replay_format import MAX_SECONDS, ReplayError, build, dumps, loads


LANDING_MS = 250
GAP_MS = 5000


def _offset_ms(value):
    if type(value) not in (int, float) or not -600 <= value <= 600:
        raise ReplayError("票根偏移须在正负 600 秒内")
    return round(value * 1000)


def _position_ms(value):
    if type(value) not in (int, float) or not 0 <= value <= 10_000_000:
        raise ReplayError("播放进度不可用")
    # Floor instead of rounding up to a reveal. The decimal spelling keeps
    # millisecond boundaries like 1.001 from becoming 1000.999999… ms.
    return int(Decimal(str(value)) * 1000)


def _unlock(item):
    return round(item.get("unlock_at", item.get("reveal_at", item["at"])) * 1000)


class Replay:
    def __init__(self, doc, offset=0):
        self._offset = _offset_ms(offset)
        self._events = loads(dumps(doc))["events"]
        self._quizzes = {}
        self._choices = {}
        self._unrecorded = set()
        self._replies = []
        self._now = self._watermark = None
        self.landed = False
        schedule = []
        for key, item in enumerate(self._events, 1):
            if item["kind"] == "quiz":
                opens, closes = round(item["at"] * 1000), _unlock(item)
                self._quizzes[key] = (opens, closes)
                schedule.append((opens, key, "quiz"))
                schedule.append((closes, key, "reveal"))
            else:
                schedule.append((_unlock(item), key, item["kind"]))
        self._schedule = sorted(schedule)
        self._times = [t for t, _, _ in self._schedule]
        # Only the time a cue first appears: no early timestamp for a
        # delayed comment, no second marker for a quiz's answer.
        self._markers = sorted({t / 1000 for t, _, kind in schedule if kind != "reveal"})

    def _active(self, key):
        if self._now is None or key not in self._quizzes:
            return False
        opens, closes = self._quizzes[key]
        return opens <= self._now and self._watermark < closes

    def _question(self, key, reveal=False):
        item = self._events[key - 1]
        # Explicitly project public fields. A new field in a future ticket
        # format must never become visible to the viewer by default.
        row = dict(kind="quiz", id=key, at=item["at"], text=item["text"],
                   options=list(item["options"]), reveal_at=item["reveal_at"],
                   choice=self._choices.get(key))
        if reveal:
            row.update(kind="reveal", answer=item["answer"])
        return row

    def state(self):
        """Safe to send to a second window or a newly connected page."""
        return dict(offset=self._offset / 1000, count=len(self._events),
                    reactions=len(self._replies), markers=self._markers.copy(),
                    quizzes=[self._question(k) for k in self._quizzes if self._active(k)])

    def set_offset(self, offset, pos):
        value = _offset_ms(offset)
        point = _position_ms(pos)
        changed = value != self._offset
        self._offset = value
        return self._advance(point - value, changed)

    def tick(self, pos, *, seek=False):
        return self._advance(_position_ms(pos) - self._offset, seek)

    def _advance(self, point, seek):
        self.landed = False
        previous = self._watermark
        rewind = previous is not None and point < previous and (seek or previous - point > LANDING_MS)
        if previous is not None and point <= previous and not rewind:
            # Keep the exact position for anti-spoiler checks, but tolerate
            # small decoder clock corrections without replaying the same cue.
            self._now = point
            return []

        # A normal one-second poll at up to 4x can cross several cues.
        # After attaching, a seek or a long gap, only land on nearby cues
        # and any question that is still open. Never dump the missed history.
        self.landed = previous is None or seek or rewind or point - previous > GAP_MS
        start = point - LANDING_MS - 1 if self.landed else previous
        if previous is not None and not rewind:
            start = max(previous, start)
        elif rewind and previous - point <= LANDING_MS:
            # Tiny manual nudges can rearm a cue by crossing back before it.
            # Do not replay the same landing band on every adjustment.
            start = point
        out = []
        if self.landed:
            for key, (opens, closes) in self._quizzes.items():
                if opens <= start and point < closes and not self._active(key):
                    out.append(self._question(key))
        self._now = self._watermark = point
        lo, hi = bisect_right(self._times, start), bisect_right(self._times, point)
        for _, key, kind in self._schedule[lo:hi]:
            if kind == "quiz":
                if self._active(key):
                    out.append(self._question(key))
            elif kind == "reveal":
                out.append(self._question(key, reveal=True))
            else:
                out.append(dict(self._events[key - 1], id=key))
        return out

    def _record(self, item):
        if self._now is None or not 0 <= self._now <= MAX_SECONDS * 1000:
            raise ReplayError("当前播放位置超出票根范围")
        item["at"] = self._now / 1000
        clean = build([item])["events"][0]
        # Reserve space for the entire track even if it is still locked.
        # Rejected input cannot invalidate previously recorded replies.
        build([*self._events, *self._replies, clean])
        self._replies.append(clean)
        return clean.copy()

    def answer(self, id, choice):
        if type(id) is not int or not self._active(id):
            raise ReplayError("此题尚未开始或已结束")
        item = self._events[id - 1]
        if type(choice) is not int or not 0 <= choice < len(item["options"]):
            raise ReplayError("请选择有效选项")
        if id in self._choices:
            if choice != self._choices[id]:
                raise ReplayError("此题已经作答")
        else:
            text = f"我选了 {chr(65 + choice)} · {item['options'][choice]}"
            # Voting is independent of the space left for a reply note.
            # Retain its status for a second window or a retried request.
            try:
                self._record(dict(kind="note", text=text, unlock_at=item["reveal_at"]))
            except ReplayError:
                self._unrecorded.add(id)
            self._choices[id] = choice
        if id in self._unrecorded:
            return dict(id=id, choice=choice, recorded=False)
        return dict(id=id, choice=choice)

    def react(self, text, *, highlight=False):
        if type(highlight) is not bool:
            raise ReplayError("高能标记格式不正确")
        return self._record(dict(kind="highlight" if highlight else "note", text=text))

    def receipt(self):
        """Never carry unseen answers or future reactions across an export."""
        visible = [item for item in (*self._events, *self._replies)
                   if self._now is not None and _unlock(item) <= self._now]
        if not visible:
            raise ReplayError("当前进度还没有可导出的事件")
        return build(visible)
