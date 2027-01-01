"""The avatar decoder used by the portable client, gallery and room server."""
import base64
import binascii
import struct
import sys
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/yiqikan"), str(ROOT / "tools")]
import avatar_duo
import avatar_quartet
from yqk import avatar
from yqk.common import BridgeError, encode
from yqk.market import schema


def block(tag, data=b""):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", binascii.crc32(tag + data))


def make(width=144, height=192, depth=8, mode=6, extra=b"", pixels=None, stream=None):
    header = struct.pack(">IIBBBBB", width, height, depth, mode, 0, 0, 0)
    if stream is None:
        if pixels is None:
            pixels = (b"\0" + b"\x99\x24\x60\xff" * (width // 2) + bytes(4 * (width - width // 2))) * height
        stream = zlib.compress(pixels)
    return (avatar.PNG + block(b"IHDR", header) + extra + block(b"IDAT", stream[:8])
            + block(b"IDAT", stream[8:]) + block(b"IEND"))


def b64(data):
    return base64.b64encode(data).decode("ascii")


class Pictures(unittest.TestCase):
    def test_size_and_identity(self):
        for w, h, rows in [(72, 96, 4), (144, 192, 4), (144, 576, 12), (288, 1536, 12)]:
            blob = make(w, h)
            card = avatar.inspect(b64(blob))
            self.assertEqual(card, dict(art=avatar.identifier(blob), width=w, height=h, rows=rows, png=b64(blob)))
        for w, h in ((71, 96), (145, 192), (66, 192), (144, 191), (300, 192), (144, 2500), (0, 0)):
            with self.assertRaises(BridgeError):
                avatar.clean(make(w, h, pixels=b""))
        with self.assertRaises(BridgeError):
            avatar.inspect(b64(make()), art="0"*32)

    def test_palette_and_row_padding(self):
        palette = block(b"PLTE", b"\0\0\0\xaf\x45\x02") + block(b"tRNS", b"\0")
        for depth in (1, 2, 4, 8):
            width = 75
            stride = (width * depth + 7) // 8
            row = bytes([0, 1 << (8-depth)]) + bytes(stride-1)
            data = make(width, 100, depth, 3, palette, row * 100)
            self.assertEqual(avatar.clean(data)[0], data)
        for payload in (b"", b"\x00" + bytes(75), b"\x00\x02" + bytes(74)):
            with self.assertRaises(BridgeError):
                avatar.clean(make(75, 100, 8, 3, palette, payload * 100))

    def test_scanline_filters(self):
        prev = bytearray((32, 64, 39, 110))
        for i, raw in enumerate(((40, 55, 130, 160), (40, 15, 75, 30),
                                 (8, 247, 91, 50), (24, 3, 83, 40), (8, 247, 91, 30))):
            with self.subTest(filter=i):
                line = bytearray(raw)
                avatar._unfilter(line, prev, 1, i)
                self.assertEqual(line, bytearray((40, 55, 130, 160)))

    def test_strips_local_metadata_only(self):
        text = b"Author\0C:\\Private\\drawing.png"
        plain, meta = make(), make(extra=block(b"tEXt", text))
        self.assertEqual(avatar.inspect(b64(meta), importing=True), avatar.inspect(b64(plain)))
        with self.assertRaises(BridgeError):
            avatar.inspect(b64(meta))
        self.assertNotIn(text, base64.b64decode(avatar.inspect(b64(meta), importing=True)["png"]))

    def test_invalid_png_and_extra_data(self):
        sample = make()
        no_transparency = (b"\0" + b"\x10\x20\x30\xff"*144)*192
        for data in (b"", b"data:", sample[:-1], sample+b"\0", sample[:-4]+b"nope",
                     make(extra=block(b"acTL")), make(extra=block(b"XYZY")),
                     make(extra=block(b"PLTE", b"xx")), make(pixels=no_transparency),
                     make(pixels=(b"\0"+b"\0"*576)*192),
                     make(pixels=(b"\x05"+b"\0"*576)*192),
                     make(pixels=(b"\0"+b"".join(bytes((i, 0, 0, i)) for i in range(144)))*192),
                     make(stream=b"oops"), make(stream=zlib.compress(bytes(5_000_000))),
                     make(stream=zlib.compress(no_transparency)+zlib.compress(b"extra"))):
            with self.assertRaises(BridgeError):
                avatar.clean(data, importing=True)
        for value in (None, True, -5, {}, [], "data:image/png;base64,"+b64(sample), b64(sample)+"\n", "A"*62000):
            with self.assertRaises(BridgeError):
                avatar.inspect(value)

    def test_duo_sheets_match_their_source_and_keep_a_clear_border(self):
        catalog = schema.parse_index((ROOT / "market/index.v3.json").read_bytes())
        poses = set()
        for name in ("capybara", "astronaut"):
            pid = "yiqikan." + name
            package = ROOT / "market/packages" / pid / "1.0.0.yqk.json"
            manifest = schema.package(package.read_bytes())
            self.assertEqual(manifest, catalog[pid]["1.0.0"])
            self.assertEqual(manifest["permissions"], ["hall.avatar"])
            self.assertEqual(manifest["png"], b64(avatar_duo.draw(name)))
            info = avatar.inspect(manifest["png"])
            self.assertEqual((info["width"], info["height"], info["rows"]), (144, 576, 12))
            for row in range(12):
                for col in range(3):
                    with self.subTest(name=name, row=row, col=col):
                        tile = avatar_duo.frame(name, row, col)
                        self.assertEqual(tile[0], ["."] * 48)
                        self.assertEqual(tile[-1], ["."] * 48)
                        # Adjacent actors can both lean into a 34-pixel seat.
                        # Leave a further pixel on each side, even for props.
                        self.assertTrue(all(line[:8] == line[-8:] == ["."] * 8 for line in tile))
                        self.assertTrue(any(c != "." for c in tile[46][12:36]))
                        pixels = "".join("".join(line) for line in tile)
                        self.assertNotIn(pixels, poses)
                        poses.add(pixels)

    def test_quartet_sheets_match_their_source_and_stay_inside_their_tiles(self):
        catalog = schema.parse_index((ROOT / "market/index.v3.json").read_bytes())
        poses = set()
        for name in ("shiba", "redpanda", "penguin", "wizard"):
            pid = "yiqikan." + name
            package = ROOT / "market/packages" / pid / "1.0.0.yqk.json"
            manifest = schema.package(package.read_bytes())
            self.assertEqual(manifest, catalog[pid]["1.0.0"])
            self.assertEqual(manifest["permissions"], ["hall.avatar"])
            self.assertEqual(manifest["png"], b64(avatar_quartet.draw(name)))
            info = avatar.inspect(manifest["png"])
            self.assertEqual((info["width"], info["height"], info["rows"]), (144, 576, 12))
            for row in range(12):
                # Paws, light sticks and wands reach further out than a walk.
                edge = 8 if row < 4 else 5
                for col in range(3):
                    with self.subTest(name=name, row=row, col=col):
                        tile = avatar_quartet.frame(name, row, col)
                        self.assertEqual(tile[0], ["."] * 48)
                        self.assertEqual(tile[-1], ["."] * 48)
                        self.assertTrue(all(line[:edge] == line[-edge:] == ["."] * edge for line in tile))
                        # Feet stay on the floor. Only a shocked penguin hops.
                        if (name, row) != ("penguin", 9):
                            self.assertTrue(any(c != "." for c in tile[46][12:36]))
                        pixels = "".join("".join(line) for line in tile)
                        self.assertNotIn(pixels, poses)
                        poses.add(pixels)
                if row == 2:
                    left = [avatar_quartet.frame(name, 1, col) for col in range(3)]
                    right = [avatar_quartet.frame(name, 2, col) for col in range(3)]
                    self.assertEqual([[line[::-1] for line in tile] for tile in left], right)

    def test_warm_cinema_sheets_have_36_distinct_aligned_poses(self):
        catalog = schema.parse_index((ROOT / "market/index.v3.json").read_bytes())
        legacy = set()
        for filename in ("index.json", "index.v2.json"):
            legacy.update(schema.parse_index((ROOT / "market" / filename).read_bytes()))
        for name in ("tuanzi", "rongqiu", "fengtang", "mixiong"):
            pid = "yiqikan." + name
            with self.subTest(pid=pid):
                package = ROOT / "market/packages" / pid / "1.0.0.yqk.json"
                item = schema.package(package.read_bytes())
                self.assertEqual(item, catalog[pid]["1.0.0"])
                self.assertNotIn(pid, legacy)
                self.assertEqual(item["api"], {"min": 1, "max": 1})
                self.assertEqual(item["permissions"], ["hall.avatar"])
                self.assertLessEqual(len(base64.b64decode(item["png"])), 15 * 1024)
                # Inspect the decoded rows already used to make the market portrait.
                with patch.object(avatar, "_portrait", wraps=avatar._portrait) as portrait:
                    avatar.inspect(item["png"], preview_edge=48)
                lines, width, height, rows, depth, palette, *_ = portrait.call_args.args
                self.assertEqual((width, height, rows, depth), (126, 792, 12, 8))
                self.assertIsNotNone(palette)
                self.assertEqual({rgba[3] for rgba in palette}, {0, 255})
                colors = [rgba if rgba[3] else None for rgba in palette]
                self.assertLessEqual(len(set(colors) - {None}), 40)
                poses = set()
                for row in range(rows):
                    for col in range(3):
                        with self.subTest(row=row, col=col):
                            left, top = col * 42, row * 66
                            tile = tuple(tuple(colors[i] for i in line[left:left + 42])
                                         for line in lines[top:top + 66])
                            visible = [y for y, line in enumerate(tile) if any(line)]
                            self.assertTrue(visible)
                            self.assertEqual((visible[0], visible[-1]), (2, 64))
                            self.assertTrue(all(not line[0] and not line[-1] for line in tile))
                            poses.add(tile)
                self.assertEqual(len(poses), 36)

    def test_wire_budget(self):
        png = b64(bytes(avatar.MAX_BYTES))
        self.assertLess(len(encode(dict(t="look", look={"art":"1"*32,"kind":"own","hue":240}, png=png))), 65536)


if __name__ == "__main__":
    unittest.main()
