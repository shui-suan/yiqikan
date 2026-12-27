"""User-created PNG packs share the verified installation path and wardrobe."""
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import json
import random
import struct
import zlib
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/yiqikan"), str(ROOT / "tools")]
import avatar_example
import build_market
from test_avatar import make, block, b64
from yqk import avatar
from yqk.common import BridgeError, MAX_LINE
from yqk.market import schema as s
from yqk.market.service import Market
from yqk.market.state import active

CAT = s.package((ROOT / "market/templates/avatar.yqk.json").read_bytes())


def extra(**changes):
    return {**CAT, "id": "test.extra", "name": "第二套", "png": b64(make()), **changes}


class Wardrobe(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.market = Market(self.root)

    def cmd(self, action, **args):
        return self.market.dispatch(action, args)[0]

    def put(self, item, action="install"):
        raw = s.encode(item)
        d = self.cmd("inspect", package=raw)
        self.assertIsNone(d["active_other"])
        self.cmd(action, id=item["id"], package=raw, version=item["version"], grants=["hall.avatar"],
                 sha256=d["sha256"], revision=d["revision"])
        return d

    def test_thumbnails_are_opt_in_local_and_follow_installed_versions(self):
        for bad in (0, 1, "true", None, {}):
            with self.assertRaises(BridgeError):
                self.cmd("list", thumbnails=bad)
        self.put(CAT)
        first = self.cmd("list", thumbnails=True, section="avatars")
        self.assertTrue(all("thumbnail" in item and "png" not in item for item in first["items"]))
        with patch.object(avatar, "inspect", side_effect=AssertionError("decoded twice")):
            self.assertEqual(first, self.cmd("list", thumbnails=True, section="avatars"))
        self.assertNotIn("thumbnail", json.dumps(self.cmd("list", section="avatars")))
        self.assertNotIn("thumbnail", json.dumps(self.cmd("list", thumbnails=True, section="appearance")))
        self.assertNotIn("thumbnail", json.dumps(self.cmd("avatars")))
        obj = extra()
        self.put(obj)

        def thumb():
            return self.cmd("list", thumbnails=True, query="test.extra")["items"][0]["thumbnail"]

        before = thumb()
        self.put(dict(obj, png=CAT["png"], version="1.0.1"), action="update")
        self.assertNotEqual(thumb(), before)
        self.cmd("rollback", id=obj["id"])
        self.assertEqual(before, thumb())
        self.cmd("uninstall", id=obj["id"])
        self.assertEqual(self.cmd("list", thumbnails=True, query="test.extra")["items"], [])

    def test_second_window_revocation_reaches_warm_wardrobe_before_next_use(self):
        self.put(CAT)
        pid = CAT["id"]
        self.assertEqual(self.cmd("avatar", id=pid)["png"], CAT["png"])
        self.assertTrue(self.cmd("list", thumbnails=True, section="avatars")["items"])
        Market(self.root).dispatch("permissions", {"id": pid, "grants": []})
        with self.assertRaises(BridgeError) as failure:
            self.cmd("avatar", id=pid)
        self.assertEqual(failure.exception.code, "NOT_FOUND")
        self.assertFalse(self.cmd("avatars")["items"])
        self.assertFalse(self.cmd("detail", id=pid)["enabled"])

    def test_portrait_transparency_packed_palette_and_missing_first_pose(self):
        def unpack(image):
            png = base64.b64decode(image, validate=True)
            self.assertTrue(png.startswith(avatar.PNG))
            chunks = {}
            pos = len(avatar.PNG)
            while pos < len(png):
                n, typ = struct.unpack_from(">I4s", png, pos)
                chunks[typ] = png[pos + 8:pos + 8 + n]
                self.assertEqual(block(typ, chunks[typ]), png[pos:pos + 12 + n])
                pos += n + 12
            self.assertEqual(set(chunks), {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"})
            return (struct.unpack(">II", chunks[b"IHDR"][:8]), chunks[b"PLTE"], chunks[b"tRNS"],
                    zlib.decompress(chunks[b"IDAT"]))

        # The facing middle cell is blank. The leftmost cell has one
        # semi-transparent pixel. Test row padding at all supported depths.
        for depth in (1, 2, 4, 8):
            row = bytes([0, 1 << (8-depth)]) + bytes((75 * depth + 7) // 8 - 1)
            palette = block(b"PLTE", b"abcRGB") + block(b"tRNS", b"\0\x80")
            sheet = make(75, 100, depth, 3, palette, row * 100)
            size, colors, alpha, pixels = unpack(avatar.inspect(b64(sheet), preview_edge=48)["thumbnail"])
            self.assertEqual((size, colors, alpha), ((25, 25), bytes(3) + b"RGB", b"\0\x80"))
            self.assertEqual(pixels, (b"\0\1" + bytes(24)) * 25)
        # An oversized sheet with a lone pixel in the final cell still
        # produces a visible preview without leaking invisible RGB bytes.
        row = b"\0" + b"abc\0" * 288
        sheet = make(288, 1536, pixels=row * 1535 + row[:-4] + b"xyz\xff")
        size, colors, alpha, pixels = unpack(avatar.inspect(b64(sheet), preview_edge=48)["thumbnail"])
        self.assertEqual((size, colors, alpha), ((36, 48), bytes(3) + b"xyz", b"\0\xff"))
        self.assertEqual(pixels.count(1), 1)

    def test_full_page_of_thumbnails_fits_one_control_response(self):
        rng = random.Random(5)
        # 64 distinct colors plus transparency and worst-case text lengths.
        palette = block(b"PLTE", bytes(range(195))) + block(b"tRNS", bytes(range(65)))
        def row():
            return b"\0" + bytes(48) + bytes(rng.randrange(65) for _ in range(48)) + bytes(48)

        sprite = make(mode=3, extra=palette, pixels=b"".join(row() for _ in range(48)) + bytes(145 * 144))
        packages = [extra(id="test.coat%d" % i, png=b64(sprite), description="💡" * 240,
                          author="💡" * 48, name="💡" * 40) for i in range(13)]
        self.market.catalog.cache.parent.mkdir()
        self.market.catalog.cache.write_bytes(s.build_index(packages))
        page = self.cmd("list", thumbnails=True, section="avatars", query="test.coat")
        self.assertEqual(len(page["items"]), 12)
        self.assertTrue(all(item["thumbnail"] for item in page["items"]))
        self.assertLess(len(s.encode(page)), MAX_LINE - 1024)
        self.assertEqual(len(self.cmd("list", thumbnails=True, query="test.coat", offset=12)["items"]), 1)

    def test_catalog_migration_and_template_source(self):
        self.assertEqual(avatar_example.draw(), base64.b64decode(CAT["png"]))
        self.assertEqual(len(self.cmd("avatars")["items"]), 0)
        old = s.parse_index((ROOT / "market/index.v2.json").read_bytes())
        all_items = s.parse_index((ROOT / "market/index.v3.json").read_bytes())
        self.assertEqual(old, {k: v for k, v in all_items.items()
                               if next(iter(v.values()))["kind"] not in ("avatar", "audio", "subtitle", "video")})
        self.assertEqual(all_items["yiqikan.conductor"]["1.0.0"]["png"], CAT["png"])
        card = self.cmd("list", category="avatar", query="夜班站长")
        self.assertEqual(len(card["items"]), 1)
        self.assertNotIn("png", card["items"][0])
        self.assertNotIn("avatar", card["active"])

    def test_cli_strips_comments_preserves_source_and_writes_only_a_v3_feed(self):
        picture = self.root / "private-name.png"
        original = make(extra=block(b"tEXt", b"Note\0private-name.png"))
        picture.write_bytes(original)
        written = build_market.new_package(self.root, "avatar", "author.hero", "制作人", "英雄", picture)
        self.assertEqual(s.package(written.read_bytes())["png"], b64(make()))
        data = build_market.generate(self.root)
        build_market.sync_indexes(self.root, data, s.parse_index(data), check=False)
        self.assertEqual([f.name for f in self.root.glob("index*.json")], ["index.v3.json"])
        self.assertEqual(picture.read_bytes(), original)
        with self.assertRaises(FileExistsError):
            build_market.new_package(self.root, "avatar", "author.hero", "制作人", "英雄", picture)
        picture.write_bytes(b"broken")
        with self.assertRaises(BridgeError):
            build_market.new_package(self.root, "avatar", "author.other", "制作人", "英雄", picture)
        self.assertFalse((self.root / "packages/author.other").exists())

    def test_multiple_characters_revoke_and_restore_permissions(self):
        self.put(CAT)
        hero = extra()
        self.put(hero)
        self.put(dict(CAT, id="test.copy"))
        self.assertEqual(len(self.cmd("avatars")["items"]), 2)
        self.assertEqual(len(self.cmd("list", category="avatar", filter="enabled")["items"]), 3)
        self.assertNotIn("png", json.dumps(self.cmd("avatars")))
        self.assertEqual(self.cmd("avatar", id=hero["id"])["png"], hero["png"])
        state, issue = self.market.local.load()
        self.assertEqual((state["schema"], issue, active(state)), (5, None, {}))
        self.market = Market(self.root)
        self.cmd("permissions", id=hero["id"], grants=[])
        self.assertEqual(len(self.cmd("avatars")["items"]), 1)
        with self.assertRaises(BridgeError):
            self.cmd("avatar", id=hero["id"])
        with self.assertRaises(BridgeError):
            self.cmd("toggle", id=hero["id"], enabled=True)
        self.cmd("configure", id=hero["id"], revision=self.cmd("list")["revision"],
                 settings={}, grants=["hall.avatar"])
        self.cmd("toggle", id=hero["id"], enabled=True)
        self.assertEqual(len(self.cmd("avatars")["items"]), 2)
        for pid in (hero["id"], CAT["id"], "test.copy"):
            self.cmd("uninstall", id=pid)
        self.assertEqual(self.market.local.load()[0]["schema"], 1)
        self.assertEqual(len(self.cmd("avatars")["items"]), 0)

    def test_update_rollback_and_rejection_of_unreviewed_fields(self):
        self.put(CAT)
        changed = dict(CAT, version="1.0.1", png=b64(make()))
        self.put(changed, action="update")
        self.assertEqual(self.cmd("avatar", id=CAT["id"])["png"], changed["png"])
        self.cmd("rollback", id=CAT["id"])
        self.assertEqual(self.cmd("avatar", id=CAT["id"])["png"], CAT["png"])
        for payload in (dict(png="https://example.org/role.png"), dict(png={}),
                        dict(png=b64(make(extra=block(b"tEXt", b"key\0value")))),
                        dict(permissions=[]), dict(path="movie.mkv"), dict(script="run.js"),
                        dict(defaults={"width": 48}), dict(permissions=["ui.theme"])):
            with self.subTest(payload=tuple(payload)), self.assertRaises(BridgeError):
                s.manifest(dict(CAT, **payload))
        with self.assertRaises(BridgeError):
            s.package(b" " * s.MAX_AVATAR_PACKAGE + s.encode(CAT))
        # Do not decode a sheet again on every status read.
        with patch.object(avatar, "inspect", side_effect=AssertionError("unexpected decode")):
            self.assertEqual(self.cmd("avatar", id=CAT["id"])["png"], CAT["png"])

    def test_large_costume_fits_one_message_and_does_not_relax_other_limits(self):
        rng = random.Random(3)
        pixels = b"".join(b"\0" + bytes(rng.randrange(8) for _ in range(144)) for _ in range(576))
        palette = block(b"PLTE", bytes(range(24))) + block(b"tRNS", b"\0")
        sprite = make(height=576, mode=3, extra=palette, pixels=pixels)
        self.assertTrue(30000 < len(sprite) < avatar.MAX_BYTES)
        d = self.put(extra(png=b64(sprite)))
        self.assertLess(len(s.encode(d)), MAX_LINE - 500)
        self.assertLess(len(s.encode(self.cmd("avatar", id="test.extra"))), MAX_LINE - 500)
        normal = json.loads((ROOT / "market/templates/break.yqk.json").read_bytes())
        with self.assertRaises(BridgeError):
            self.cmd("inspect", package=b" " * 8192 + s.encode(normal))


if __name__ == "__main__":
    unittest.main()
