"""Deterministic player-independent clock tests. No media or network access."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.replay import Replay
from yqk.replay_format import MAX_BYTES, MAX_EVENTS, ReplayError, build, dumps, loads


def question(start=1, end=3):
    return dict(kind="quiz", text="谁先到？", options=["白猫", "黑猫", "同时到达"],
                at=start, answer=1, reveal_at=end)


def cue(at, text="进度", kind="note", **extra):
    return dict(kind=kind, at=at, text=text, **extra)


def kinds(rows):
    return [r["kind"] for r in rows]


class Clock(unittest.TestCase):
    def test_initial_state_and_early_export(self):
        clock = Replay(build([question(), cue(2, "秘密", unlock_at=6)]))
        self.assertEqual(clock.state(), dict(offset=0, count=2, reactions=0, quizzes=[], markers=[1, 6]))
        self.assertNotIn("秘密", str(clock.state()))
        for action in (clock.receipt, lambda: clock.react("你好"), lambda: clock.answer(1, 0)):
            with self.assertRaises(ReplayError):
                action()
        clock.tick(.999)
        self.assertEqual(clock.state()["quizzes"], [])
        with self.assertRaises(ReplayError):
            clock.answer(1, 1)
        self.assertEqual(clock.state()["reactions"], 0)

    def test_markers_are_in_ticket_seconds_without_spoilers(self):
        clock = Replay(build([cue(1, "秘密", unlock_at=6.5), question(2, 5), cue(2, kind="highlight")]))
        markers = clock.state()["markers"]
        self.assertEqual(markers, [2, 6.5])
        markers.clear()
        clock.set_offset(1.5, 1)
        self.assertEqual(clock.state()["markers"], [2, 6.5])
        self.assertNotIn("秘密", str(clock.state()))
        self.assertNotIn("answer", str(clock.state()))

    def test_spoiler_boundary_and_two_windows(self):
        doc = build([question(1, 3.001), cue(1.2, "秘密", unlock_at=4)])
        clock = Replay(doc)
        # Neither a caller's mutable document nor a second page's copy of
        # the options can be used to mutate the other page or the receipt.
        doc["events"][0]["options"][0] = "被改动"
        row, = clock.tick(1)
        self.assertEqual(row["options"][0], "白猫")
        self.assertNotIn("answer", row)
        self.assertNotIn("秘密", str(row))
        self.assertIsNone(row["choice"])
        row["options"][0] = "被改动"
        late, = clock.state()["quizzes"]
        self.assertEqual(late["options"][0], "白猫")
        clock.tick(1.123)
        self.assertEqual(clock.answer(late["id"], 2), {"id": 1, "choice": 2})
        self.assertEqual(clock.answer(1, 2), {"id": 1, "choice": 2})
        with self.assertRaises(ReplayError):
            clock.answer(1, 1)
        self.assertEqual(clock.state()["reactions"], 1)
        self.assertEqual(clock.state()["quizzes"][0]["choice"], 2)
        self.assertNotIn("answer", str(clock.state()))
        self.assertEqual(clock.tick(3.000999), [])
        with self.assertRaises(ReplayError):
            clock.receipt()
        reveal, = clock.tick(3.001)
        self.assertEqual((reveal["kind"], reveal["answer"], reveal["choice"]), ("reveal", 1, 2))
        self.assertEqual(clock.state()["quizzes"], [])
        with self.assertRaises(ReplayError):
            clock.answer(1, 0)
        receipt = clock.receipt()
        self.assertNotIn("秘密", dumps(receipt))
        self.assertEqual(receipt["events"][1]["at"], 1.123)
        self.assertEqual(receipt["events"][1]["unlock_at"], 3.001)
        self.assertIn("同时到达", receipt["events"][1]["text"])
        self.assertEqual(clock.tick(3.99999), [])
        self.assertEqual(clock.tick(4), [dict(id=2, **doc["events"][1])])
        self.assertEqual(clock.tick(4), [])
        self.assertIn("秘密", dumps(clock.receipt()))
        # Rewinding relocks the receipt and the quiz, but keeps one's choice.
        quiz, = clock.tick(2, seek=True)
        self.assertEqual(quiz["choice"], 2)
        self.assertNotIn("answer", quiz)
        with self.assertRaises(ReplayError):
            clock.receipt()
        self.assertEqual(kinds(clock.tick(4)), ["reveal", "note"])
        clock.tick(5)
        self.assertEqual(clock.state()["reactions"], 1)

    def test_selection_types_and_scope(self):
        clock = Replay(build([question(), cue(1.1)]))
        clock.tick(2)
        for key, value in ((True, 1), ("1", 1), (1.0, 0), (2, 1), (0, 1),
                           (1, False), (1, "1"), (1, -1), (1, 3), (1, 1.0)):
            with self.subTest(key=key, value=value), self.assertRaises(ReplayError):
                clock.answer(key, value)
        self.assertIsNone(clock.state()["quizzes"][0]["choice"])
        self.assertEqual(clock.state()["reactions"], 0)

    def test_cues_in_due_order_and_pause_is_advisory(self):
        clock = Replay(build([cue(.5, "后", unlock_at=2.1), cue(2, "普通"),
                              cue(2, "惊喜", "highlight"), cue(2, "歇一歇", "pause_prompt")]))
        clock.tick(0)
        self.assertEqual(clock.tick(.5), [])
        rows = clock.tick(2.2)
        self.assertEqual(kinds(rows), ["note", "highlight", "pause_prompt", "note"])
        self.assertEqual([r["id"] for r in rows], [2, 3, 4, 1])
        self.assertNotIn("command", str(rows))
        for point in (2.2, 2.2, 2.18, 2.21, 2.22, 2.22):
            self.assertEqual(clock.tick(point), [])
        self.assertEqual(clock.tick(1.95, seek=True), [])
        self.assertEqual(clock.tick(2.25), rows)

    def test_skip_and_restore_active_quizzes(self):
        doc = build([cue(0), cue(1), question(1.5, 2), cue(3), question(4, 19),
                     question(5, 11), cue(9.9, "落点"), cue(12)])
        clock = Replay(doc)
        clock.tick(0)
        rows = clock.tick(10, seek=True)
        self.assertEqual([r["id"] for r in rows], [5, 6, 7])
        self.assertEqual(len(clock.state()["quizzes"]), 2)
        self.assertNotIn("answer", str(rows))
        self.assertEqual(clock.tick(10, seek=True), [])
        self.assertEqual(clock.tick(10.001, seek=True), [])
        self.assertEqual(kinds(clock.tick(11.001)), ["reveal"])
        self.assertEqual([q["id"] for q in clock.state()["quizzes"]], [5])
        self.assertEqual(clock.tick(28), [])  # gap without a native seek signal
        self.assertEqual(clock.state()["quizzes"], [])
        self.assertEqual(kinds(clock.tick(10)), ["quiz", "quiz", "note"])
        # If both edges fell between slow polls, do not solicit a late answer.
        clock.tick(0, seek=True)
        self.assertEqual(kinds(clock.tick(2)), ["note", "reveal"])

    def test_small_calibrations_do_not_repeat_landing_band(self):
        clock = Replay(build([cue(1), question(1, 2)]))
        self.assertEqual(kinds(clock.tick(1.2)), ["note", "quiz"])
        self.assertEqual(clock.set_offset(.1, 1.2), [])
        self.assertEqual(clock.set_offset(.2, 1.2), [])
        self.assertEqual(clock.tick(1.19, seek=True), [])
        self.assertEqual(clock.state()["quizzes"], [])
        self.assertEqual(kinds(clock.tick(1.2)), ["note", "quiz"])
        self.assertEqual(kinds(clock.tick(2.2)), ["reveal"])
        self.assertEqual(kinds(clock.tick(2.199, seek=True)), ["quiz"])
        self.assertNotIn("answer", str(clock.state()))

    def test_all_simultaneous_quizzes_are_visible_only_in_their_intervals(self):
        clock = Replay(build([question(1, 3)] * 4 + [question(3, 4)]))
        self.assertEqual(kinds(clock.tick(2)), ["quiz"] * 4)
        active = clock.state()["quizzes"]
        self.assertEqual([q["id"] for q in active], [1, 2, 3, 4])
        self.assertNotIn("answer", str(active))
        clock.answer(4, 2)
        rows = clock.tick(3)
        self.assertEqual(kinds(rows), ["reveal"] * 4 + ["quiz"])
        self.assertEqual([r["choice"] for r in rows], [None, None, None, 2, None])
        self.assertEqual(clock.state()["quizzes"], [rows[-1]])

    def test_offset_and_reply_timeline(self):
        clock = Replay(build([cue(0, "开场"), question(1, 4.001)]), offset=5.123)
        self.assertEqual(clock.tick(5.122999), [])
        with self.assertRaises(ReplayError):
            clock.react("提前")
        self.assertEqual(kinds(clock.tick(5.123)), ["note"])
        self.assertEqual(kinds(clock.tick(6.123)), ["quiz"])
        clock.answer(2, 1)
        stored = clock.react("好耶！", highlight=True)
        self.assertEqual(stored, cue(1, "好耶！", "highlight"))
        stored["text"] = "被改动"
        self.assertNotIn("answer", dumps(clock.receipt()))
        self.assertEqual(clock.tick(9.123999), [])
        self.assertEqual(kinds(clock.tick(9.124)), ["reveal"])
        # Re-import at zero offset. The viewer sees the reaction at the
        # original frame. The answer note remains withheld until reveal.
        receipt = loads(dumps(clock.receipt()))
        view = Replay(receipt)
        view.tick(0)
        self.assertEqual(kinds(view.tick(1)), ["quiz", "highlight"])
        self.assertEqual(view.tick(4), [])
        self.assertEqual(kinds(view.tick(4.001)), ["reveal", "note"])
        self.assertIn("好耶！", dumps(receipt))
        self.assertEqual(clock.set_offset(600, 5), [])
        with self.assertRaises(ReplayError):
            clock.receipt()
        self.assertEqual(clock.state()["quizzes"], [])
        self.assertEqual(kinds(clock.set_offset(-1, .5)), ["quiz"])
        self.assertEqual(clock.set_offset(-1, .5), [])
        self.assertEqual(clock.state()["reactions"], 2)
        self.assertEqual(clock.set_offset(-600, 0), [])
        self.assertEqual(clock.state()["offset"], -600)

    def test_reject_stale_or_nonfinite_position_without_changing_state(self):
        clock = Replay(build([question()]))
        clock.tick(1)
        initial = clock.state()
        for bad in (None, True, "1", 10 ** 500, math.inf, -math.inf, math.nan):
            with self.subTest(bad=bad):
                for action in (lambda: clock.tick(bad), lambda: clock.set_offset(1, bad),
                               lambda: clock.set_offset(bad, 1)):
                    with self.assertRaises(ReplayError):
                        action()
                    self.assertEqual(clock.state(), initial)
        with self.assertRaises(ReplayError):
            clock.tick(-.001)
        for offset in (-600.0001, 600.0001, [], {}):
            with self.assertRaises(ReplayError):
                clock.set_offset(offset, 0)
            self.assertEqual(clock.state(), initial)
        self.assertEqual(clock.react("现在")["at"], 1)

    def test_reject_sensitive_replies_and_preserve_capacity(self):
        clock = Replay(build([cue(0)] * (MAX_EVENTS - 1)))
        clock.tick(1)
        for text in ("", "  ", "https://site.invalid/v?token=secret", "YQK4-invite",
                     "<script>bad", "/tmp/secret", "超" * 121, False, {}):
            with self.subTest(text=text), self.assertRaises(ReplayError):
                clock.react(text)
        with self.assertRaises(ReplayError):
            clock.react("测试", highlight=1)
        clock.react("保留我")
        with self.assertRaises(ReplayError):
            clock.react("没有空间")
        self.assertEqual(clock.state()["reactions"], 1)
        rows = clock.receipt()["events"]
        self.assertEqual(len(rows), MAX_EVENTS)
        self.assertEqual(rows[-1], cue(1, "保留我"))

    def test_byte_limit_is_checked_at_recording(self):
        clock = Replay(build([cue(0)]))
        clock.tick(2)
        text = "😸" * 120
        for i in range(MAX_EVENTS):
            try:
                clock.react(text)
            except ReplayError:
                break
        self.assertLess(i, MAX_EVENTS - 1)
        self.assertEqual(len(loads(dumps(clock.receipt()))["events"]), i + 1)

    def assert_full_ticket_playable(self, doc):
        clock = Replay(doc)
        self.assertNotIn("answer", str(clock.tick(1)))
        expected = dict(id=1, choice=0, recorded=False)
        self.assertEqual(clock.answer(1, 0), expected)
        self.assertEqual(clock.answer(1, 0), expected)
        with self.assertRaises(ReplayError):
            clock.answer(1, 1)
        self.assertEqual(clock.state()["quizzes"][0]["choice"], 0)
        self.assertEqual(clock.state()["reactions"], 0)
        self.assertNotIn("answer", str(clock.state()))
        self.assertEqual(clock.tick(2.99999), [])
        with self.assertRaises(ReplayError):
            clock.receipt()
        reveal, = clock.tick(3)
        self.assertEqual((reveal["kind"], reveal["answer"], reveal["choice"]), ("reveal", 1, 0))
        clock.tick(4)
        self.assertEqual(clock.receipt(), doc)
        self.assertNotIn("answer", str(clock.tick(2, seek=True)))
        self.assertEqual(clock.answer(1, 0), expected)
        with self.assertRaises(ReplayError):
            clock.receipt()

    def test_event_limit_allows_play_but_reports_unrecorded_answer(self):
        self.assert_full_ticket_playable(build([question()] + [cue(4)] * (MAX_EVENTS - 1)))

    def test_byte_limit_allows_play_but_reports_unrecorded_answer(self):
        events = [question()] + [cue(4, "x") for _ in range(140)]
        remaining = MAX_BYTES - len(dumps(build(events)).encode())
        for item in events[1:]:
            # 116 four-byte emoji plus up to three ASCII bytes.
            size = min(remaining, 464)
            item["text"] += "😸" * (size // 4) + "x" * (size % 4)
            remaining -= size
        doc = build(events)
        self.assertEqual(len(dumps(doc).encode()), MAX_BYTES)
        self.assert_full_ticket_playable(doc)

    def test_last_slot_is_not_stolen_by_second_answer(self):
        clock = Replay(build([question(), question()] + [cue(4)] * (MAX_EVENTS - 3)))
        clock.tick(1)
        self.assertEqual(clock.answer(1, 1), dict(id=1, choice=1))
        self.assertEqual(clock.answer(2, 2), dict(id=2, choice=2, recorded=False))
        self.assertEqual(clock.answer(1, 1), dict(id=1, choice=1))
        self.assertEqual(clock.state()["reactions"], 1)
        with self.assertRaises(ReplayError):
            clock.receipt()
        self.assertEqual([item["choice"] for item in clock.tick(3)], [1, 2])
        clock.tick(4)
        rows = clock.receipt()["events"]
        self.assertEqual(len(rows), MAX_EVENTS)
        self.assertEqual(rows[2], cue(1, "我选了 B · 黑猫", unlock_at=3))


if __name__ == "__main__":
    unittest.main()
