"""Draw the two original 48px cinema guests, using only Python 3.10+.

python tools/avatar_duo.py capybara capybara.png
python tools/avatar_duo.py astronaut astronaut.png

The painter works in whole pixels. Allow a pixel for vertical clearance and
eight on either side: a 34-pixel seat can sway one pixel in each direction.
"""
import argparse
from pathlib import Path
import struct
import zlib

from avatar_example import block

ROWS = ("front", "left", "right", "back", "laugh", "clap", "cheer",
        "heart", "popcorn", "shock", "hide", "cry")
SIZE = 48
PAINT = {
    ".": "000000", "#": "352035", "k": "291b27", "*": "ffffff",
    # Toasted coat, muzzle, ears
    "b": "744034", "c": "ac5935", "t": "d98344", "T": "efa659",
    "F": "ffcb7b", "f": "ffe1a4", "m": "884432", "M": "a55a39",
    # Mandarin, scarf and pennants
    "g": "194247", "s": "147273", "S": "22b69a", "L": "6ee6ad",
    "i": "76b73f", "I": "d9ef5d", "o": "e4401e", "O": "ff831d",
    "y": "ffc22c", "Y": "fff397", "W": "fff6d6",
    # Helmet, glass, spacesuit
    "n": "171632", "v": "32326a", "V": "5754a2", "p": "987cdd",
    "a": "404e86", "u": "7791bf", "U": "aec9e8", "w": "e3f6ff",
    "d": "13709f", "D": "3ac6ef", "A": "7dfff4", "l": "c4fff6",
    # Expressions
    "r": "a22c4c", "R": "fa435a", "P": "ff94a1", "X": "ffd0cc",
}
# Stair steps at the corners of the silhouette, measured from the outside.
CORNERS = ((), (1,), (2, 1), (3, 1, 1), (4, 2, 1, 1), (5, 3, 2, 1, 1),
           (6, 4, 2, 2, 1, 1), (7, 5, 3, 2, 2, 1, 1),
           (8, 5, 4, 3, 2, 1, 1, 1), (9, 6, 4, 3, 2, 2, 1, 1, 1))


class Tile:
    def __init__(self):
        self.pixels = [["."] * SIZE for _ in range(SIZE)]
        self.dx = self.dy = 0

    def box(self, x, y, w, h, color, radius=0):
        corner = CORNERS[radius]
        for j in range(h):
            k = min(j, h - j - 1)
            inset = corner[k] if k < radius else 0
            left, top = x + self.dx + inset, y + self.dy + j
            right = x + self.dx + w - inset
            if not (0 < top < SIZE - 1 and 8 <= left < right <= SIZE - 8):
                raise ValueError(f"stroke outside tile or empty: {(left, top, right)}")
            self.pixels[top][left:right] = [color] * (right - left)

    def stamp(self, x, y, *rows):
        for j, row in enumerate(rows):
            for i, color in enumerate(row):
                if color != ".":
                    self.box(x + i, y + j, 1, 1, color)

    def stroke(self, start, end, width, color):
        x, y = start
        dx, dy = end[0] - x, end[1] - y
        steps = max(abs(dx), abs(dy), 1)
        for t in range(steps + 1):
            self.box(x + round(dx*t/steps) - width//2, y + round(dy*t/steps) - width//2,
                     width, width, color, width//3)


def sparkle(d, x, y, color="Y"):
    d.box(x - 2, y, 5, 1, color)
    d.box(x, y - 2, 1, 5, color)
    d.box(x, y, 1, 1, "*")


def mandarin(d, sway):
    d.stamp(17 + sway, 3,
            "........######",
            "......##gLIIi#",
            "....###gLiii#",
            "..##yyogggg###",
            ".#yyOOOOOOOOo#",
            "#yWWyOOOOOOOOo#",
            "#yWyOOOOOOOOOo#",
            "#yOOOOOOOOOOoo#",
            ".#OOOOOOOOooo#",
            "..##ooooooo##",
            "....#######")


def capy_head(d, pose, step):
    side, back = pose == "left", pose in ("back", "cheer")
    # Ears sit behind the head but in front of the edge of the orange.
    for x in ([26] if side else [10, 30]):
        d.stamp(x, 7, "..####", ".#bTTb#.", "#bFFTTb#", "#Tmbbbt#",
                "#Tmbkbt#", "#tmbbbt#", ".#tbbt#.", "..####..")
    if side:
        d.box(11, 11, 27, 20, "#", 7)
        d.box(12, 12, 25, 18, "t", 6)
        d.box(13, 12, 22, 15, "T", 6)
        d.box(6, 17, 26, 14, "#", 5)
        d.box(7, 18, 28, 12, "t", 5)
        d.box(8, 18, 26, 10, "T", 4)
        d.box(13, 17, 15, 2, "T")
        d.box(12, 17, 1, 1, "t")
        d.box(6, 20, 12, 10, "m", 3)
        d.box(7, 20, 11, 8, "M", 3)
        d.stamp(6, 19, "..###", ".#kkkb", "#kkkbb", "#bb", "#b",
                "#b", "#bb", "#bbkkk", ".#kkk", ".##b", "...##")
        d.box(13, 30, 14, 1, "#")
        d.stamp(18, 18, ".bbbb.", "kkkkkk", ".kkkk.", "......", "...PPP", "..PPPP")
        d.stamp(13, 15, "...FFF", ".FFF")
        d.stamp(28, 10, "bbbbt#", "bkbtt#", "bbbtt#", "bttt#", "ttt#")
        d.stamp(30, 24, "t..t", ".t.")
        mandarin(d, step - 2)
        return

    d.box(8, 10, 32, 21, "#", 8)
    d.box(9, 11, 30, 19, "c", 7)
    d.box(9, 11, 29, 18, "t", 7)
    d.box(10, 11, 26, 16, "T", 6)
    d.stamp(11, 13, "...FFFF", ".FFFF", ".FF")
    d.stamp(13, 11, "bbb", "bbt", "tt")
    d.stamp(32, 11, "bbb", "tbb", ".tt")
    mandarin(d, step)
    if back:
        d.stamp(13, 21, "..t......t......t", "t......tt.....tt", ".tt........tt")
        d.stamp(19, 25, "t......t", "...tt")
        return
    for x in (11, 31):
        d.box(x, 22, 6, 2, "P", 1)
        d.stamp(x+1, 22, "X.X")
    d.box(16, 19, 16, 11, "m", 4)
    d.box(16, 19, 15, 9, "M", 4)
    d.stamp(19, 20, ".kkk..kkk.", "kkkb..bkkk", "kk......kk", "....bb....")
    if pose == "laugh":
        d.box(19, 24, 10, 4 + step, "k", 1)
        d.box(21, 25 + step, 6, 2, "R", 1)
        d.box(22, 25 + step, 4, 1, "P")
    elif pose in ("shock", "popcorn"):
        d.box(21, 24, 6, 5, "k", 2)
        d.box(23, 27, 2, 1, "P")
    else:
        d.stamp(18, 24, ".....kk", "k...kkkk...k", ".kkk....kkk")
    eyes(d, pose, step, False)


def eyes(d, pose, step, space):
    color, y = ("A", 19) if space else ("k", 19)
    for side in (-1, 1):
        x = 24 + side * (6 if space else 9) - 3
        if pose == "hide" and (step < 1 or side < 0):
            continue
        if pose == "heart":
            d.stamp(x, y - 3, ".RR.RR.", "RXPPRRR", "RPRRRRR", ".RRRRR.",
                    "..RRR..", "...R...")
        elif pose in ("laugh", "clap"):
            for j, glyph in enumerate(("..xx..", ".xxxx.", "xx..xx", "x....x")):
                d.stamp(x, y - 3 + j, glyph.replace("x", color))
        elif pose == "shock":
            d.box(x, y - 3, 6, 6, "l" if space else "W", 2)
            d.box(x + 2, y - 1, 2, 3, "n" if space else "k")
        elif pose == "cry":
            d.box(x, y, 6, 2, color)
            d.box(x + (0 if side < 0 else 4), y - 2, 2, 2, color)
        elif space:
            d.box(x + 1, y - 3, 4, 7, "d", 1)
            d.box(x + 1, y - 3, 4, 6, "A", 1)
            d.box(x + 2, y - 3, 2, 3, "*")
        elif pose in ("hide", "popcorn"):
            d.stamp(x + 1, y - 3, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
        else:
            d.stamp(x, y - 3, ".tttt.", "......", "kkkkkk", ".kkkk.")


def receiver(d, x):
    d.box(x, 14, 7, 11, "n", 2)
    d.box(x + 1, 15, 5, 9, "u", 1)
    d.box(x + 1, 15, 4, 7, "w", 1)
    d.box(x + 2, 17, 3, 5, "o", 1)
    d.box(x + 2, 17, 2, 3, "y")


def space_head(d, pose, step):
    side, back = pose == "left", pose in ("back", "cheer")
    # The beacon stays on the same side of the helmet when seen from behind.
    antenna = 13 if back else 34
    d.box(antenna - 1, 6, 3, 8, "n")
    d.box(antenna, 6, 1, 7, "u")
    d.stamp(antenna - 3 + step, 2, "..nnn", ".nooon", "noWyyon",
            "noyOOon", "noOOoon", ".nooon", "..nnn")
    d.box(8, 6, 32, 25, "n", 9)
    d.box(9, 7, 30, 23, "u", 8)
    d.box(9, 7, 29, 21, "U", 8)
    d.box(10, 7, 26, 18, "w", 8)
    d.stamp(14, 8, "...*********", "****")
    if back:
        for x in (8, 33):
            receiver(d, x)
        d.box(14, 16, 20, 11, "u", 4)
        d.box(15, 17, 18, 9, "U", 3)
        d.box(15, 17, 18, 7, "w", 3)
        # The flight patch is a ringed planet.
        d.stamp(17, 17, ".....VVVV", "....VppppV..y", "...VpPPPppVy",
                "...VPPpppyy", "..yyppyyyVV", "yyyyyyVVV", "y....VVV")
        return
    if side:
        receiver(d, 32)
    x, width = (8, 20) if side else (9, 30)
    d.box(x, 11, width, 18, "n", 6)
    d.box(x + 1, 12, width - 2, 16, "v", 5)
    d.box(x + 1, 13, width - 2, 14, "V", 5)
    d.box(x + 1, 14, width - 2, 12, "v", 5)
    d.box(x + 2, 15, width - 4, 10, "n", 4)
    d.stamp(x + 2, 12, "....pppp", "..ppp", ".pww", "pwV", "p")
    d.stamp(x + width - 9, 23, "......V", ".....Vp", "...Vpp", "pppp")
    if side:
        d.stamp(12, 16, ".ll", "lAA", "lAA", "AAA", "AAA", ".Ad")
        d.stamp(16, 22, ".PPP", "PPPP")
        sparkle(d, 22, 17, "p")
        d.stamp(30, 15, "...nnnn", ".nnwwUUn", "nwwUUUUn", "nwUyyoUn",
                "nUUoOoUn", ".nUooUn", "..nUUn", "...nn")
        return
    for edge in (8, 36):
        d.stamp(edge, 15, ".nn.", "nwwn", "nyyn", "nyOn", "nOon", "nOon", "noon", "nuun", ".nn.")
    eyes(d, pose, step, True)
    for x in (13, 31):
        d.stamp(x, 22, "P.PP")
    if pose in ("laugh", "heart", "clap"):
        d.stamp(21, 21, "A....A", ".llll.", "..AA..")
        if pose == "laugh":
            d.box(22, 23, 4, 2 + step, "P", 1)
    elif pose in ("shock", "popcorn"):
        d.box(22, 21, 4, 4, "A", 1)
        d.box(23, 22, 2, 2, "n")
    elif pose == "cry":
        d.stamp(21, 22, "..AA", ".AllA", "A....A")
    else:
        d.stamp(21, 21, "A....A", ".AAAA.")


def suit(d, pose, step, space):
    side, back = pose == "left", pose in ("back", "cheer")
    walk = step if pose in ROWS[:4] else 0
    # Alternate the supporting foot. Keep the ground line fixed on row 46.
    for sign in (-1, 1):
        lift = int(sign == walk) * (2 if space else 1)
        stride = 4 + 3 * abs(walk) if side else 6 + abs(walk)
        x = 20 + sign * stride
        y = 40 - lift
        d.box(x, y, 8, 7, "n" if space else "#", 2)
        d.box(x + 1, y + 1, 6, 5, "u" if space else "c", 1)
        d.box(x + 1, y + 2, 6, 2, "w" if space else "t", 1)
        if space:
            d.box(x + 1, y + 4, 6, 1, "a")
        else:
            d.stamp(x + 1, y + 4, "tTbtTt", ".tbt.")
    if space:
        d.box(13, 27, 22, 16, "n", 5)
        d.box(14, 28, 20, 14, "u", 4)
        d.box(15, 28, 18, 11, "w", 3)
        d.box(15, 39, 18, 2, "a")
        d.box(14, 29, 20, 4, "o", 1)
        d.box(15, 30, 18, 2, "O")
        x = 27 if side else 17
        if back or side:
            w = 10 if side else 14
            d.box(x, 29, w, 14, "n", 2)
            d.box(x + 1, 30, w - 2, 12, "u", 1)
            d.box(x + 1, 30, w - 2, 10, "w", 1)
            d.box(x + 2, 32, w - 4, 5, "a", 1)
            d.box(x + 3, 33, w - 6, 1, "A")
            d.box(x + 3, 35, w - 6, 1, "D")
            d.box(x + 3, 38, w - 6, 2, "O")
        else:
            d.box(18, 33, 12, 6, "a", 1)
            d.stamp(19, 34, "AAAddd..yy", "dddAAA..OO", "........RR", "U.U.U.U.RR")
            d.box(22, 39, 4, 2, "Y")
    else:
        d.box(11, 27, 26, 17, "#", 6)
        d.box(12, 28, 24, 15, "c", 5)
        d.box(13, 28, 22, 13, "t", 4)
        d.box(14, 29, 18, 11, "T", 4)
        if not back:
            d.box(13 if side else 17, 31, 9 if side else 14, 11, "F", 4)
        d.box(11, 27, 26, 7, "g", 3)
        d.box(12, 28, 24, 5, "s", 2)
        d.box(13, 29, 22, 3, "S", 1)
        d.box(16, 31, 12, 1, "L")
        if side or back:
            x = 30 if side else 21
            d.stamp(x, 30, "..gggg", ".gLSSSg", "gLSSSSg", "gSSssg",
                    ".gSSSsg", ".gSSSSSg", "gSSgSSSg", "gsSggLLg", ".gg..gg")
        else:
            d.stamp(21, 31, ".gggg.", "gyYYyg", "gYWWyg", "gyyyog", ".gggg.")


def arm(d, start, hand, space, lift=False):
    line = "n" if space else "#"
    for width, color in ((7, line), (5, "u" if space else "c"),
                         (3, "w" if space else "T")):
        d.stroke(start, hand, width, color)
    x, y = hand
    if lift and space:
        d.box(x - 2, y + 3, 5, 2, "o")
        d.box(x - 2, y + 3, 4, 1, "y")
    d.box(x - 4, y - 4, 8, 8, line, 2)
    d.box(x - 3, y - 3, 6, 6, "u" if space else "b", 2)
    d.box(x - 3, y - 3, 6, 5, "w" if space else "t", 2)
    d.stamp(x - 2, y - 2, "**.*" if space else "FF.F")
    d.stamp(x - 2, y + 1, "U.U." if space else "b.b.")


def corn(d):
    d.stamp(17, 27, "..###...####", ".#WWy###WYYW#",
            ".#WWWyW#WWWW#", "#WWyWWWYYWWWW#", "#YWWWyWWWyWWY#",
            "#RRRWWRRWWRRR#", "#PrRWWRRWWRrP#", ".#RrWWRRWWrR#",
            ".#RRWWRRWWRR#", ".#RRWWRRWWRR#", ".#RRWWRRWWRR#",
            "..#rXXrrXXr#..", "...########")


def gesture(d, pose, step, space):
    if pose == "left":
        arm(d, (24, 34), (24 - 4*step, 38 - abs(step)), space)
        return

    if pose == "heart":
        if step < 0:
            d.stamp(20, 30, ".rr..rr.", "rPXrrPPr", "rRPPRRRr", ".rRRRRr.",
                    "..rRRr..", "...rr...")
        else:
            d.stamp(16, 28 - step, "..rrrr....rrrr..", ".rPPPPr..rPPPPr.",
                    "rPPWWPPrrPPRRRRr", "rPWWPRRRRRRRRRRr",
                    "rPWPRRRRRRRRRRRr", "rPPRRRRRRRRRRRRr", ".rRRRRRRRRRRRRr.",
                    "..rRRRRRRRRRRr..", "...rRRRRRRRrr...", "....rRRRRRrr....",
                    ".....rRRRrr.....", "......rRrr......", ".......rr.......")
    if pose == "popcorn":
        corn(d)
    if pose == "clap":
        for offset in (-1, 1):
            if step >= 0:
                sparkle(d, 24 + offset*(11 + step*2), 29 - step*2)
    if pose == "shock":
        d.stamp(8, 3 + step, ".rrr", "ryYYr", "ryYYr", "ryyyr", "ryyyr",
                ".ryr", ".rrr", "....", ".ryr", ".rrr")
        sparkle(d, 37, 10 - step)
    for sign in (-1, 1):
        shoulder = (24 + 10*sign, 35)
        walk = sign * step
        hand = 24 + sign*(11 + walk), 38 + walk
        if pose == "cheer":
            # Raise one stick as the other falls, allowing room for both ears.
            hand = (24 + sign*12, 23 - 4*walk)
            end = hand[0] + sign, hand[1] - 11
            d.stroke(hand, end, 5, "n" if space else "#")
            d.stroke(hand, end, 3, "S" if sign < 0 else "R")
            d.stroke(hand, end, 1, "l" if sign < 0 else "X")
            sparkle(d, *end, "A" if sign < 0 else "P")
        elif pose == "laugh":
            hand = 24 + sign*(10 + step*2), 33 - step*4
            sparkle(d, 24 + sign*13, 9 - step*3)
        elif pose == "clap":
            hand = 24 + sign*(12, 4, 5)[step+1], 33 - step*2
        elif pose == "heart":
            hand = 24 + sign*9, 36 - step*2
            if step >= 0:
                sparkle(d, 24 + sign*13, 33 - step*4, "X")
        elif pose == "popcorn":
            hand = (15, 36) if sign < 0 else ((32, 33), (32, 30), (30, 25))[step+1]
        elif pose == "shock":
            hand = 24 + sign*12, 26 - step
        elif pose == "hide":
            peek = step == 1 and sign > 0
            hand = 24 + sign*(7 if space else 9), (28 if peek else 20 + step)
        elif pose == "cry":
            hand = 24 + sign*11, 32 - step
        arm(d, shoulder, hand, space, hand[1] < 32)
        if pose == "cry":
            x = 24 + sign*(6 if space else 9) - 2
            d.box(x, 21 + step, 4, 8 + sign*step*2, "d", 1)
            d.box(x + 1, 21 + step, 3, 7 + sign*step*2, "D", 1)
            d.box(x + 1, 21 + step, 1, 5, "w")
            d.stamp(22 + sign*14, 24 + (step*3*sign), ".DD.", ".DD.", "DwwD",
                    "DwDD", ".DD.")
    if pose == "popcorn":
        x, y = ((27, 28), (28, 25), (23, 21 if space else 23))[step+1]
        d.stamp(x, y, ".yyy", "yWWWy", "yWWYy", ".yyy")


def frame(character, row, col):
    space = character == "astronaut"
    pose, step = ROWS[row], col - 1
    mirror = pose == "right"
    if mirror:
        pose = "left"
    d = Tile()
    suit(d, pose, step, space)
    if pose in ROWS[:4]:
        d.dy = abs(step)
    elif pose in ("laugh", "clap", "cry"):
        d.dy = -step if pose != "cry" else step
    elif pose in ("hide", "shock"):
        d.dy = step
    if pose == "left" and not space:
        d.dx = 2  # center the long muzzle over the supporting feet
    (space_head if space else capy_head)(d, pose, step)
    d.dx = d.dy = 0
    gesture(d, pose, step, space)
    return [line[::-1] for line in d.pixels] if mirror else d.pixels


def draw(character):
    indices = {".": 0}
    raw = bytearray()
    for row in range(len(ROWS)):
        tiles = [frame(character, row, col) for col in range(3)]
        for y in range(SIZE):
            raw.append(0)
            for tile in tiles:
                raw.extend(indices.setdefault(c, len(indices)) for c in tile[y])
    header = struct.pack(">IIBBBBB", 3*SIZE, len(ROWS)*SIZE, 8, 3, 0, 0, 0)
    rgb = b"".join(bytes.fromhex(PAINT[c]) for c in indices)
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", header) + block(b"PLTE", rgb)
            + block(b"tRNS", b"\0") + block(b"IDAT", zlib.compress(bytes(raw), 9))
            + block(b"IEND", b""))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("character", choices=("capybara", "astronaut"))
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    image = draw(args.character)
    with args.output.open("xb") as target:
        target.write(image)
