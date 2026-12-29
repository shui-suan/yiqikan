"""Draw a pixel avatar sheet. Python 3.10+, no image library.

The default conductor has four rows of walking frames. Each symbol is a
2x2 block, a dot is transparent and the right view mirrors the left.
The guest sheets in avatar_duo.py and avatar_quartet.py include all eight reactions.

python -B tools/avatar_example.py pilot.png
python -B tools/avatar_example.py guest.png --character capybara
"""
import argparse
import binascii
from pathlib import Path
import struct
import sys
import zlib

COLORS = {
    ".": "00000000", "#": "221d38", "W": "fff5db", "w": "ebc391",
    "o": "ed8737", "O": "ffc268", "r": "c03f40", "R": "ff6951",
    "p": "ff9b95", "b": "244060", "B": "28698a", "a": "50b7bc",
    "g": "ffdb59", "G": "ffffaf", "*": "ffffff",
}

# One half of each centered, symmetric view, from the left edge to the nose.
FRONT = """
........####
......##aaBB
.....#aBBBBg
...###BBBbgG
...#o#bbbbbg
...#O#######
...#Oo#bbbbb
...#OWW#####
...#OWWWWWWW
..#oWW##WWWW
..#WWW#*WWW#
..#Wpp##WWWw
..#WWWWWWW#w
...#wwWWWWWW
....##wwwwww
.....#RRRRrr
....#o##rrrr
....#W#BbBBB
....#w#BbbBg
.....##bbbBb
......#bbbBg
......######
......#OWWw#
......######
"""

BACK = """
........####
......##aaBB
.....#aBBBBB
...###BBBBBB
...#o#bbbbbb
...#O#######
...#OoooOOOO
...#OoooOOoo
...#oOoOOOoo
..#oOOOOOOOO
..#OOOOOOOOO
..#OOWOOOOOW
..#WWWWWWWWW
...#wwWWWWWW
....##wwwwww
.....#RRRRrr
....#o##rrRg
....#W#BbbRr
....#w#BBbRr
.....##BbbbB
......#bbbbb
......######
......#OWWw#
......######
"""

LEFT = """
.......########
.....##aaBBBBBB##
....#ggBBBBBBBBBB#
....#gGBbbb#o#BBB#
.....#bbbbb#Oo#bb#
...#########OOo##
..#bbbbbb#ooOOO#
...######WWoooO#
....#WWWWWWWOoOO#
...#WW##WWWWWOOO#
..#WWW#*WWWWWWOO#
..##pp##WWWWWOOO#
..#WWWWWWWWWWWW#
...#wwwwWWWWww#
....###wwwww##
.....#RRRRRRR##
.....#rrr#rrRRr#
.....#gBB#W#BrR#
.....#bBb#W#B##..
.....#gbb#w#b#
.....#bbbbbBb#
.....#########
.....#WWw#WWw#
.....#########
"""


def frame(row, col):
    view = [FRONT, LEFT, LEFT, BACK][row].strip("\n").splitlines()
    pixels = []
    for y, line in enumerate(view):
        left = line.rstrip()
        if row in (0, 3):
            assert len(left) == 12
            line = left + left[::-1]
        else:
            line = left.ljust(24, ".")
        if col != 1 and row in (0, 1, 2) and 9 <= y <= 11:
            # Blink. Preserve the face outline and the cheek pixels.
            if y == 9:
                line = line.replace("WW##", "WWWW").replace("##WW", "WWWW")
            elif y == 10:
                line = line.replace("#*", "##").replace("*#", "##")
            else:
                line = line.replace("pp##", "ppWW").replace("##pp", "WWpp")
        if row == 2:
            line = line[::-1]
        pixels.append(list(line))
    assert len(pixels) == 24 and all(len(line) == 24 for line in pixels)
    # The lantern and tail sway independently of the centered feet.
    x = (17, 18, 19)[col] if row != 2 else (2, 3, 4)[col]
    for y, band in enumerate((".##.", "#OO#", "#ww#", "#oo#", "#WW#", "####"), 16):
        for n, c in enumerate(band):
            if pixels[y][x+n] == ".":
                pixels[y][x+n] = c
    edge = 9 if row == 2 else (14 if row == 1 else 16)
    for y in (20, 21, 22):
        for i in range(min(edge, x + 1), max(edge, x + 2) + 1):
            if pixels[y][i] == ".":
                pixels[y][i] = "o" if y == 21 else "#"
    if row == 0:
        x = (0, 1, 2)[col]
        for i in range(x + 2, 5):
            if pixels[17][i] == ".":
                pixels[17][i] = "#"
        for y, band in enumerate((".##.", "#gg#", "#gG#", "#oO#", ".##."), 17):
            for n, c in enumerate(band):
                if pixels[y][x+n] == ".":
                    pixels[y][x+n] = c
    return pixels


def block(tag, data):
    checksum = binascii.crc32(tag + data)
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", checksum)


def draw():
    # 2× nearest-neighbor pixels. An 8-bit palette keeps the file tiny.
    raw = bytearray()
    palette = list(COLORS)
    for row in range(4):
        strip = [frame(row, col) for col in range(3)]
        for y in range(24):
            line = [palette.index(c) for image in strip for c in image[y] for _ in range(2)]
            raw.extend(bytes([0] + line) * 2)
    header = struct.pack(">IIBBBBB", 144, 192, 8, 3, 0, 0, 0)
    rgb = b"".join(bytes.fromhex(color[:6]) for color in COLORS.values())
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", header) + block(b"PLTE", rgb)
            + block(b"tRNS", b"\0") + block(b"IDAT", zlib.compress(bytes(raw), 9))
            + block(b"IEND", b""))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("output", type=Path)
    cli.add_argument("--character", default="conductor",
                     choices=("conductor", "capybara", "astronaut", "shiba", "redpanda", "penguin", "wizard"))
    args = cli.parse_args()
    if args.character == "conductor":
        image = draw()
    else:
        # Also work in isolated mode (-I), where tools/ is not on sys.path.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import avatar_duo
        import avatar_quartet
        source = avatar_quartet if args.character in avatar_quartet.CAST else avatar_duo
        image = source.draw(args.character)
    try:
        with args.output.open("xb") as f:
            f.write(image)
    except FileExistsError:
        cli.error("output already exists, choose a new PNG name")
