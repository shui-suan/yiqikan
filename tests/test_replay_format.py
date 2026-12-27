"""Replay files contain only viewer-authored, bounded, non-executable events."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import history, replay_format as replay


def note(**changes):
    return dict(dict(kind="note", at=1, text="这个镜头！"), **changes)


def quiz(**changes):
    return dict(dict(kind="quiz", at=2, text="谁赢了？", options=["🐱", "🐶"],
                     reveal_at=3, answer=0), **changes)


def ticket(*events):
    return dict(format="yiqikan.replay", version=1, events=list(events))


class ReplayFormatTest(unittest.TestCase):
    def rejected(self, doc):
        with self.assertRaises(replay.ReplayError):
            replay.dumps(doc)
        with self.assertRaises(replay.ReplayError):
            replay.loads(json.dumps(doc))

    def test_roundtrip_stable_order_milliseconds_and_plain_text(self):
        text = "看这里，12:34 用 1.5 倍速！👩‍👧‍👦 ✨ 🏳️‍🌈 100%「好的」"
        events = [quiz(), note(kind="highlight", at=2, text=text),
                  note(at=1.00049, unlock_at=2.0012), note(kind="pause_prompt", at=0)]
        doc = replay.build(events)
        self.assertEqual(doc["events"], [events[3], note(at=1, unlock_at=2.001), *events[:2]])
        encoded = replay.dumps(doc)
        self.assertIn(text, encoded)
        self.assertFalse(encoded.startswith("\ufeff"))
        for prefix in ("", "\ufeff"):
            self.assertEqual(replay.loads(prefix + encoded), doc)
        events[0]["options"][0] = "changed"
        self.assertEqual(doc["events"][2]["options"][0], "🐱")
        self.assertEqual(events[2]["at"], 1.00049)

    def test_strict_json_and_duplicate_keys(self):
        valid = replay.dumps(ticket(note()))
        for invalid in (None, b"{}", 1, True, {}, "", " ", "\ufeff\ufeff" + valid, valid + "{}",
                        valid.replace('"version":1', '"version":2,"version":1'),
                        valid.replace('"kind":', '"kind":"loadfile","ki\\u006ed":'),
                        valid.replace('"at":1.0', '"at":0,"at":1'),
                        "[" * 10000 + "]" * 10000, "\udfff", r'{"text":"\ud800"}'):
            with self.assertRaises(replay.ReplayError):
                replay.loads(invalid)
        for num in ("NaN", "Infinity", "-Infinity", "1e999", "1" * 9999):
            with self.assertRaises(replay.ReplayError):
                replay.loads(valid.replace('"at":1.0', '"at":' + num))

    def test_utf8_limits_apply_before_and_after_normalizing(self):
        valid = replay.dumps(ticket(note(text="界" * 120)))
        padded = valid + " " * (65536 - len(valid.encode()))
        self.assertEqual(replay.loads(padded), ticket(note(text="界" * 120)))
        for extra in (" ", "\t"):
            with self.assertRaises(replay.ReplayError):
                replay.loads(padded + extra)
        self.assertLess(len(valid), len(valid.encode()))
        doc = ticket(*[note(text="🙂" * 120)] * 150)
        self.assertLess(len(json.dumps(doc, ensure_ascii=False)), 65536)
        with self.assertRaises(replay.ReplayError):
            replay.loads(json.dumps(doc, ensure_ascii=False))
        with self.assertRaises(replay.ReplayError):
            replay.dumps(doc)
        with self.assertRaises(replay.ReplayError):
            replay.build(doc["events"])

    def test_unknown_fields_never_become_player_actions(self):
        for bad in (None, [], "x", {}, ticket(), dict(ticket(note()), version=True),
                    dict(ticket(note()), version=1.0), dict(ticket(note()), version=2),
                    dict(ticket(note()), format="replay"), dict(ticket(note()), events={}),
                    dict(ticket(note()), title="private"), dict(ticket(note()), id="not-allowed"),
                    dict(ticket(note()), path="track"), dict(ticket(note()), script="play")):
            self.rejected(bad)
        for bad in (None, [], {}, {"kind": "note", "at": 1}, note(kind=[]), note(kind="command"),
                    note(kind="loadfile"), note(kind="script"), note(kind="pause"),
                    note(command=["set_property", "pause", True]), note(onclick="alert(1)"),
                    note(kind="pause_prompt", pause=True), note(kind="highlight", unlock_at=2),
                    note(answer=1), note(reveal_at=4), quiz(unlock_at=5), quiz(src="file")):
            self.rejected(ticket(bad))

    def test_event_count_limits_including_bookmarks(self):
        self.assertEqual(len(replay.build([note()] * 199, [dict(pos=4)])["events"]), 200)
        self.rejected(ticket(*[note()] * 201))
        with self.assertRaises(replay.ReplayError):
            replay.build([note()] * 200, [dict(pos=4)])
        with self.assertRaises(replay.ReplayError):
            replay.build([])

    def test_times_must_be_real_and_reveal_strictly_later(self):
        self.assertEqual(replay.loads(replay.dumps(ticket(note(at=604800))))["events"][0]["at"], 604800)
        for t in (-1, -.0001, 604800.0001, 10**300, True, False, "4", [], None, {}, float("nan"),
                  float("inf"), -float("inf")):
            self.rejected(ticket(note(at=t)))
            self.rejected(ticket(quiz(reveal_at=t)))
            self.rejected(ticket(note(unlock_at=t)))
        for gap in (-1, 0, .0001):
            self.rejected(ticket(note(unlock_at=1 + gap)))
            self.rejected(ticket(quiz(reveal_at=2 + gap)))
        self.assertEqual(replay.build([quiz(reveal_at=2.001)])["events"][0]["reveal_at"], 2.001)

    def test_quiz_choices_and_zero_based_indices(self):
        good = quiz(options=["哈" * 60, "1", "2", "3", "4", "5"], answer=5)
        self.assertEqual(replay.build([good]), ticket(good))
        for choice in (None, True, False, -1, 2, "0", 1.0, []):
            self.rejected(ticket(quiz(answer=choice)))
        for options in (None, True, "AB", [], ["A"], ["a"] * 7, ["a", ""],
                        ["a", []], ["a", 1], ["a", "瓜" * 61]):
            self.rejected(ticket(quiz(options=options)))

    def test_active_question_limit_uses_half_open_timeline(self):
        batch = [quiz(at=2, reveal_at=3)] * 4
        self.rejected(ticket(quiz(at=2.999, reveal_at=8), *batch))
        self.rejected(ticket(quiz(at=0, reveal_at=3), *batch))
        events = [quiz(at=3, reveal_at=4)] * 4 + batch + [note(at=2)] * 100
        self.assertEqual(len(replay.build(events)["events"]), len(events))

    def test_ambiguous_and_malformed_text_is_rejected(self):
        for text in ("", " ", "\u200d", "\ufe0f", "猫" * 121, "a\nb", "x\t", "\x00", "x\u2029",
                     "x\u202e", "x\ud801", "x\ufeff", None, True, {}, []):
            self.rejected(ticket(note(text=text)))
            self.rejected(ticket(quiz(options=["a", text])))

    def test_private_or_active_text_cannot_escape_as_note_quiz_or_option(self):
        for unsafe in (r"C:\Users\Secret\clip.mkv", "Z:/video", r"\\NAS\share", "/private/key",
                       "YQK4-lan host abc", "ＹＱＫ４－lan", "YQ\u200dK4-X", "YQK4—room", "yqk4：x",
                       "邀请码 xyz", "连接码", "x" * 43, "token = 123", "Bearer ABC", "pwd: secret",
                       "127.0.0.1:3300", "https://x/?key=123", "www.host.test", "example。com",
                       "h\u200dttps：／／x", "file%3A%2Fsecret", "data:text", "[link](url)",
                       "javascript:alert(1)", "javascript :alert(1)", "<script>alert(0)</script>",
                       "＜img src=x＞", "&lt;svg&gt;", "onerror=alert(1)", "&#x3c;script&#x3e;"):
            with self.subTest(unsafe=unsafe):
                self.rejected(ticket(note(text=unsafe)))
                self.rejected(ticket(quiz(text=unsafe)))
                self.rejected(ticket(quiz(options=["a", unsafe], answer=1)))
                self.assertEqual(replay.build([], [dict(pos=8, note=unsafe)], True),
                                 ticket(note(at=8, text="书签")))

    def test_bookmarks_from_real_store_require_explicit_opt_in(self):
        with TemporaryDirectory() as tmp:
            store = history.Bookmarks(tmp)
            key = history.media_id(r"f:C:\Private\film.mkv")
            store.add(key, 3.567, "彩蛋", highlight=True)
            store.add(key, 1, "Hello")
            store.add(key, 4, "https://example.com?token=SECRET", highlight=True)
            marks = store.page(key)["items"]
            marks[0]["path"] = "/should/not/appear"
            expected = ticket(note(at=1, text="书签"), note(kind="highlight", at=3.567, text="高能"),
                              note(kind="highlight", at=4, text="高能"))
            self.assertEqual(replay.build([], marks), expected)
            expected["events"][0]["text"] = "Hello"
            expected["events"][1]["text"] = "彩蛋"
            self.assertEqual(replay.build([], marks, True), expected)
            for flag in (0, 1, None, [], "yes"):
                with self.assertRaises(replay.ReplayError):
                    replay.build([], marks, flag)

    def test_errors_do_not_disclose_future_content(self):
        for doc in (ticket(quiz(options=["yes", "https://SECRET"], answer=1)),
                    ticket(quiz(answer="SECRET")), ticket(note(text="token=SECRET")),
                    ticket(note(**{"SECRET": ""}))):
            with self.assertRaises(replay.ReplayError) as caught:
                replay.loads(json.dumps(doc))
            self.assertNotIn("SECRET", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
