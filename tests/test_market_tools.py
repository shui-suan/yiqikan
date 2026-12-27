"""Static catalog tooling, using only temporary package trees and the real installer."""
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_market as tool
from yqk.common import BridgeError
from yqk.market.service import Market
from yqk.market.state import active


class CatalogToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yiqikan-devkit-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / "插件库"
        self.index = self.root / "index.json"
        self.v2 = self.root / "index.v2.json"
        self.full = self.root / "index.v3.json"

    def run_tool(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-B", "-I", "-X", "utf8", str(ROOT / "tools/build_market.py"),
                               "--root", self.root, *args], cwd=self.folder, timeout=10,
                              encoding="utf-8", capture_output=True)
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stdout + proc.stderr)
        return proc.stdout if ok else proc.stderr

    def test_avatar_example_exports_valid_walk_and_action_sheets_without_overwrite(self):
        for character, height in (("conductor", 192), ("capybara", 576), ("astronaut", 576)):
            with self.subTest(character=character):
                png = self.folder / f"角色 {character}.png"
                command = [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "tools/avatar_example.py"), png]
                if character != "conductor":
                    command += ["--character", character]
                subprocess.run(command, cwd=self.folder, check=True, timeout=10)
                raw = png.read_bytes()
                self.assertEqual(int.from_bytes(raw[20:24], "big"), height)
                pid = "studio." + character
                self.run_tool("--new", "avatar", "--id", pid, "--name", character, "--author", "Studio", "--png", png)
                self.run_tool("--validate", self.root / "packages" / pid / "1.0.0.yqk.json")
                png.write_bytes(b"previous art")
                self.assertEqual(subprocess.run(command, cwd=self.folder, capture_output=True, timeout=10).returncode, 2)
                self.assertEqual(png.read_bytes(), b"previous art")

    def test_templates_load_from_index_and_offline(self):
        offline = Market(self.folder / "offline")
        templates = {"break": "休息一下", "danmaku": "轻松弹幕", "seekbar": "斜切外观",
                     "wavebar": "波浪外观", "theme": "本地配色", "avatar": "列车猫",
                     "audio": "音效", "subtitle": "字幕样式", "video": "画面色彩"}
        self.assertEqual(set(templates), set(tool.schema.PERMISSIONS))
        for kind, name in templates.items():
            pid = "studio." + kind
            self.run_tool("--new", kind, "--id", pid, "--name", name, "--author", "独立开发者")
            path = self.root / "packages" / pid / "1.0.0.yqk.json"
            self.assertIn("compatible", self.run_tool("--validate", path))
            data = path.read_text(encoding="utf-8")
            info, _ = offline.dispatch("inspect", {"package": data})
            self.assertEqual(info["manifest"]["name"], name)
            result, _ = offline.dispatch("activate", dict(id=pid, version="1.0.0", package=data,
                                                          sha256=info["sha256"], revision=info["revision"],
                                                          grants=info["manifest"]["permissions"]))
            self.assertEqual(result, dict(id=pid, enabled=True, added=True, revision=info["revision"] + 1))
        self.assertFalse(self.index.exists())
        self.assertFalse(self.full.exists())
        self.run_tool()
        before = self.index.read_bytes()
        self.assertEqual(set(tool.schema.parse_index(before)), {"studio.break", "studio.danmaku"})
        self.run_tool("--check", "--against", self.index)
        self.run_tool()
        self.assertEqual(before, self.index.read_bytes())
        self.assertEqual(set(tool.schema.parse_index(self.v2.read_bytes())),
                         {"studio." + k for k in ("break", "danmaku", "theme", "seekbar", "wavebar")})
        via_index = Market(self.folder / "index", bundled=self.full)
        for kind in templates:
            pid = "studio." + kind
            info, _ = via_index.dispatch("detail", dict(id=pid))
            via_index.dispatch("install", dict(id=pid, version="1.0.0", sha256=info["sha256"],
                                               grants=info["manifest"]["permissions"]))
        self.assertEqual(active(offline.local.load()[0]), active(via_index.local.load()[0]))
        # The wave template installed last among the two progress styles.
        for market in (offline, via_index):
            current = active(market.local.load()[0])
            self.assertEqual(set(current), set(templates) - {"seekbar", "avatar"})
            self.assertEqual(current["wavebar"], dict(hue=146, mine=48, tint=1, sway=.95,
                                                      speed=1, tangle=.6, trail=1))
            market.dispatch("toggle", dict(id="studio.seekbar", enabled=True))
            self.assertEqual(set(active(market.local.load()[0])), set(templates) - {"wavebar", "avatar"})

    def test_wavebar_rejects_mixed_fields_without_replacing_catalog(self):
        path = tool.new_package(self.root, "wavebar", "team.wave", "测试", "波浪")
        self.run_tool()
        self.assertFalse(self.index.exists())
        before = self.full.read_bytes()
        item = tool.read_package(path)
        self.assertEqual(item["permissions"], ["ui.seekbar"])
        item["defaults"]["height"] = 7
        path.write_text(json.dumps(item), encoding="utf-8")
        self.run_tool("--validate", path, ok=False)
        self.run_tool(ok=False)
        self.assertEqual(self.full.read_bytes(), before)

    def test_seekbar_only_store_and_history(self):
        path = tool.new_package(self.root, "seekbar", "team.bar", "测试", "斜切")
        self.run_tool()
        self.run_tool("--check", "--against", self.full)
        self.assertFalse(self.index.exists())
        before = self.full.read_bytes()
        self.assertEqual(set(tool.schema.parse_index(before)), {"team.bar"})
        item = tool.read_package(path)
        path.write_text(json.dumps(dict(item, changes="修改已发版本")), encoding="utf-8")
        self.assertIn("modified published release", self.run_tool("--against", self.full, ok=False))
        self.assertEqual(self.full.read_bytes(), before)

    def test_check_each_catalog_and_do_not_rewrite_unchanged_legacy(self):
        self.first()
        self.run_tool()
        old = self.index.read_bytes()
        tool.new_package(self.root, "seekbar", "team.bar", "测试", "斜切")
        self.assertIn("index.v2.json", self.run_tool("--check", ok=False))
        with patch.object(tool, "write_index", wraps=tool.write_index) as write:
            data = tool.generate(self.root)
            tool.sync_indexes(self.root, data, tool.schema.parse_index(data), check=False)
            self.assertEqual(write.call_count, 2)
            write.assert_any_call(self.v2, data)
            write.assert_any_call(self.full, data)
        self.assertEqual(self.index.read_bytes(), old)
        self.index.write_bytes(self.full.read_bytes())
        self.assertIn("index.json", self.run_tool("--check", ok=False))
        self.run_tool()
        self.assertEqual(self.index.read_bytes(), old)
        self.run_tool("--check")

    def first(self):
        path = tool.new_package(self.root, "break", "team.break", "测试", "提醒")
        tool.write_index(self.index, tool.generate(self.root))
        return path

    def test_published_history(self):
        path = self.first()
        old = self.index.read_bytes()
        item = tool.read_package(path)
        new = path.with_name("1.1.0.yqk.json")
        new.write_text(json.dumps(dict(item, changes="第二版", version="1.1.0")), encoding="utf-8")
        self.run_tool("--check", ok=False)
        path.write_text(json.dumps(dict(item, changes="改写第一版")), encoding="utf-8")
        self.assertIn("modified published release", self.run_tool("--against", self.index, ok=False))
        self.assertEqual(old, self.index.read_bytes())
        path.unlink()
        self.assertIn("missing published release", self.run_tool("--against", self.index, ok=False))
        self.assertEqual(old, self.index.read_bytes())
        path.write_text(json.dumps(item), encoding="utf-8")
        self.assertIn("2 releases", self.run_tool("--against", self.index))
        self.run_tool("--check")

    def test_no_overwrite_or_writes_for_invalid_input(self):
        path = self.first()
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            tool.new_package(self.root, "break", "team.break", "someone", "other")
        self.assertEqual(path.read_bytes(), original)
        for bad in ("../../../oops", "A.b", "team.x/other", "team.bad:stream", "a.a", ""):
            with self.assertRaises(BridgeError):
                tool.new_package(self.root, "break", bad, "author", "name")
        self.run_tool("--new", "break", "--id", "team.bad", "--author", "x", "--name", "<b>", ok=False)
        self.assertEqual(len(list(self.root.rglob("*.yqk.json"))), 1)

    def test_index_survives_interrupted_replace(self):
        self.first()
        before = self.index.read_bytes()
        tool.new_package(self.root, "danmaku", "team.style", "测试", "预设")
        after = tool.generate(self.root)
        self.assertNotEqual(before, after)
        with patch.object(tool.os, "replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
            tool.write_index(self.index, after)
        self.assertEqual(before, self.index.read_bytes())
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_bounds_and_file_layout(self):
        path = self.first()
        data = path.read_bytes()
        path.write_bytes(b" " * tool.schema.MAX_PACKAGE + data)
        with self.assertRaises(BridgeError):
            tool.generate(self.root)
        path.write_bytes(data)
        path.rename(path.with_name("1.0.1.yqk.json"))
        with self.assertRaisesRegex(ValueError, "unexpected package name"):
            tool.generate(self.root)
        with patch.object(tool.schema, "MAX_RELEASES", 0), self.assertRaisesRegex(ValueError, "too many"):
            tool.generate(self.root)

    def test_reparse_directory_is_not_explored(self):
        self.first()
        original = Path.lstat
        def marked(path):
            if path.name == "packages":
                return type("Redirect", (), {"st_file_attributes": stat.FILE_ATTRIBUTE_REPARSE_POINT,
                                              "st_mode": stat.S_IFDIR})()
            return original(path)
        with patch.object(Path, "lstat", marked), self.assertRaisesRegex(ValueError, "file type or link"):
            tool.generate(self.root)

    def test_refuse_symlinked_source_and_target(self):
        path = self.first()
        target = self.folder / "原文件"
        target.write_bytes(path.read_bytes())
        path.unlink()
        try:
            path.symlink_to(target)
        except (NotImplementedError, OSError):
            self.skipTest("no symlink support for current user")
        with self.assertRaises(ValueError):
            tool.generate(self.root)
        self.index.unlink()
        self.index.symlink_to(target)
        original = target.read_bytes()
        with self.assertRaises(ValueError):
            tool.write_index(self.index, b"other")
        self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
