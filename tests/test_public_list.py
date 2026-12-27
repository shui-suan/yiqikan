"""Offline public-list privacy tests. No player, archive path or network needed."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yqk import public_list as P
from yqk import queue_store as Q
from yqk.common import BridgeError


BV = "https://www.bilibili.com/video/BV17Ky6zqETA/"
YT = "https://www.youtube.com/watch?v=aB2_-CD333D"


def pack(items):
    return json.dumps(dict(format="yiqikan.list", version=1, items=items), ensure_ascii=False)


def row(url=BV, title="片头"):
    return dict(url=url, title=title)


class PublicList(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Q.QueueStore(tmp.name)
        self.queue = self.root / "queue.json"

    def rejected(self, op, *args, code="INVALID_LIST"):
        with self.assertRaises(BridgeError) as exc:
            op(*args)
        self.assertEqual(exc.exception.code, code)
        self.assertNotIn("SECRET", str(exc.exception.as_dict()))

    def test_checked_urls_and_normalization(self):
        variants = [
            (BV + "?p=3", BV + "?p=3"),
            ("HTTP://WWW.BiliBili.com/video/BV17Ky6zqETA", BV),
            ("http://m.bilibili.com/video/av123", "https://www.bilibili.com/video/av123/"),
            ("https://bilibili.com/bangumi/play/ep12/", "https://www.bilibili.com/bangumi/play/ep12"),
            ("https://live.bilibili.com/123", "https://live.bilibili.com/123"),
            (YT, YT), ("https://youtu.be/aB2_-CD333D", YT),
            ("https://m.youtube.com/shorts/aB2_-CD333D", YT)]
        for source, expected in variants:
            self.assertEqual(P.public_url(source), expected)
            self.assertEqual(P.loads(pack([row(source)])), [row(expected)])

    def test_denies_opaque_endpoints_and_extra_parameters_before_normalizing(self):
        for url in [
                None, 1, True, [], {}, "file:///D:/SECRET.mp4", r"\\Host\share\SECRET",
                "http://127.0.0.1/video/av1/", "https://localhost/", "http://[::1]",
                "http://169.254.169.254", "https://192.168.1.1/1.mkv", "https://example.com/test.mkv",
                "https://www.bilibili.com.evil.org/video/av123/",
                "https://www.bilibili.com:443/video/av123/", "https://evil@www.bilibili.com/video/av123/",
                "https://b23.tv/abc", "https://youtu.be/aB2_-CD333D?si=SECRET",
                "https://www.bilibili.com/bangumi/play/ep12/../SECRET",
                BV + "#SECRET", BV + "?p=1&token=SECRET", BV + "?p=2&p=3", BV + "?p=2;auth=SECRET",
                BV + "?p=2?", BV + "?p=0", BV + "?p=９", BV + "?p=%31", BV + "?page=2",
                BV + "?p=" + "3" * 1500, BV + "?p=2\r", BV.replace("www.", "ｍ."),
                YT + "&list=SECRET", YT + "B", YT.replace("v=", "v=SECRET&v=")]:
            with self.subTest(url=url):
                self.assertIsNone(P.public_url(url))
                self.rejected(P.loads, pack([row(), row(url)]))
        self.assertFalse(self.queue.exists())

    def test_export_omits_local_and_sensitive_sources_but_keeps_public_parts(self):
        video = self.root / "SECRET.mp4"
        video.touch()
        urls = [str(video), "http://127.0.0.1/SECRET", BV + "?token=SECRET",
                BV + "?p=2&auth_key=SECRET", BV.replace("www.", "SECRET@www."),
                YT + "&signature=SECRET", "https://cdn.example.org/object?sign=SECRET",
                BV + "?p=3&spm_id_from=123.111", BV + "?p=3", YT]
        raw = [Q.make_item(dict(input=url, title=r"本机 D:\目录\SECRET.wav", start_pos=12,
                                client_item_id="SECRET-%s" % n, dur=42)) for n, url in enumerate(urls)]
        self.store.add(raw)
        self.store.labels(dict(ids=[raw[-1]["id"]], group="SECRET", tags=["SECRET"]))
        saved = self.queue.read_bytes()
        with patch("socket.getaddrinfo", side_effect=AssertionError):
            result = P.export_list(self.store)
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["skipped"], len(urls) - 2)
            self.assertEqual(P.loads(result["text"]),
                             [row(BV + "?p=3", "B站视频"), row(YT, "YouTube 视频")])
        self.assertNotIn("SECRET", result["text"])
        self.assertEqual(saved, self.queue.read_bytes())
        self.rejected(P.export_list, self.store, [raw[0]["id"]])

    def test_titles_are_plain_single_line_and_do_not_expose_private_paths(self):
        hidden = [None, "\x00", " ", 3, {}, ["no"], "D:/SECRET", r"C:\Users\SECRET",
                  "https://host.example?a=SECRET", r"\\server\SECRET", "/home/SECRET/a",
                  "授权 token=SECRET", "cookie: SECRET", "邀请码 SECRET", "YQK1-SECRET",
                  "YＱＫ１－SECRET", "yqk1:\u200dSECRET", "%2fSECRET", "javascript:alert(1)",
                  "<script>SECRET</script>", "字幕\u202eSECRET", "&#47;SECRET", "注\nSECRET"]
        for title in hidden:
            self.assertIsNone(P.safe_title(title, None))
            self.rejected(P.loads, pack([row(title=title)]))
        self.rejected(P.loads, pack([row(title="猫" * 201)]))
        self.assertEqual(P.safe_title("猫" * 201), "猫" * 200)
        self.assertEqual(P.safe_title("猫" * 201 + "/SECRET"), "B站视频")
        self.store.add([Q.make_item({"input": BV})])
        self.assertEqual(P.loads(P.export_list(self.store)["text"]), [row(BV, "B站视频")])

    def test_shape_limits_and_roundtrip(self):
        data = pack([row()])
        self.assertEqual(P.loads("\ufeff" + data), [row()])
        near = data + " " * (P.MAX_BYTES - len(data.encode()))
        self.assertEqual(P.loads(near), [row()])
        self.assertEqual(len(P.loads(pack([row()] * 200))), 200)
        for text in [None, b"{}", "", "42", "[]", "{}", pack([]), near + " ",
                     pack([row()] * 201), pack([row(title="猫" * 150)] * 140),
                     data[:-1] + ', "version":1}', data[:-1] + ', "mode":"play"}',
                     data.replace('"version": 1', '"version": true'),
                     data.replace('"version": 1', '"version": 1.0'),
                     data.replace('"version": 1', '"version": 9'),
                     pack([row(), dict(row(), local_path="SECRET")]),
                     pack([dict(row(), command="play")]), pack([dict(url=BV)]),
                     data.replace('"title":', '"title": "SECRET","title":'),
                     "[" * 1600 + "]" * 1600, data.replace('"片头"', 'NaN'),
                     data.replace("片头", "\\ud800"), "\ud800", " " * 65537]:
            self.rejected(P.loads, text)

    def test_export_selection_and_stale_rows(self):
        ids = self.store.add_batch([row(), row(YT)])["ids"]
        result = P.export_list(self.store, ids[::-1])
        self.assertEqual([item["url"] for item in P.loads(result["text"])], [YT, BV])
        for selection in [[], "all", {}, [True], ["/path"], ids * 2, [str(n) for n in range(201)]]:
            self.rejected(P.export_list, self.store, selection, code="BAD_REQUEST")
        self.store.remove(ids[-1])
        self.rejected(P.export_list, self.store, ids, code="STALE_QUEUE")
        self.assertEqual(P.export_list(self.store)["count"], 1)
        self.queue.write_text("broken", encoding="utf-8")
        self.rejected(P.export_list, self.store, code="STORAGE_ERROR")
        self.assertEqual(self.queue.read_text("utf-8"), "broken")

    def test_existing_unversioned_rows_and_exact_selection_limit(self):
        items = [Q.make_item(dict(input=BV + "?p=%d" % n, title="旧标题")) for n in range(1, 201)]
        items += [dict(items[0], id="signed", uri=BV + "?p=201&token=SECRET")]
        self.queue.write_bytes(json.dumps(dict(items=items)).encode())
        saved = self.queue.read_bytes()
        ids = [r["id"] for r in items[:200]]
        self.store.labels(dict(ids=ids[:50], group="周日", tags=["聚会"]))
        self.assertNotEqual(self.queue.read_bytes(), saved)
        all_rows = P.export_list(self.store)
        self.assertEqual((all_rows["count"], all_rows["skipped"]), (200, 1))
        for forbidden in ["周日", "聚会", "SECRET", "token", "added_by", "local_", '"id"']:
            self.assertNotIn(forbidden, all_rows["text"])
        ids.reverse()
        selected = P.export_list(self.store, ids)
        self.assertEqual(selected["count"], 200)
        entries = P.loads(selected["text"])
        self.assertEqual(entries[0], row(BV + "?p=200", "旧标题"))
        self.assertEqual(entries[-1], row(BV, "旧标题"))

    def test_no_truncation_or_execution(self):
        rows = [row(BV + "?p=%d" % i, "星" * 150) for i in range(1, 201)]
        doc = pack(rows[:20])
        with patch("subprocess.Popen", side_effect=AssertionError), patch("socket.getaddrinfo", side_effect=AssertionError):
            items = P.loads(doc)
            self.assertFalse(self.queue.exists())
            self.store.add_batch(items)
            self.store.add_batch(rows)
            self.assertIsNone(self.store.load()["current_id"])
            self.rejected(P.export_list, self.store)
            self.store.add_batch([row(YT)])
            self.rejected(P.export_list, self.store)
            self.assertEqual(len(self.store.load()["items"]), 201)


if __name__ == "__main__":
    unittest.main()
