"""User-created PNG packs share the verified installation path and wardrobe."""
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import json
import random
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

    def test_catalog_migration_and_template_source(self):
        self.assertEqual(avatar_example.draw(), base64.b64decode(CAT["png"]))
        self.assertEqual(len(self.cmd("avatars")["items"]), 0)
        old = s.parse_index((ROOT / "market/index.v2.json").read_bytes())
        all_items = s.parse_index((ROOT / "market/index.v3.json").read_bytes())
        self.assertEqual(old, {k: v for k, v in all_items.items() if next(iter(v.values()))["kind"] != "avatar"})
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
