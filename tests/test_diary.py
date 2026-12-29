"""Local, synthetic viewing diaries. No room, network, player or user files."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk import diary, profile_backup as backup, queue_store
from yqk.common import BridgeError, encode


def ticket(number=1, **changes):
    row = dict(id="d_%024x" % number, title="银河夜车", kind="url", room="小放映室", peers=["阿屿"],
               ended_at=datetime(2026, 12, 27, 20, 15).timestamp() + number,
               duration_s=1800, film_s=2400,
               afterglow=[dict(by="小明", text="好看！", mood="love")],
               relay=[dict(by="阿屿", title="海边的灯塔")],
               metro=dict(rode=["夜车"], missed=["候车室"]),
               moments=[dict(kind="resonance", pos=8.25, peers=["阿屿", "小明"]),
                        dict(kind="high", pos=512, note="偷偷写下的备注")])
    return dict(row, **changes)


class Tickets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yqk-diary-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "观影"
        self.store = diary.Diary(self.home)
        self.path = self.home / "diary.json"

    def call(self, kind, **payload):
        return self.store.request("diary." + kind, payload)

    def test_month_query_details_and_statistics(self):
        self.assertEqual(self.call("list")["items"], [])
        self.assertFalse(self.home.exists())
        previous = ticket(3, title="星空", ended_at=datetime(2026, 11, 1, 21).timestamp())
        for row in (ticket(), ticket(2, title="WAVE", peers=["另一位"]), previous):
            self.assertTrue(self.store.archive(row))
        data = self.call("list", limit=1)
        face = data["items"][0]
        self.assertEqual(data["month"], "2026-12")
        self.assertEqual(data["months"], [dict(month="2026-11", nights=1), dict(month="2026-12", nights=1)])
        self.assertEqual(data["stats"], dict(films=2, nights=1, sessions=2, hours=1, seconds=3600,
                                              resonance=2, resonance_count=2))
        self.assertTrue(data["has_more"])
        self.assertEqual(face["title"], "WAVE")
        self.assertEqual(face["marks"], dict(resonance=1, high=1, relay=1, stops=1, said=1))
        self.assertFalse(face["poster"])
        self.assertEqual(self.call("poster", id=face["id"])["image"], "")
        self.assertFalse(set(diary._DETAILS) & face.keys())
        self.assertEqual(self.call("list", month="2026-11")["items"][0]["date"], "2026-11-01")
        self.assertEqual(self.call("list", month="2026-10")["items"], [])
        self.assertEqual(self.call("list", query=" 阿屿 ")["stats"]["sessions"], 2)
        self.assertEqual(self.call("list", query="waVe")["items"][0], face)
        self.assertEqual(self.call("list", query="waVe", month="2026-11")["items"], [])
        self.assertEqual(self.call("list", offset=1)["items"][0]["id"], ticket()["id"])
        detail = self.call("get", id=face["id"])
        self.assertEqual(detail["moments"][0]["pos"], 8.25)
        self.assertEqual(detail["afterglow"][0]["mood"], "love")
        detail["moments"].clear()
        face["peers"].clear()
        fresh = self.call("get", id=face["id"])
        self.assertEqual(len(fresh["moments"]), 2)
        self.assertEqual(fresh["peers"], ["另一位"])

    def test_refresh_late_reveal_and_delete(self):
        row = ticket()
        self.assertTrue(self.store.archive(row))
        self.assertFalse(self.store.archive(row))
        self.assertEqual(self.store.revision, 1)
        change = dict(id=row["id"], afterglow=[dict(by="小明", mood="wow", text="终于翻开")])
        self.assertTrue(self.store.archive(change))
        self.assertEqual(self.call("get", id=row["id"])["afterglow"][0]["text"], "终于翻开")
        self.assertEqual(self.call("list")["stats"]["sessions"], 1)
        self.assertEqual(self.call("list")["stats"]["resonance_count"], 1)
        self.assertTrue(self.call("delete", id=row["id"])["deleted"])
        self.assertEqual(self.store.revision, 3)
        self.assertFalse(self.store.archive(row))
        self.assertNotIn(row["id"], self.path.read_text("utf8"))
        self.assertNotIn(row["title"], self.path.read_text("utf8"))
        for op in ("delete", "export", "get", "poster"):
            with self.assertRaises(BridgeError) as err:
                self.call(op, id=row["id"])
            self.assertEqual(err.exception.code, "NOT_FOUND")

    def test_recap_calendar_shared_time_ties_and_privacy(self):
        for n in range(1, 5):
            self.store.archive(ticket(n, title="云海" if n <= 2 else "雨巷",
                                      ended_at=datetime(2026, 12, 26, 23, n).timestamp()))
        self.store.archive(ticket(5, kind="file", title="私密.mkv", room="", peers=[],
                                  moments=[], duration_s=61))
        self.store.archive(ticket(6, title="春日", ended_at=datetime(2026, 1, 1, 5).timestamp()))
        self.store.archive(ticket(7, ended_at=datetime(2027, 1, 1, 5).timestamp()))
        raw = self.path.read_bytes()
        report = self.call("recap", value="2026-12")
        stats = report["stats"]
        self.assertEqual((stats["sessions"], stats["seconds"], stats["shared_sessions"],
                          stats["shared_seconds"], stats["shared_hours"]), (5, 7261, 4, 7200, 2))
        self.assertEqual(stats["resonance_count"], 4)
        self.assertEqual(report["labels"], ["夜猫子", "周末档"])
        self.assertEqual(report["top"], dict(id=ticket(4)["id"], title="雨巷", resonance_count=2))
        self.assertIn("雨巷", report["markdown"])
        for secret in ("阿屿", "小明", "私密", "小放映室", "好看", "偷偷", "春日", "d_"):
            self.assertNotIn(secret, report["markdown"])
        annual = self.call("recap", period="year", value="2026")
        self.assertEqual(annual["stats"]["shared_sessions"], 5)
        self.assertEqual(annual["stats"]["sessions"], 6)
        self.assertEqual(self.path.read_bytes(), raw)
        self.call("delete", id=ticket(3)["id"])
        self.assertEqual(self.call("recap", value="2026-12")["top"]["title"], "云海")

    def test_calendar_overnight_cutoff_counts_shared_night_across_years(self):
        for n, at in enumerate((datetime(2026, 12, 31, 23, 50), datetime(2027, 1, 1),
                                datetime(2027, 1, 1, 1, 20), datetime(2027, 1, 1, 4, 59, 59),
                                datetime(2027, 1, 1, 5))):
            self.store.archive(ticket(n, ended_at=at.timestamp()))
        dec = self.call("list", month="2026-12")
        self.assertEqual([r["date"] for r in dec["items"]], ["2026-12-31"] * 4)
        self.assertEqual(dec["stats"]["nights"], 1)
        self.assertEqual(dec["months"], [dict(month=m, nights=1) for m in ("2026-12", "2027-01")])
        self.assertEqual(dec["items"][1]["ended_at"], datetime(2027, 1, 1, 1, 20).timestamp())
        self.assertEqual(self.call("recap", period="year", value="2026")["stats"]["sessions"], 4)
        self.assertEqual(self.call("recap", value="2027-01")["stats"]["sessions"], 1)
        self.assertEqual(self.call("list")["items"][0]["date"], "2027-01-01")
        with patch("yqk.diary.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2027, 1, 1, 4, 59)
            self.assertEqual(self.call("recap")["value"], "2026-12")
            self.assertEqual(self.call("recap", period="year")["value"], "2026")

    def test_legacy_date_preserved_after_update_and_leap_day_boundary(self):
        night = ticket(ended_at=datetime(2028, 3, 1, 1, 20).timestamp())
        self.store.archive(night)
        self.assertEqual(self.call("list")["items"][0]["date"], "2028-02-29")
        legacy = json.loads(self.path.read_bytes())
        legacy["items"][0]["date"] = "2028-03-01"
        self.path.write_bytes(encode(legacy))
        self.assertEqual(self.call("list")["items"][0]["date"], "2028-03-01")
        self.assertTrue(self.store.archive(dict(id=night["id"], duration_s=124)))
        self.assertEqual(self.call("list")["items"][0]["date"], "2028-03-01")

    def test_recap_no_records_or_unsafe_fields(self):
        empty = self.call("recap")
        self.assertEqual((empty["period"], empty["value"]), ("month", (datetime.now() - timedelta(hours=5)).strftime("%Y-%m")))
        self.assertEqual(empty["stats"]["shared_seconds"], 0)
        self.assertIsNone(empty["top"])
        self.assertFalse(empty["labels"])
        self.assertFalse(self.home.exists())
        for args in (dict(period="day"), dict(value="2026"), dict(period="year", value="2026-01"),
                     dict(value="２０２６-０２"), dict(value="2026-13"), dict(value="0000-12"),
                     dict(value=None), dict(period=[]), dict(query="abc"), dict(include_names=True)):
            with self.assertRaises(BridgeError) as err:
                self.call("recap", **args)
            self.assertEqual(err.exception.code, "BAD_REQUEST")
        self.store.archive(ticket(1, kind="file", title="私人文件 第2集.mkv"))
        detail = self.store.request("diary.recap", dict(value="2026-12"), local_names=True)
        self.assertIn("私人文件", detail["top"]["title"])
        self.assertNotIn("私人文件", detail["markdown"])
        self.assertNotIn("私人文件", str(self.call("recap", value="2026-12")))
        for n, title in enumerate(("新片 阿屿", "小明的电影", "来自小放映室", "今晚 [点我]", "私有片库"), 2):
            self.store.archive(ticket(n, title=title, kind="library" if n == 6 else "url"))
            summary = self.call("recap", value="2026-12")
            self.assertNotIn(title, summary["markdown"])
            self.assertEqual(summary["top"]["resonance_count"], 1)
        self.call("prefs", enabled=False)
        self.assertEqual(self.call("recap", value="2026-12")["stats"]["sessions"], 6)

    def test_recap_damaged_same_timestamp_and_atomic_recovery(self):
        self.store.archive(ticket())
        raw = self.path.read_bytes()
        when = self.path.stat().st_mtime_ns
        broken = raw.replace(b"2026-12-", b"2026-13-")
        self.assertNotEqual(raw, broken)
        for damaged in (broken, raw[:30], raw + b"[]", b"[" * 1000 + b"]" * 1000):
            self.path.write_bytes(damaged)
            os.utime(self.path, ns=(when, when))
            with self.assertRaises(BridgeError) as err:
                self.call("recap")
            self.assertEqual(err.exception.code, "STORAGE_ERROR")
            self.assertEqual(self.path.read_bytes(), damaged)
        self.path.write_bytes(raw)
        self.assertEqual(self.call("recap", value="2026-12")["stats"]["sessions"], 1)

    def test_recap_during_writes_only_observes_complete_tickets(self):
        def work(n):
            store = diary.Diary(self.home)
            store.archive(ticket(n))
            return store.request("diary.recap", {"value": "2026-12"})["stats"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            for stats in pool.map(work, range(24)):
                self.assertEqual(stats["shared_seconds"], 1800 * stats["resonance_count"])
                self.assertEqual(stats["sessions"], stats["shared_sessions"])
        self.assertEqual(self.call("recap", value="2026-12")["top"]["resonance_count"], 24)

    def test_disabled_cross_instance_and_resumed(self):
        other = diary.Diary(self.home)
        self.store.archive(ticket())
        self.assertFalse(self.call("prefs", enabled=False)["enabled"])
        before = self.path.read_bytes()
        self.assertFalse(diary.Diary(self.home).enabled)
        self.assertFalse(other.archive(ticket(2)))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(self.call("list")["items"]), 1)
        self.assertTrue(self.call("prefs", enabled=True)["enabled"])
        self.assertTrue(other.archive(ticket(3)))
        self.assertEqual(self.call("list")["stats"]["sessions"], 2)
        self.call("delete", id=ticket(3)["id"])
        self.assertFalse(other.archive(ticket(3, duration_s=2400)))
        self.assertEqual(self.call("list")["stats"]["sessions"], 1)

    def test_storage_and_export_do_not_leak_untrusted_data(self):
        for i, danger in enumerate((r"C:\secret\family.mkv", "/home/private/movie", "x%2Fy",
                                    "https://private.example/watch?user=abcd", "YQK4:abcdef",
                                    "ｈｔｔｐｓ：／／private", "name@localhost", "口令123",
                                    "Q"*22, "<img onerror=alert(1)>", "YQ\u200dK4-abcdef",
                                    "private\nworld", "secret\0stuff", "密码:bad", "..\\foo")):
            row = ticket(i, title=danger, peers=[danger], room=danger,
                         local_path=danger, uri=danger, private=dict(key=danger),
                         afterglow=[dict(by=danger, mood="wow", text=danger)],
                         relay=[dict(by=danger, title=danger)], metro=dict(rode=[danger], missed=[danger]),
                         moments=[dict(kind="resonance", pos=23, peers=[danger]),
                                  dict(kind="high", pos=23, note=danger)])
            self.assertTrue(self.store.archive(row))
            raw = self.path.read_text("utf8")
            self.assertNotIn(danger, raw)
            self.assertNotIn("private", raw)
            self.assertNotIn("local_path", raw)
            self.assertNotIn(danger, self.call("export", id=row["id"])["markdown"])
        row = ticket(100, title="我家影集", kind="file",
                     afterglow=[dict(by="小明", text="阿屿，小放映室里的 *灯塔* 好美", mood="wow")])
        self.store.archive(row)
        md = self.call("export", id=row["id"])["markdown"]
        for text in ("我家影集", "小明", "阿屿", "小放映室", row["id"], "偷偷写下的备注"):
            self.assertNotIn(text, md)
        for text in (r"\*灯塔\*", "海边的灯塔", "同频", "候车室", "高能"):
            self.assertIn(text, md)

    def test_local_basename_visible_only_in_diary(self):
        row = ticket(kind="file", title="银河夜车 EP1.mkv")
        self.store.archive(row)
        self.assertEqual(diary.Diary(self.home).request("diary.list", {})["items"][0]["title"], row["title"])
        self.assertNotIn("银河夜车", self.call("export", id=row["id"])["markdown"])
        for value in (r"C:\private\EP1.mkv", "private/EP1.mkv", "token=secret.mkv", "private.example/EP1.mkv"):
            self.store.archive(ticket(kind="file", title=value))
            self.assertNotIn("private", self.path.read_text("utf8"))
            self.assertNotIn("secret", self.path.read_text("utf8"))

    def test_request_validation(self):
        for op, args in (("list", []), ("list", {"limit": True}), ("list", {"month": "2026-13"}),
                         ("list", {"limit": 101}), ("list", {"offset": -1}), ("list", {"query": "x"*61}),
                         ("delete", {"id": "bad"}), ("export", {"id": ticket()["id"], "path": "."}),
                         ("prefs", {"enabled": 1}), ("prefs", {"enabled": True, "x": 1}),
                         ("archive", ticket()), ("write", {"id": ticket()["id"]})):
            with self.assertRaises(BridgeError) as err:
                self.store.request("diary." + op, args)
            self.assertEqual(err.exception.code, "BAD_REQUEST")
        self.assertFalse(self.path.exists())

    def test_strict_profile_rejects_tampering_without_repairs(self):
        self.store.archive(ticket())
        valid = self.path.read_bytes()
        for corrupt in (lambda d: d.update(v=2), lambda d: d.update(enabled=1),
                        lambda d: d["items"].append(d["items"][0]), lambda d: d.update(extra=True),
                        lambda d: d["items"][0]["moments"][0].update(pos=True),
                        lambda d: d["items"][0]["metro"].update(rode=["https://secret.example"]),
                        lambda d: d["items"][0]["relay"][0].update(uri="https://private.example/"),
                        lambda d: d["items"][0]["afterglow"][0].update(text="YQK4:secret")):
            data = json.loads(valid)
            corrupt(data)
            raw = encode(data)
            self.path.write_bytes(raw)
            for fn in (lambda: self.call("list"), lambda: self.store.archive(ticket(2))):
                with self.assertRaises(BridgeError) as err:
                    fn()
                self.assertEqual(err.exception.code, "STORAGE_ERROR")
            with self.assertRaises(backup.ProfileError):
                backup._validate("diary.json", raw)
            self.assertEqual(self.path.read_bytes(), raw)
        for raw in (b"\xff", valid.replace(b'"v": 1', b'"v": 1, "v": 1'), b" "* (diary.MAX_BYTES+1)):
            self.path.write_bytes(raw)
            self.assertFalse(diary.Diary(self.home).enabled)
            with self.assertRaises(BridgeError):
                self.call("prefs", enabled=True)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_concurrent_writers_and_atomic_failures(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertTrue(all(pool.map(lambda i: diary.Diary(self.home).archive(ticket(i)), range(20))))
        self.assertEqual(self.call("list")["stats"]["sessions"], 20)
        before = self.path.read_bytes()
        with patch.object(queue_store, "write_json", side_effect=OSError("private")):
            with self.assertRaises(BridgeError) as err:
                self.call("delete", id=ticket()["id"])
            self.assertNotIn("private", str(err.exception))
        self.assertEqual(len(self.call("list")["items"]), 20)
        with queue_store.file_lock(self.store.lock, timeout=0):
            with self.assertRaises(BridgeError) as err:
                diary.Diary(self.home, lock_timeout=0).archive(ticket(25))
            self.assertEqual(err.exception.code, "STORAGE_BUSY")
        self.assertEqual(self.path.read_bytes(), before)

    def test_hardlink_storage_never_read_or_overwritten(self):
        self.home.mkdir()
        private = self.home / "unrelated"
        private.write_text("keep", encoding="utf8")
        os.link(private, self.path)
        with self.assertRaises(BridgeError):
            self.store.archive(ticket())
        self.assertEqual(private.read_bytes(), self.path.read_bytes())

    def test_size_bounds_and_paging(self):
        long = "长" * 120
        members = [f"{i:02}" + "夜"*30 for i in range(49)]
        for n in range(10):
            self.store.archive(ticket(n, peers=members))
        first = self.call("list", limit=100)
        self.assertTrue(first["has_more"])
        self.assertLessEqual(len(encode(first)), 32768)
        self.assertEqual(first["stats"]["sessions"], 10)
        second = self.call("list", offset=len(first["items"]))
        self.assertFalse(second["has_more"])
        self.assertEqual(len(first["items"]) + len(second["items"]), 10)
        huge = ticket(11, peers=members, relay=[dict(title=long, by=members[0])] * 50,
                      metro=dict(rode=[long]*16, missed=[long]*16),
                      afterglow=[dict(mood="love", text="好"*80, by=members[0])] * 50,
                      moments=[dict(kind="resonance", pos=77, peers=members)] * 60)
        self.store.archive(huge)
        detail = self.call("get", id=huge["id"])
        self.assertTrue(all(detail["marks"][k] for k in ("resonance", "said", "relay", "stops")))
        self.assertLess(len(encode(detail)), 65536)
        self.assertLess(len(encode(self.call("export", id=huge["id"]))), 65536)
        self.assertEqual(backup._validate("diary.json", self.path.read_bytes())["items"], 11)
        with patch.object(diary, "MAX_ITEMS", 3):
            # Start a fresh directory so the smaller reader cap matches the file.
            other = diary.Diary(self.home / "new")
            for index in range(4):
                other.archive(ticket(index))
            self.assertEqual([x["id"] for x in other.request("diary.list", {})["items"]],
                             [ticket(index)["id"] for index in (3, 2, 1)])


if __name__ == "__main__":
    unittest.main()
