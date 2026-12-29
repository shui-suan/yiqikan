"""Draw four more original 48px cinema guests, using only Python 3.10+.

python tools/avatar_quartet.py shiba shiba.png
python tools/avatar_quartet.py redpanda redpanda.png
python tools/avatar_quartet.py penguin penguin.png
python tools/avatar_quartet.py wizard wizard.png

Shapes are sets of whole pixels, so every edge is hard. A pixel stays clear
above and below each tile. The sides keep eight pixels clear while walking and
at least five in the reactions, where raised paws and props need the room.
"""
import argparse
from pathlib import Path
import struct
import zlib

from avatar_example import block

ROWS = ("front", "left", "right", "back", "laugh", "clap", "cheer",
        "heart", "popcorn", "shock", "hide", "cry")
SIZE = 48
GRID = [(x, y) for y in range(SIZE) for x in range(SIZE)]


def oval(cx, cy, rx, ry, n=2.0):
    """Superellipse. n=2 is an ellipse and larger values are boxier."""
    return {(x, y) for x, y in GRID
            if abs((x + .5 - cx) / rx) ** n + abs((y + .5 - cy) / ry) ** n <= 1}


def poly(*points):
    inside = set()
    for x, y in GRID:
        px, py, hit = x + .5, y + .5, False
        for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
            if (ay > py) != (by > py) and px < ax + (bx - ax) * (py - ay) / (by - ay):
                hit = not hit
        if hit:
            inside.add((x, y))
    return inside


def bar(a, b, w0, w1=None):
    """A rounded limb from a to b. It may taper from w0 to w1."""
    w1 = w0 if w1 is None else w1
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx*dx + dy*dy or 1
    out = set()
    for x, y in GRID:
        t = max(0, min(1, ((x + .5 - a[0])*dx + (y + .5 - a[1])*dy) / size))
        if (x + .5 - a[0] - dx*t)**2 + (y + .5 - a[1] - dy*t)**2 <= ((w0 + (w1 - w0)*t)/2)**2:
            out.add((x, y))
    return out


def rect(x, y, w, h):
    return {(x + i, y + j) for i in range(w) for j in range(h)}


def move(mask, dx, dy):
    return {(x + dx, y + dy) for x, y in mask}


def flip(mask):
    return {(SIZE - 1 - x, y) for x, y in mask}


def pair(mask):
    return mask | flip(mask)


def around(mask):
    """The four-connected ring outside a mask. Corners stay thin."""
    return {(x + i, y + j) for x, y in mask for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1))} - mask


class Tile:
    def __init__(self):
        self.px = {}
        self.dx = self.dy = 0

    def put(self, mask, color):
        for x, y in mask:
            self.px[x + self.dx, y + self.dy] = color

    def part(self, mask, base, light=None, dark=None, line="#"):
        """Outline a shape, then light it from the upper left."""
        self.put(around(mask), line)
        self.put(mask, base)
        if dark:
            self.put(mask - move(mask, -1, -1), dark)
        if light:
            self.put(mask & move(mask, 1, 1) - move(mask, 2, 2), light)

    def stamp(self, x, y, *rows, clip=None):
        for j, row in enumerate(rows):
            for i, color in enumerate(row):
                if color != "." and (clip is None or (x + i, y + j) in clip):
                    self.px[x + i + self.dx, y + j + self.dy] = color

    def twin(self, x, y, *rows):
        """Stamp once on the left and mirrored on the right."""
        self.stamp(x, y, *rows)
        self.stamp(SIZE - x - max(map(len, rows)), y,
                   *(row.ljust(max(map(len, rows)), ".")[::-1] for row in rows))


def spark(d, x, y, color="H", core="*"):
    d.stamp(x - 2, y - 2, "..%s.." % color, ".....", "%s.%s.%s" % (color, core, color), ".....", "..%s.." % color)
    d.stamp(x - 1, y - 1, ".%s." % color, color + core + color, ".%s." % color)


# Where the paws go: (left, right) for each of the three frames.
# Offsets are measured from the centre line and from the top of the tile.
HANDS = {
    "front": (((11, 39), (11, 37)), ((11, 38), (11, 38)), ((11, 37), (11, 39))),
    "back": (((11, 39), (11, 37)), ((11, 38), (11, 38)), ((11, 37), (11, 39))),
    "laugh": (((9, 36), (9, 36)), ((10, 34), (10, 34)), ((11, 31), (11, 31))),
    "clap": (((9, 36), (9, 36)), ((4, 34), (4, 34)), ((3, 32), (3, 32))),
    "cheer": (((14, 26), (14, 20)), ((14, 23), (14, 23)), ((14, 20), (14, 26))),
    "heart": (((7, 38), (7, 38)), ((8, 39), (8, 39)), ((8, 37), (8, 37))),
    "popcorn": (((9, 40), (7, 33)), ((9, 40), (10, 31)), ((9, 40), (8, 28))),
    "shock": (((14, 27), (14, 27)), ((14, 25), (14, 25)), ((14, 26), (14, 26))),
    "hide": (((7, 22), (7, 22)), ((7, 21), (7, 21)), ((7, 21), (8, 28))),
    "cry": (((11, 31), (11, 32)), ((11, 30), (11, 30)), ((11, 32), (11, 31))),
}


def heart(d, y, big):
    """A glossy heart on the centre line."""
    if not big:
        d.stamp(19, y, ".###..###.", "#PPR##PRR#", "#PRRRRRRr#", ".#RRRRRr#.", "..#RRRr#..",
                "...#Rr#...", "....##....")
        return
    d.stamp(16, y, "..####....####..", ".#PPPR#..#PPRR#.", "#PVVPRR##PPRRRR#", "#PVPRRRRRRRRRRR#",
            "#PPRRRRRRRRRRRr#", "#PRRRRRRRRRRRRr#", ".#RRRRRRRRRRRr#.", "..#RRRRRRRRRr#..",
            "...#RRRRRRRr#...", "....#RRRRRr#....", ".....#RRRr#.....", "......#Rr#......", ".......##.......")


def bucket(d, x=17, y=29):
    d.stamp(x, y, "...###..###...", "..#HV###HVV#..", ".#VVVHVVVHVV#.", "#HVGVVHVVGVVV#", "#VVVHVVVHVVHV#",
            "#PRRVVRRVVRRr#", "#PRRVVRRVVRRr#", ".#RRVVRRVVRr#.", ".#PRVVRRVVRr#.", ".#PRVVRRVVRr#.",
            ".#PRVVRRVVRr#.", ".#RRVVRRVVrr#.", "..##########..")


def kernel(d, x, y):
    d.stamp(x, y, ".###.", "#HVV#", "#VVG#", "#HGG#", ".###.")


def stick(d, hand, lean, tone):
    """A light stick in a raised paw, with a pale core and a glint at the tip."""
    base, tip = (hand[0], hand[1] - 2), (hand[0] + lean, hand[1] - 13)
    d.part(bar(base, tip, 3), tone)
    d.put(bar((base[0], base[1] - 2), (tip[0], tip[1] + .5), 1.2), "V")


def alarm(d, x, y):
    d.stamp(x, y, ".##.", "#PR#", "#PR#", "#RR#", "#Rr#", ".##.", "#PR#", ".##.")


def glints(d, pose, step, head=7, paws=30):
    """Sparkles beside a laugh, a clap or a heart. They start on frame two."""
    if step < 0 or pose not in ("laugh", "clap", "heart"):
        return
    if pose == "heart":
        spark(d, 9 - step, 31 - 3*step, "P", "V")
        spark(d, 38 + step, 29 - 2*step, "P", "V")
        return
    y = (head if pose == "laugh" else paws) - 2*step
    spark(d, 8 - step, y)
    spark(d, 39 + step, y)


def tears(d, x, y, step, length=7):
    """Streams under both eyes. Their lengths swap from frame to frame."""
    for sign in (-1, 1):
        n = length + (step * sign)
        left = x if sign < 0 else SIZE - x - 3
        for j in range(n):
            d.stamp(left, y + j, "DAd" if j % 3 else "AVD")
        d.stamp(left - (sign < 0), y + n, "DDAd" if sign < 0 else "dADD")


# --- shiba with headphones -------------------------------------------------

SHIBA = {
    "#": "3a1c2a", "k": "241220", "*": "ffffff",
    "c": "a8482a", "o": "d8722f", "O": "f0953f", "Y": "ffbd6b",            # coat
    "w": "e0b28f", "W": "fbe4c8", "V": "fff7e8",                            # urajiro, the cream mask
    "n": "1d2452", "b": "2f4bab", "B": "4f7cec", "L": "a5ccff", "e": "6ff3e2",   # headphones
    "r": "a5213c", "R": "e8434f", "P": "ff8f86", "p": "ffab98", "t": "ff6f86",
    "g": "b8701e", "G": "ffc53a", "H": "fff2a6",
    "d": "2e6fc4", "D": "56b4f5", "A": "b5ecff",                             # tears
}


def shiba_paw(d, hand, toes=True):
    x, y = hand
    d.part(oval(x, y, 3.6, 3.4, 2.4), "W", "V", "w")
    if toes:
        d.stamp(round(x) - 2, round(y) + 1, "w.w")


def shiba_arm(d, a, hand, toes=True):
    d.part(bar(a, hand, 5.4, 4.6), "O", "Y", "o")
    shiba_paw(d, hand, toes)


def shiba_tail(d, view, wag):
    if view == "back":
        ring = oval(24 + wag, 36, 5.4, 5)
        d.part(ring, "O", "Y", "o")
        d.put(oval(24.6 + wag, 36.8, 3, 2.7), "W")
        d.put(oval(24.2 + wag, 36.4, 1.6, 1.4), "V")
        d.stamp(22 + wag, 34, "cc...", "c....", ".....", "....c", "..cc.")
        return
    ring = oval(34.2 + wag * .7, 32.6, 3.9, 4.4)
    d.part(ring, "O", "Y", "o")
    d.put(oval(33.6 + wag * .7, 33.6, 2.2, 2.6), "W")


def shiba_ear(d, drooped=False):
    if drooped:                                   # flat to the sides, like wings
        ear = poly((11, 15.6), (6.2, 11), (7, 9.2), (18.6, 9.6))
        inner = poly((11.4, 14), (8.4, 11.2), (15, 11))
    else:
        ear = poly((10.6, 15), (11.2, 3.4), (13, 2.8), (20.2, 11.5))
        inner = poly((12.4, 13), (12.8, 6.4), (17.2, 11.5))
    for mask in (ear, flip(ear)):
        d.part(mask, "O", "Y", "o")
    d.put(pair(inner), "p")


def shiba_phones(d, up=0, band=True):
    if band:
        arc = {p for p in oval(24, 19, 14.6, 12.8) - oval(24, 19.6, 12.2, 10.4) if p[1] < 17}
        d.part(move(arc, 0, -up), "B", "L", "b", "n")
        return
    cup = oval(10.9, 21, 2.4, 5.6, 3)
    for mask, x in ((cup, 9), (flip(cup), 37)):
        d.part(move(mask, 0, -up), "B", None, "b", "n")
        d.put(move(rect(x, 17, 1, 6), 0, -up), "L")
    d.put(pair(rect(13, 17 - up, 1, 9)), "n")
    d.put(pair(rect(11, 20 - up, 1, 2)), "e")


def shiba_eyes(d, face):
    if face in ("happy", "love"):
        d.twin(16, 19, "..kk..", ".kkkk.", "kk..kk")
    elif face == "shut":
        d.twin(16, 20, "k....k", ".kkkk.")
    elif face == "wide":
        d.twin(15, 16, "..kkkk", ".kVVVV", ".VVVVV", ".VVkkV", ".VVkkV", ".wVVVw", "..www.")
    elif face == "sad":
        d.twin(16, 18, "....kk", "..kk..", "kkkkkk", ".kkkk.")
    else:
        d.twin(17, 18, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")


def shiba_mouth(d, face):
    d.stamp(21, 22, ".kkkk.", ".k*kk.", "..kk..")
    if face == "happy":
        d.stamp(19, 25, "k...kk...k", ".kkkkkkkk.", "..kttttk..", "...kttk...", "....kk....")
    elif face == "wide":
        d.stamp(21, 25, "..kk..", ".kttk.", ".kttk.", "..kk..")
    elif face == "sad":
        d.stamp(20, 25, "...kk...", ".kkkkkk.", "kk....kk")
    elif face == "munch":
        d.stamp(20, 25, "...kk...", "..kttk..", "...kk...")
    else:
        d.stamp(19, 25, "....kk....", "k..k..k..k", ".kk....kk.")


def shiba_front(d, face, up=0, drooped=False):
    shiba_phones(d, up)
    shiba_ear(d, drooped)
    head = oval(24, 20.6, 13.4, 10.4, 2.5)
    d.part(head, "O", None, "o")
    d.put(head & oval(23, 14.2, 10, 3.2), "Y")
    cream = (pair(oval(15.2, 27, 7.4, 6.2)) | oval(24, 27.4, 8, 5.8)) & head
    d.put(cream, "W")
    d.put(cream & oval(23, 25, 11.5, 4.6), "V")
    d.put(cream - move(head, 0, -1), "w")
    d.twin(17, 14, ".VV", "VVV")
    d.twin(13, 24, ".pp.", "pppp")
    shiba_mouth(d, face)
    shiba_eyes(d, face)
    shiba_phones(d, up, False)


def shiba_back(d):
    ear = poly((10.6, 15), (11.2, 3.4), (13, 2.8), (20.2, 11.5))
    for mask in (ear, flip(ear)):
        d.part(mask, "o", "O", "c")
    head = oval(24, 20.6, 13.4, 10.4, 2.5)
    d.part(head, "O", None, "o")
    d.put(head & oval(23, 15, 10, 3.6), "Y")
    d.stamp(18, 23, "o..o....o..o", ".oo..oo..oo.")
    arc = {p for p in oval(24, 19, 14.6, 12.8) - oval(24, 19.6, 12.2, 10.4) if p[1] < 17}
    d.part(arc, "B", "L", "b", "n")
    shiba_phones(d, 0, False)


def shiba_side(d):
    far = poly((13.4, 14), (14.8, 5), (16.4, 4.6), (21.4, 12))
    d.part(far, "o", None, "c")
    head = oval(25.2, 20.4, 11.8, 10.4, 2.5) | oval(16, 25.6, 7, 5, 2.6)
    d.part(head, "O", None, "o")
    d.put(head & oval(23.5, 14, 9, 3.2), "Y")
    cream = (oval(15.4, 27, 8.4, 5) | oval(21.6, 28.4, 7.4, 4.6)) & head
    d.put(cream, "W")
    d.put(cream & oval(15, 25.4, 8.4, 3), "V")
    d.put(cream - move(head, 0, -1), "w")
    d.stamp(14, 14, ".VV", "VVV")
    d.stamp(15, 18, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
    d.stamp(9, 21, ".kkk", "kk*k", ".kk.")
    d.stamp(11, 25, "k.....", ".k...k", "..kkk.")
    d.stamp(18, 24, ".pp.", "pppp")
    d.part(bar((30, 10.6), (30, 18), 3.4), "B", "L", "b", "n")
    ear = poly((19.4, 14.6), (21, 3.4), (22.8, 3), (29.6, 13))
    d.part(ear, "O", "Y", "o")
    d.put(poly((21.6, 13), (22.4, 7), (26.6, 12.4)), "p")
    d.part(oval(30.6, 21, 5.6, 6), "B", "L", "b", "n")
    d.put(oval(30.6, 21, 3.2, 3.5), "n")
    d.put(oval(30.6, 21, 2.1, 2.4), "e")
    d.stamp(29, 19, "*")


def shiba_body(d, view, walk):
    if view == "left":
        shiba_tail(d, view, walk)
        for sign in (1, -1):                      # far foot first
            d.part(oval(25 + 5*sign*walk, 43.4 - (sign == 1 and walk != 0), 4.6, 2.9, 2.6), "W", "V", "w")
        trunk = oval(25, 36.2, 8.6, 7.4, 2.4)
        d.part(trunk, "O", None, "o")
        d.put(trunk & oval(19, 37, 4.6, 7), "W")
        d.put(trunk & oval(18.6, 36, 3, 5), "V")
        d.part(oval(24.6, 30.6, 8.4, 2), "R", "P", "r")
        d.stamp(16, 31, ".##.", "#HG#", "#Gk#", ".##.")
        return
    if view == "front":
        shiba_tail(d, view, walk)
    for sign in (-1, 1):
        lift = sign == walk
        d.part(oval(24 + 5.4*sign, 43.6 - lift, 4.4, 2.9, 2.6), "W", "V", "w")
        d.stamp(22 + round(5.4*sign), 44 - lift, "w.w")
    trunk = oval(24, 36.4, 9.8, 7.8, 2.5)
    d.part(trunk, "O", None, "o")
    d.put(trunk & oval(22, 33, 8, 4), "Y")
    if view == "front":
        belly = oval(24, 38, 6.4, 6.4)
        d.put(belly & trunk, "W")
        d.put(belly & oval(23, 36.6, 5, 4.4), "V")
    d.part(oval(24, 31, 9.6, 2.2), "R", "P", "r")
    if view == "front":
        d.stamp(21, 31, ".####.", "#HHGG#", "#HGGG#", "#GkkG#", "#gGGg#", ".####.")


def shiba(d, pose, step):
    view = "left" if pose == "left" else "back" if pose in ("back", "cheer") else "front"
    walk = step if pose in ROWS[:4] else 0
    hop = {"laugh": int(step >= 0), "clap": max(step, 0), "shock": 1 - abs(step)}.get(pose, 0)
    if view == "left":
        shiba_body(d, view, walk)
        d.dy = abs(walk)
        shiba_side(d)
        d.dy = 0
        shiba_arm(d, (25, 34), (25 + 4*walk, 38 - abs(walk)))
        return
    shiba_body(d, view, step if pose in ("laugh", "cheer") else walk)
    hands = [(24 + sign*x, y) for sign, (x, y) in zip((-1, 1), HANDS[pose][step + 1])]

    def arms(toes=True):
        for sign, hand in zip((-1, 1), hands):
            shiba_arm(d, (24 + 9*sign, 34), hand, toes)

    d.dy = abs(walk) - hop
    if view == "back":
        shiba_back(d)
        d.dy = 0
        shiba_tail(d, "back", step)
        if pose == "cheer":
            for sign, hand in zip((-1, 1), hands):
                stick(d, hand, sign * (2 + sign*step), "D" if sign < 0 else "t")
        arms(False)
        return
    face = {"laugh": "happy", "clap": "happy", "heart": "love", "shock": "wide", "cry": "sad",
            "hide": "shut" if step < 1 else "", "popcorn": "munch"}.get(pose, "")
    shiba_front(d, face, up=2 if pose == "shock" else 0, drooped=pose in ("hide", "cry"))
    d.dy = 0
    if pose == "cry":
        tears(d, 17, 21, step)
    if pose == "popcorn":
        bucket(d)
    arms()
    if pose == "popcorn":
        kernel(d, round(hands[1][0]) - 7, round(hands[1][1]) - 4)
    if pose == "heart":
        heart(d, (32, 30, 29)[step + 1], step >= 0)
    glints(d, pose, step)
    if pose == "shock":
        alarm(d, 38, 2 + step)


# --- red panda in a hand-knitted sweater -----------------------------------

REDPANDA = {
    "#": "2e1524", "k": "1d0f1a", "*": "ffffff",
    "c": "8c2f24", "o": "be4a28", "O": "de6c30", "Y": "f79f58",            # coat
    "w": "dcb79c", "W": "f8e7d3", "V": "fffaf1",                            # ears, brows, cheeks
    "m": "4d2738", "M": "744150", "u": "a4707a",                            # stockings and paws
    "s": "1c4a42", "S": "2c7a5c", "T": "49a878", "U": "93dba2", "i": "fbe9b7",    # wool
    "r": "a5213c", "R": "e8434f", "P": "ff8f86", "p": "ff9d94", "t": "ff6f86",
    "G": "ffc53a", "H": "fff2a6", "d": "2e6fc4", "D": "56b4f5", "A": "b5ecff",
}


def panda_rings(d, mask, path, width, shift=0):
    """Colour a tail in bands running across its path."""
    total, marks = 0, []
    for a, b in zip(path, path[1:]):
        size = ((b[0] - a[0])**2 + (b[1] - a[1])**2) ** .5
        marks.append((a, b, total, size))
        total += size
    for x, y in mask:
        best = (999, 0)
        for a, b, start, size in marks:
            t = max(0, min(1, ((x + .5 - a[0])*(b[0] - a[0]) + (y + .5 - a[1])*(b[1] - a[1])) / size**2))
            gap = (x + .5 - a[0] - (b[0] - a[0])*t)**2 + (y + .5 - a[1] - (b[1] - a[1])*t)**2
            best = min(best, (gap, start + t*size))
        at = best[1]
        tip = at > total - 1.6
        tone = "m" if tip else ("O", "W")[int((at + shift) / width) % 2]
        d.px[x + d.dx, y + d.dy] = tone
    low = mask - move(mask, -1, -1)
    high = mask & move(mask, 1, 1) - move(mask, 2, 2)
    for x, y in low:
        key = x + d.dx, y + d.dy
        d.px[key] = {"O": "o", "W": "w", "m": "#"}.get(d.px[key], d.px[key])
    for x, y in high:
        key = x + d.dx, y + d.dy
        d.px[key] = {"O": "Y", "W": "V", "m": "M"}.get(d.px[key], d.px[key])


def panda_tail(d, path, thick, tip=None, width=2.9, shift=0):
    mask = set()
    for a, b in zip(path, path[1:]):
        mask |= bar(a, b, thick)
    if tip:
        mask |= bar(path[-2], path[-1], thick, tip)
    d.put(around(mask), "#")
    panda_rings(d, mask, path, width, shift)


def panda_paw(d, hand, pads=False):
    x, y = hand
    paw = oval(x, y, 3.1, 3, 2.4)
    d.part(paw, "M", None, "m")
    d.put(paw & move(paw, 1, 2) - move(paw, 2, 3) - move(paw, 0, 3), "u")
    if pads:
        d.stamp(round(x) - 2, round(y) - 2, "p.pp", "....", ".pp.")


def panda_arm(d, a, hand, pads=False):
    d.part(bar(a, hand, 5.4, 5), "S", "T", "s")
    dx, dy = hand[0] - a[0], hand[1] - a[1]
    size = (dx*dx + dy*dy) ** .5 or 1
    cuff = hand[0] - dx/size*2.2, hand[1] - dy/size*2.2
    d.part(oval(cuff[0], cuff[1], 2.7, 2.7), "U", None, "T")
    panda_paw(d, hand, pads)


def panda_ear(d, lift=0):
    ear = poly((9.4, 15), (8.8, 7.4 - lift), (10.4, 4.6 - lift), (13, 4 - lift), (16, 5.6), (20.6, 11))
    for mask in (ear, flip(ear)):
        d.part(mask, "W", "V", "w")
    inner = poly((11.8, 13), (11.2, 8.4 - lift), (12.8, 6.8 - lift), (17, 10.6))
    d.put(pair(inner), "m")
    d.put(pair(inner & move(inner, 0, 2)), "M")


def panda_front(d, face, lift=0):
    panda_ear(d, lift)
    head = oval(24, 20.8, 14, 10.4, 2.4)
    d.part(head, "O", None, "o")
    d.put(head & oval(23, 13.6, 8.4, 2.6), "Y")
    d.put(pair(poly((16, 21), (20.4, 22), (20, 31.4), (14.6, 30.6))) & head, "c")            # tear marks
    cheek = pair(oval(12.4, 24.4, 4.6, 4.6)) & head
    d.put(cheek, "W")
    d.put(cheek - move(cheek, 0, 2), "V")
    d.put(cheek - move(head, 0, -1), "w")
    muzzle = oval(24, 26.6, 5.8, 4.5, 2.3) & head
    d.put(muzzle, "W")
    d.put(muzzle & oval(23.4, 25, 5, 2.4), "V")
    d.put(muzzle - move(head, 0, -1), "w")
    brow = pair(oval(16.8, 15, 3.4, 1.9))
    d.put(brow, "W")
    d.put(brow - move(brow, 0, 1), "V")
    d.twin(11, 24, ".pp.", "pppp")
    d.stamp(21, 22, ".kkkk.", ".k*kk.", "..kk..")
    if face == "happy":
        d.stamp(20, 25, "k..kk..k", ".kkkkkk.", "..kttk..", "...tt...")
        d.twin(15, 19, "..kk..", ".kkkk.", "kk..kk")
    elif face == "love":
        d.stamp(20, 25, "...kk...", "k.k..k.k", ".k....k.")
        d.twin(15, 19, "..kk..", ".kkkk.", "kk..kk")
    elif face == "wide":
        d.stamp(20, 25, ".kkkkkk.", ".k****k.", "..kttk..", "..kttk..", "...kk...")
        d.twin(15, 16, "..kkkk", ".kVVVV", ".VVVVV", ".VVkkV", ".VVkkV", ".wVVVw", "..www.")
    elif face == "sad":
        d.stamp(20, 25, "...kk...", ".kkkkkk.", "kk....kk")
        d.twin(15, 18, "....kk", "..kk..", "kkkkkk", ".kkkk.")
    else:
        d.twin(16, 18, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
        if face == "munch":
            d.stamp(21, 25, "..kk..", ".kttk.", "..kk..")
        else:
            d.stamp(20, 25, "...kk...", "k.k..k.k", ".k....k.")


def panda_back(d):
    panda_ear(d)
    ear = poly((11.8, 13), (11.2, 8.4), (12.8, 6.8), (17, 10.6))
    d.put(pair(ear), "W")
    d.put(pair(ear & move(ear, 0, 2)), "w")
    head = oval(24, 20.8, 14, 10.4, 2.4)
    d.part(head, "O", None, "o")
    d.put(head & oval(23, 14.6, 10, 3.6), "Y")
    d.stamp(17, 22, "..o..o....o..o", ".oo..oo..oo.oo")
    d.put(pair(oval(11, 25, 2.4, 3.6)) & head, "w")


def panda_side(d):
    far = poly((13.4, 13.4), (13.6, 6.4), (15.4, 4.6), (17.6, 5.4), (20.6, 11))
    d.part(far, "w", "W")
    d.put(poly((14.8, 12), (15, 7.6), (16.6, 7), (18.8, 11)), "m")
    head = oval(25.4, 20.8, 12.4, 10.4, 2.4) | oval(15.6, 25.8, 6, 4.4, 2.4)
    d.part(head, "O", None, "o")
    d.put(head & oval(24, 13.6, 8.6, 2.6), "Y")
    d.put(poly((16.6, 21), (21, 22), (22, 31.4), (16.6, 30.6)) & head, "c")
    muzzle = oval(14.4, 26.4, 6, 4.4, 2.3) & head
    d.put(muzzle, "W")
    d.put(muzzle & oval(14, 24.8, 5.6, 2.2), "V")
    d.put(muzzle - move(head, 0, -1), "w")
    cheek = oval(26.4, 25.4, 5, 4.8) & head
    d.put(cheek, "W")
    d.put(cheek - move(cheek, 0, 2), "V")
    d.put(cheek - move(head, 0, -1), "w")
    d.put(oval(17.4, 15.2, 2.8, 1.9), "V")
    d.stamp(16, 18, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
    d.stamp(9, 22, ".kkk", "kk*k", ".kk.")
    d.stamp(11, 26, "k.....", ".k...k", "..kkk.")
    d.stamp(24, 24, ".pp.", "pppp")
    near = poly((22.4, 14.6), (22.6, 6.6), (24.4, 4.2), (27.2, 4.2), (30, 6.6), (33.4, 13.4))
    d.part(near, "W", "V", "w")
    inner = poly((24.8, 13), (25, 8.4), (26.6, 6.8), (30, 12))
    d.put(inner, "m")
    d.put(inner & move(inner, 0, 2), "M")


def panda_wool(d, trunk, left, right):
    """Two-tone yoke, a zigzag, and ribbing at the hem."""
    d.part(trunk, "S", None, "s")
    d.put(trunk & oval(22, 32.6, 9, 3.4), "T")
    for x in range(left, right):
        for y, tone, on in ((35, "i", x % 4 == 0), (36, "i", x % 4 in (1, 3)), (37, "i", x % 4 == 2),
                            (39, "R", x % 4 == 0), (33, "U", x % 4 == 2)):
            if on and (x, y) in trunk:
                d.put({(x, y)}, tone)
    hem = {(x, y) for x, y in trunk if y >= 41}
    d.put(hem, "T")
    d.put({(x, y) for x, y in hem if x % 2}, "s")


def panda_collar(d, cx, half):
    neck = oval(cx, 31, half, 2.4, 3)
    d.part(neck, "T", "U", "S")
    d.put({(x, y) for x, y in neck if x % 2 and y > 29}, "s")


def panda_body(d, view, walk, wag=0):
    if view == "left":
        panda_tail(d, ((28, 40), (33, 40), (35.2, 36), (35 + wag*.5, 27)), 6.4, 5, 2.6, 1.6)
        for sign in (1, -1):
            d.part(oval(23 + 4.6*sign*walk, 43.4 - (sign == 1 and walk != 0), 4.4, 2.9, 2.6), "M", "u", "m")
        panda_wool(d, oval(23, 36.4, 7.4, 7, 2.6), 14, 32)
        panda_collar(d, 23, 6.8)
        return
    if view == "front":
        panda_tail(d, ((30, 41), (34.6, 39), (35.2, 34), (35 + wag*.4, 26)), 6.8, 6, 2.6, .6)
    for sign in (-1, 1):
        lift = sign == walk
        d.part(oval(24 + 5.4*sign, 43.6 - lift, 4.3, 2.9, 2.6), "M", "u", "m")
    panda_wool(d, oval(24, 36.6, 9.8, 7, 2.6), 14, 34)
    panda_collar(d, 24, 8.8)


def redpanda(d, pose, step):
    view = "left" if pose == "left" else "back" if pose in ("back", "cheer") else "front"
    walk = step if pose in ROWS[:4] else 0
    hop = {"laugh": step + 1, "clap": max(step, 0), "shock": 1 - abs(step)}.get(pose, 0)
    if view == "left":
        panda_body(d, view, walk, step)
        d.dy = abs(walk)
        panda_side(d)
        d.dy = 0
        panda_arm(d, (23.4, 34.6), (23.4 + 4*walk, 39 - abs(walk)))
        return
    panda_body(d, view, walk, step if pose in ("laugh", "clap", "front") else 0)
    moves = dict(HANDS, laugh=(((6, 37), (6, 37)), ((6, 36), (6, 36)), ((6, 35), (6, 35))),
                 shock=(((14.4, 20), (14.4, 20)), ((14.4, 17), (14.4, 17)), ((14.4, 18), (14.4, 18))),
                 hide=(((7, 25), (7, 25)), ((7, 24), (7, 24)), ((7, 31), (7, 31))))
    hands = [(24 + sign*x, y) for sign, (x, y) in zip((-1, 1), moves[pose][step + 1])]

    def arms(pads=False):
        for sign, hand in zip((-1, 1), hands):
            panda_arm(d, (24 + 9*sign, 34.6), hand, pads)

    d.dy = abs(walk) - hop
    if view == "back":
        panda_back(d)
        d.dy = 0
        panda_tail(d, ((24, 31), (24 + step, 36), (24 + 3*step, 42)), 8.2, 6.6, 2.4, 1)
        if pose == "cheer":
            for sign, hand in zip((-1, 1), hands):
                stick(d, hand, sign * (2 + sign*step), "T" if sign < 0 else "G")
        arms()
        return
    face = {"laugh": "happy", "clap": "happy", "heart": "love", "shock": "wide", "cry": "sad",
            "popcorn": "munch"}.get(pose, "")
    panda_front(d, face, int(pose == "shock"))
    d.dy = 0
    if pose == "cry":
        tears(d, 16, 21, step)
    if pose == "popcorn":
        bucket(d)
    if pose == "hide":
        y = (20.4, 19.6, 26.4)[step + 1]
        panda_tail(d, ((36.6, 36), (36.6, y + 3), (33, y), (22, y - .6), (10.6, y + 1.2)), 7.6, 6, 2.7, 1)
    arms(pose == "shock")
    if pose == "popcorn":
        kernel(d, round(hands[1][0]) - 7, round(hands[1][1]) - 4)
    if pose == "heart":
        heart(d, (32, 30, 29)[step + 1], step >= 0)
    glints(d, pose, step)
    if pose == "shock":
        alarm(d, 22, 1 + max(step, 0))


# --- penguin in a striped scarf --------------------------------------------

PENGUIN = {
    "#": "171b36", "k": "0f1228", "*": "ffffff",
    "n": "26305c", "b": "374a86", "B": "4f6ab2", "L": "8ba8e6",            # down
    "W": "e3eefb", "V": "ffffff",                                          # face and belly
    "g": "c4621d", "G": "ffa22f", "H": "ffd773",                            # beak, feet, sparkles
    "r": "9e2140", "R": "e23f52", "P": "ff8b86", "i": "fff1da", "j": "e3bfa4",    # scarf, heart
    "p": "ffb2ba", "t": "ff6f86", "d": "2e6fc4", "D": "56b4f5", "A": "b5ecff",
}


def scarf_stripes(d, mask, lean=0, wide=3):
    """Red and cream bands with a shaded lower edge."""
    d.put(around(mask), "#")
    low, high = mask - move(mask, -1, -1), mask - move(mask, 1, 1)
    for x, y in mask:
        red = int((x + lean*y) // wide) % 2 == 0
        tone = ("r", "j") if (x, y) in low else ("P", "i") if (x, y) in high else ("R", "i")
        d.px[x + d.dx, y + d.dy] = tone[0 if red else 1]


def scarf_end(d, a, b, wide=5.4):
    """A hanging end. Its stripes run across and the tip is fringed."""
    mask = bar(a, b, wide)
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = (dx*dx + dy*dy) ** .5 or 1
    # Square off the rounded tip, then tie on a short fringe.
    mask = {(x, y) for x, y in mask if ((x + .5 - a[0])*dx + (y + .5 - a[1])*dy)/size <= size + .4}
    d.put(around(mask), "#")
    low = mask - move(mask, -1, 0)
    for x, y in mask:
        t = ((x + .5 - a[0])*dx + (y + .5 - a[1])*dy) / size
        red = int((t + 20) // 2.6) % 2 == 0
        d.px[x + d.dx, y + d.dy] = ("r" if red else "j") if (x, y) in low else ("R" if red else "i")


def flipper(d, a, hand, inner=False):
    mask = bar(a, hand, 6.4, 4.2)
    d.part(mask, "b", "B", "n")
    if inner:
        d.put(bar(a, hand, 3, 1.6), "W")


def penguin_tuft(d, lean=0, up=False):
    if up:
        d.stamp(18, 3, "..#...#..#..", ".#B#.#B##B#.", ".#bb##bb#bb#", "..#bbbbbbb#.")
    else:
        d.stamp(21 + lean, 2, "..##...", ".#bB#..", "..#bb#.", "#b##b#.", ".#bBb#.")


def penguin_face(d, face):
    if face == "happy":
        d.twin(16, 17, "..kk..", ".kkkk.", "kk..kk")
        d.stamp(20, 19, "..HHGG..", ".HGGGGg.", ".kkttkk.", "..kttk..", "...Gg...")
    elif face == "love":
        d.twin(16, 17, "..kk..", ".kkkk.", "kk..kk")
        d.stamp(20, 20, "..HHGG..", ".HGGGGg.", "..gGGg..", "...gg...")
    elif face == "wide":
        d.twin(15, 14, ".kkkk.", "kVVVVk", "kVkkVk", "kVkkVk", "kVVVVk", ".kkkk.")
        d.stamp(20, 20, "..HHGG..", ".kkkkkk.", ".kttttk.", "..kttk..", "..gGGg..")
    elif face == "sad":
        d.twin(16, 16, "....kk", "..kk..", "kkkkkk", ".kkkk.")
        d.stamp(20, 21, "..GGGG..", ".GGggGG.", ".gg..gg.")
    else:
        d.twin(17, 16, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
        if face == "munch":
            d.stamp(20, 20, "..HHGG..", ".HGGGGg.", "..kkkk..", "..gGGg..")
        else:
            d.stamp(20, 20, "..HHGG..", ".HGGGGg.", "..gGGg..", "...gg...")


def penguin_head(d, face, lean=0, up=False):
    penguin_tuft(d, lean, up)
    head = oval(24, 17.6, 13.4, 11.2, 2.2)
    d.part(head, "b", None, "n")
    d.put(head & oval(21, 9.6, 7, 2.6), "B")
    d.stamp(16, 9, "LLL", "LL.")
    mask = (pair(oval(18, 18.4, 6.6, 6.4)) | oval(24, 22.6, 10.4, 5.6)) & head
    d.put(mask, "W")
    d.put(mask & (pair(oval(18, 17.4, 6, 5.2)) | oval(24, 21, 9, 4.4)), "V")
    d.twin(12, 21, ".pp.", "pppp", ".pp.")
    penguin_face(d, face)


def penguin_feet(d, walk, y=44.4):
    for sign in (-1, 1):
        lift = sign == walk
        d.part(oval(24 + 5.6*sign, y - lift, 4.4, 2, 2.4), "G", "H", "g")
        d.stamp(22 + round(5.6*sign), round(y) - lift, "g.g")


def penguin_side(d, walk):
    for sign in (1, -1):                          # far foot first
        d.part(oval(24 + 5*sign*walk, 44.4 - (sign == 1 and walk != 0), 4.6, 2, 2.4), "G", "H", "g")
    d.part(poly((32, 36), (38.6, 41.6), (37.4, 43.4), (30, 43)), "n")
    trunk = oval(24.4, 33.2, 10.8, 11, 2.3)
    d.part(trunk, "b", None, "n")
    belly = trunk & oval(17, 34.6, 7.4, 9.4)
    d.put(belly, "W")
    d.put(belly & oval(16.4, 33, 5.4, 7.6), "V")
    d.dy = abs(walk)
    penguin_tuft(d, 2)
    head = oval(24.6, 17.6, 12.8, 11.2, 2.2)
    d.part(head, "b", None, "n")
    d.put(head & oval(23, 9.6, 7, 2.6), "B")
    d.stamp(18, 9, "LLL", "LL.")
    mask = (oval(17, 18.4, 6.4, 6.4) | oval(18.6, 22.8, 7.4, 5)) & head
    d.put(mask, "W")
    d.put(mask & (oval(16.6, 17.4, 5.6, 5.2) | oval(18, 21.4, 6.4, 3.8)), "V")
    d.stamp(16, 16, ".kk.", "k*kk", "kkkk", "kkkk", ".kk.")
    d.stamp(20, 21, ".pp.", "pppp", ".pp.")
    d.stamp(8, 19, "...##.", ".##HG#", "#HHGG#", ".#gGG#", "..##g#", "....#.")
    d.dy = 0
    scarf_end(d, (31, 30), (36 + walk*.6, 36 - walk*1.6), 5)
    scarf_stripes(d, oval(24.4, 28.8, 11.6, 3.1, 2.8), .6)
    flipper(d, (26, 32.6), (26.4 + 3.4*walk, 40.6 - abs(walk)))


def penguin_back(d, sway):
    penguin_tuft(d, -1)
    head = oval(24, 17.6, 13.4, 11.2, 2.2)
    d.part(head, "b", None, "n")
    d.put(head & oval(22, 13, 9.6, 5), "B")
    d.stamp(16, 10, ".LLL", "LLL.", "LL..")
    scarf_stripes(d, oval(24, 28.8, 12.4, 3.2, 2.8), -.6)
    scarf_end(d, (22.6, 30), (20 - sway, 39), 5)
    scarf_end(d, (25.4, 30), (28 - sway, 37.6), 5)
    d.part(oval(24, 30, 3.4, 2.8), "R", "P", "r")


def penguin_scarf(d, pose, step):
    if pose == "hide":                            # pulled up over the eyes, then down for a peek
        y = (19.4, 18.8, 25.6)[step + 1]
        scarf_stripes(d, oval(24, y, 13, 4.4, 3), .6)
        scarf_end(d, (31, y + 2), (31 + step*.8, 37), 5.2)
        return
    if pose == "shock":
        scarf_end(d, (32, 28), (38, 22.6 + step), 5)
    else:
        scarf_end(d, (29.6, 30), (30.6 + step*.8, 39), 5.4)
    scarf_stripes(d, oval(24, 28.8, 12.4, 3.2, 2.8), .6)


FLIPPERS = {
    "front": (((12.4, 40), (12.4, 37)), ((12.4, 39), (12.4, 39)), ((12.4, 37), (12.4, 40))),
    "back": (((12.4, 40), (12.4, 37)), ((12.4, 39), (12.4, 39)), ((12.4, 37), (12.4, 40))),
    "laugh": (((15, 36), (15, 36)), ((16, 33), (16, 33)), ((16, 28), (16, 28))),
    "clap": (((13, 35), (13, 35)), ((4, 35), (4, 35)), ((3, 35), (3, 35))),
    "cheer": (((15, 24), (15, 17)), ((15, 20.5), (15, 20.5)), ((15, 17), (15, 24))),
    "heart": HANDS["heart"], "popcorn": HANDS["popcorn"],
    "shock": (((16, 25), (16, 25)), ((16, 22), (16, 22)), ((16, 24), (16, 24))),
    "hide": (((10, 20), (10, 20)), ((10, 19), (10, 19)), ((10, 26), (10, 26))),
    "cry": (((12, 26), (12, 28)), ((12, 26), (12, 26)), ((12, 28), (12, 26))),
}


def penguin(d, pose, step):
    walk = step if pose in ROWS[:4] else 0
    if pose == "left":
        penguin_side(d, walk)
        return
    back = pose in ("back", "cheer")
    hop = {"laugh": int(step >= 0), "clap": max(step, 0), "shock": 2}.get(pose, 0)
    hands = [(24 + sign*x, y) for sign, (x, y) in zip((-1, 1), FLIPPERS[pose][step + 1])]
    d.dx = walk                                   # a waddle: the whole egg rolls
    penguin_feet(d, walk, 43.4 + (step != 0) if pose == "shock" else 44.4)
    d.dy = -hop
    trunk = oval(24, 33.4, 13, 11, 2.3)
    d.part(trunk, "b", None, "n")
    if back:
        d.put(trunk & oval(22, 35, 8, 6), "B")
        d.part(poly((21, 41), (27, 41), (25.6, 45.4), (22.4, 45.4)), "n")
        penguin_back(d, step)
    else:
        belly = oval(24, 36.4, 9.4, 9.4) & trunk
        d.put(belly, "W")
        d.put(belly & oval(23, 35, 7.6, 7.4), "V")
        face = {"laugh": "happy", "clap": "happy", "heart": "love", "shock": "wide", "cry": "sad",
                "popcorn": "munch"}.get(pose, "")
        d.dy = abs(walk) - hop
        penguin_head(d, face, -walk, pose == "shock")
        d.dy = -hop
        if pose == "cry":
            tears(d, 17, 20, step, 6)
        penguin_scarf(d, pose, step)
    d.dx = d.dy = 0
    if pose == "popcorn":
        bucket(d)
    for sign, hand in zip((-1, 1), hands):
        if pose == "cheer":
            stick(d, hand, sign * (1 + sign*step), "D" if sign < 0 else "G")
        flipper(d, (24 + 11*sign, 32 - hop), hand, pose in ("laugh", "shock"))
    if pose == "popcorn":
        kernel(d, round(hands[1][0]) - 6, round(hands[1][1]) - 5)
    if pose == "heart":
        heart(d, (33, 31, 30)[step + 1], step >= 0)
    glints(d, pose, step, 8, 28)
    if pose == "shock":
        alarm(d, 36, 1 + (step + 1) // 2)


# --- wizard in a crooked starry hat ----------------------------------------

WIZARD = {
    "#": "1e1539", "k": "150d2b", "*": "ffffff",
    "n": "2f2468", "b": "4636a0", "B": "6552cf", "L": "9a8bf6",            # hat and robe
    "g": "b9701c", "G": "ffc43d", "H": "fff1a8",                            # stars and trim
    "h": "8d7fc4", "i": "c3b7ec", "I": "ece7ff",                            # silver hair
    "w": "e9a58c", "W": "ffdac4", "V": "fff4ea", "p": "ff9d9d",            # skin
    "m": "a3385a",
    "q": "3b1f9e", "Q": "8458f5", "e": "8de9ff", "c": "d2b9a2",            # eyes, tunic shadow
    "r": "a5213c", "R": "f0476a", "P": "ff94ae", "t": "ff6f86",
    "d": "2e6fc4", "D": "56b4f5", "A": "b5ecff",
}


def star(d, x, y):
    d.stamp(x - 1, y - 1, ".G.", "GHG", ".G.")


def wizard_hat(d, sway=0, tall=False, back=False, droop=0):
    """The brim, a cone with a folded tip, the band and a hanging star."""
    if tall:
        cone, tip = poly((14.8, 13), (18, 8.6), (22.6, 3), (25, 2.8), (30, 8.6), (33.2, 13)), None
    else:
        cone = poly((14.4, 13), (17, 8.4), (20.6, 4.6), (26, 3), (32, 3.6), (36.2, 7 + droop),
                    (36.4, 9 + droop), (32.8, 7.8), (31.8, 9), (33.6, 13))
        tip = 36 + sway, 11 + droop
    d.part(cone, "b", "L", "n")
    d.put(cone & oval(20.4, 8, 3, 3.6), "B")
    for x, y in ((21, 7), (27, 6)) if not back else ((25, 7),):
        star(d, x, y)
    d.put({(17, 10), (24, 5), (30, 8)} & cone, "H")
    brim = oval(24, 13.8, 14.9, 2.6, 2.2) | pair(oval(12.4, 14.8, 3.3, 1.8))
    d.part(brim, "b", "L", "n")
    band = oval(24, 11.6, 9.6, 1.5, 4) & (cone | brim)
    d.put(band, "G")
    d.put(band & move(band, 0, 1), "g")
    if tip:
        d.stamp(round(tip[0]) - 2, tip[1] - 2, "..#..", ".#H#.", "#HGG#", ".#g#.", "..#..")
    if not back:
        d.stamp(21, 9, "..##..", ".#HG#.", "#HHGG#", "#HGGg#", ".#Gg#.", "..##..")


def wizard_eyes(d, face):
    if face in ("happy", "love"):
        d.twin(15, 21, "..kk..", ".kkkk.", "kk..kk")
    elif face == "wide":
        d.twin(15, 19, "..kkk.", ".k***k", ".*****", ".**qk*", ".**qq*", "..***.")
    elif face == "sad":
        d.twin(15, 20, "....kk", "..kk..", "kkkkkk", ".kQQk.")
    elif face != "none":
        d.twin(15, 20, ".kkkk", "k*qqq", ".*qQQ", ".VQQQ", "..eQe")


def wizard_mouth(d, face):
    if face == "happy":
        d.stamp(21, 26, "mmmmmm", "mttttm", ".mttm.", "..mm..")
    elif face == "wide":
        d.stamp(22, 25, ".mm.", "mttm", "mttm", ".mm.")
    elif face == "sad":
        d.stamp(21, 26, ".mmmm.", "m....m")
    elif face == "none":
        d.stamp(20, 27, "mm..mm..", "..mm..mm")
    elif face == "munch":
        d.stamp(22, 25, ".mm.", "mttm", ".mm.")
    else:
        d.stamp(22, 26, "m..m", ".mm.")


def wizard_front(d, face, step, up=0, down=0):
    top = Tile()
    hair = oval(24, 20.6, 14, 10.4, 2.5)
    top.part(hair, "i", None, "h")
    skin = oval(24, 21.6, 10.8, 9, 2.5)
    top.part(skin, "W", None, "w", "h")
    top.put(skin & oval(23, 25, 8, 3.4), "V")
    top.twin(14, 25, ".ppp", "ppp.")
    wizard_mouth(top, face)
    wizard_eyes(top, face)
    low = 1.6 if face == "wide" else 0             # hair lifts out of startled eyes
    fringe = poly((11, 14), (37, 14), (37, 24), (35, 25 - low), (33.4, 21 - low), (31, 20 - low), (28.6, 22 - low),
                  (25.6, 18.6), (22.6, 22.4 - low), (19.4, 19.4 - low), (16.6, 21.4 - low), (14.6, 20.6 - low),
                  (13, 25 - low), (11, 24))
    top.put(move(fringe, 0, 1) & skin - fringe, "h")
    top.put(fringe, "i")
    top.put({p for p in fringe if p[1] < 18}, "h")                       # in the shade of the brim
    top.put(fringe & (rect(15, 18, 4, 1) | rect(20, 18, 5, 1) | rect(28, 18, 5, 1)), "I")
    lock = poly((9.4, 16), (13.4, 16), (14, 25), (12.4, 31.6), (9.6, 29))
    for mask in () if down else (lock, flip(lock)):
        top.part(mask, "i", "I", "h")
    if up:                                        # strands lifted along with the hat
        for x in (14, 20, 27, 33):
            top.stamp(x - 1, 12, ".i.", "iIh", "iih")
    for (x, y), tone in top.px.items():
        if y >= 13 + down - up:
            d.px[x + d.dx, y + d.dy] = tone
    d.dy += down - up
    wizard_hat(d, step, up > 0, False, 1 if face == "sad" else 0)
    d.dy -= down - up


def wizard_back(d, step):
    hair = oval(24, 21, 14, 10.4, 2.7)
    d.part(hair, "i", None, "h")
    d.put({p for p in hair if p[1] < 18}, "h")
    for x in (13, 19, 25, 31):
        d.stamp(x, 19, "IIII", ".II.")
    for x in (12, 17, 22, 27, 32):
        d.stamp(x, 23, "h", "h", "h", "h", ".h", ".h", clip=hair)
    d.put({(x, y) for x, y in hair if y == max(b for a, b in hair if a == x) and x % 5 in (0, 1)}, "#")
    hat = Tile()
    wizard_hat(hat, -step, False, True)
    for (x, y), tone in hat.px.items():
        d.px[SIZE - 1 - x + d.dx, y + d.dy] = tone


def wizard_side(d, step):
    hair = oval(25, 20.8, 13, 10.6, 2.6)
    d.part(hair, "i", None, "h")
    skin = poly((11, 19), (17.4, 19), (20.4, 23), (24.4, 26), (24.6, 30.8), (14, 30.8), (11, 28),
                (10, 25.4), (11, 23.6))
    d.part(skin, "W", None, "w", "h")
    d.put(skin & oval(16, 27, 6, 2.4), "V")
    d.put(poly((11, 19), (17.4, 19), (18, 21), (11, 20.4)) & skin, "w")
    d.stamp(13, 20, "kkkk.", "qqq*k", "qQQ*.", "QQQV.", "eQe..")
    d.stamp(17, 25, ".ppp", "ppp.")
    d.stamp(11, 27, "mm.", "..m")
    d.put({p for p in hair - skin if p[1] < 18 and p[0] > 9}, "h")
    for x in (14, 21, 28):
        d.stamp(x, 18, "IIII")
    for x in (25, 29, 33):
        d.stamp(x, 21, "h", "h", "h", "h", ".h", ".h")
    wizard_hat(d, step, False, True)


def wizard_robe(d, view, walk, sway=0):
    if view == "left":
        for sign in (1, -1):
            d.part(oval(23.4 + 4.6*sign*walk, 44 - (sign == 1 and walk != 0), 4, 2.4, 2.6), "g", "G")
        d.part(poly((26, 30), (32, 31), (37.6 + sway*.6, 41), (34 + sway*.6, 43.6), (25, 42.6)), "n", "B")
        robe = poly((18.6, 29), (29, 29), (31.4, 42.8), (15.4, 42.8))
        d.part(robe, "b", "B", "n")
        d.put({(x, y) for x, y in robe if y >= 41}, "G")
        d.put({(x, y) for x, y in robe if y == 42}, "g")
        d.part(oval(23.6, 30.6, 6.6, 2.4, 2.6), "B", "L", "b")
        return
    for sign in (-1, 1):
        lift = sign == walk
        d.part(oval(24 + 4.6*sign, 44 - lift, 3.8, 2.4, 2.6), "g", "G")
    robe = poly((17, 29), (31, 29), (35.4, 42.8), (12.6, 42.8))
    d.part(robe, "b", None, "n")
    d.put(robe & oval(19.4, 36, 3, 8), "B")
    hem = {(x, y) for x, y in robe if y >= 41}
    if view == "front":
        tunic = poly((22, 30), (26, 30), (28.4, 43), (19.6, 43)) & robe
        d.put(around(tunic) & robe, "n")
        d.put(tunic, "V")
        d.put(tunic - move(tunic, -2, 0), "c")
        hem -= tunic
    d.put(hem, "G")
    d.put({(x, y) for x, y in hem if y == 42}, "g")
    if view == "back":
        # The moon and one star.
        d.stamp(20, 32, "..HHHG..", ".HHG....", "HHG...H.", "HHG..HGH", "HHG...H.", ".HHG...G", "..HHGGG.")
        d.part(oval(24, 29.6, 7.6, 1.6, 3), "B", "L", "b")
        return
    d.part(poly((14.6, 34), (18.6, 28.4), (29.4, 28.4), (33.4, 34), (24, 33)), "B", "L", "b")
    d.stamp(21, 30, "..##..", ".#HG#.", "#HHGG#", ".#Gg#.", "..##..")


def wizard_arm(d, a, hand):
    dx, dy = hand[0] - a[0], hand[1] - a[1]
    size = (dx*dx + dy*dy) ** .5 or 1
    wrist = hand[0] - dx/size*2, hand[1] - dy/size*2
    d.part(oval(hand[0], hand[1], 2.5, 2.5, 2.4), "W", "V", "w")
    sleeve = bar(a, wrist, 4.6, 6.2)
    sleeve = {(x, y) for x, y in sleeve if ((x + .5 - a[0])*dx + (y + .5 - a[1])*dy)/size <= size - 1.4}
    d.part(sleeve, "b", "L", "n")
    d.put({(x, y) for x, y in sleeve if ((x + .5 - a[0])*dx + (y + .5 - a[1])*dy)/size > size - 2.8}, "G")


def wand(d, hand, tip):
    d.part(bar(hand, tip, 1.6), "g")
    d.stamp(round(tip[0]) - 3, round(tip[1]) - 3, "...#...", "..#H#..", ".#HHG#.", "#HH*GG#", ".#HGG#.",
            "..#G#..", "...#...")


def wizard(d, pose, step):
    view = "left" if pose == "left" else "back" if pose in ("back", "cheer") else "front"
    walk = step if pose in ROWS[:4] else 0
    hop = 1 if pose in ("laugh", "clap") and step > 0 else 0
    if view == "left":
        wizard_robe(d, view, walk, step)
        d.dy = abs(walk)
        wizard_side(d, step)
        d.dy = 0
        wizard_arm(d, (24, 33), (24 + 4*walk, 39 - abs(walk)))
        return
    wizard_robe(d, view, walk)
    moves = dict(HANDS, laugh=(((8, 37), (8, 37)), ((9, 35), (9, 35)), ((10, 32), (10, 32))),
                 heart=(((8, 40), (8, 40)), ((10, 38), (10, 38)), ((11, 37), (11, 37))),
                 popcorn=(((13, 34), (8, 34)), ((13, 33), (10, 32)), ((13, 34), (8, 29))),
                 cheer=(((13.4, 27), (13.4, 22)), ((13.4, 24), (13.4, 24)), ((13.4, 22), (13.4, 27))),
                 shock=(((13, 29), (13, 29)), ((13, 27), (13, 27)), ((13, 28), (13, 28))),
                 hide=(((12.4, 23), (12.4, 23)), ((12.4, 24), (12.4, 24)), ((12.4, 20), (12.4, 20))),
                 cry=(((9, 30), (9, 31)), ((9, 29), (9, 29)), ((9, 31), (9, 30))))
    hands = [(24 + sign*x, y) for sign, (x, y) in zip((-1, 1), moves[pose][step + 1])]

    def arms():
        for sign, hand in zip((-1, 1), hands):
            wizard_arm(d, (24 + 8.4*sign, 33.4), hand)

    d.dy = abs(walk) - hop
    if view == "back":
        wizard_back(d, step)
        d.dy = 0
        if pose == "cheer":
            for sign, hand in zip((-1, 1), hands):
                wand(d, hand, (hand[0] + sign, hand[1] - 11))
        arms()
        return
    face = {"laugh": "happy", "clap": "happy", "heart": "love", "shock": "wide", "cry": "sad",
            "popcorn": "munch" if step > 0 else "", "hide": "none" if step < 1 else ""}.get(pose, "")
    down = (7, 8, 4)[step + 1] if pose == "hide" else 0
    wizard_front(d, face, step, int(pose == "shock"), down)
    d.dy = 0
    if pose == "cry":
        tears(d, 16, 23, step, 5)
    if pose == "popcorn":
        bucket(d, 17, 30 - (step == 0))             # it hovers while the wand is up
        wand(d, hands[0], (hands[0][0] - 1, hands[0][1] - 9))
    arms()
    if pose == "popcorn":
        kernel(d, round(hands[1][0]) - 6, round(hands[1][1]) - 4)
    if pose == "heart":
        heart(d, (33, 29, 27)[step + 1], step >= 0)
        for x, y in ((12 - step, 32 - 3*step), (36 + step, 28 + 4*step), (34 - step, 41 - step)):
            if step >= 0:
                star(d, x, y)
    if pose == "shock":
        alarm(d, 37, 1 + (step + 1) // 2)
    if pose in ("laugh", "clap") and step >= 0:
        y = (22 if pose == "laugh" else 32) - 2*step
        star(d, 8 - step, y)
        star(d, 39 + step, y)


CAST = {"shiba": (shiba, SHIBA), "redpanda": (redpanda, REDPANDA), "penguin": (penguin, PENGUIN),
        "wizard": (wizard, WIZARD)}


def frame(character, row, col):
    paint, _ = CAST[character]
    pose = ROWS[row]
    d = Tile()
    paint(d, "left" if pose == "right" else pose, col - 1)
    # Walking frames keep eight pixels clear on both sides so that neighbours
    # can lean over. Raised paws and light sticks may borrow three of them.
    edge = 8 if row < 4 else 5
    if not all(edge <= x < SIZE - edge and 0 < y < SIZE - 1 for x, y in d.px):
        raise ValueError(f"{character} leaves its tile in {pose}, frame {col + 1}")
    tile = [[d.px.get((x, y), ".") for x in range(SIZE)] for y in range(SIZE)]
    return [line[::-1] for line in tile] if pose == "right" else tile


def draw(character):
    _, tones = CAST[character]
    indices = {".": 0}
    raw = bytearray()
    for row in range(len(ROWS)):
        tiles = [frame(character, row, col) for col in range(3)]
        for y in range(SIZE):
            raw.append(0)
            for tile in tiles:
                raw.extend(indices.setdefault(c, len(indices)) for c in tile[y])
    header = struct.pack(">IIBBBBB", 3*SIZE, len(ROWS)*SIZE, 8, 3, 0, 0, 0)
    rgb = b"".join(bytes.fromhex(tones.get(c, "000000")) for c in indices)
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", header) + block(b"PLTE", rgb)
            + block(b"tRNS", b"\0") + block(b"IDAT", zlib.compress(bytes(raw), 9))
            + block(b"IEND", b""))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("character", choices=sorted(CAST))
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    image = draw(args.character)
    with args.output.open("xb") as target:
        target.write(image)
