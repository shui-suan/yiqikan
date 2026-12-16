# -*- coding: utf-8 -*-
"""Panel placement next to mpv (pure geometry, no Windows needed)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import check, PASSED  # noqa: E402
from yqk.panel import compute_browse, compute_dock  # noqa: E402

WORK = (0, 0, 1920, 1040)           # 1080p screen minus taskbar
MPV = (300, 100, 1000, 600)         # visible window of mpv in the middle
CLIENT = (308, 131, 984, 561)       # its video area


def main():
    rect, margin, side = compute_dock("right", MPV, CLIENT, WORK, 440, 64)
    check(side == "right" and rect == (1300, 100, 440, 600) and margin == 0.0,
          "right: touches mpv's right edge, same top and height, video untouched")
    rect, margin, side = compute_dock("left", MPV, CLIENT, WORK, 440, 64)
    check(side == "left" and rect == (-140, 100, 440, 600) or side == "right",
          "left with no room on the left falls back to the right (%s)" % side)
    rect, margin, side = compute_dock("left", (600, 100, 1000, 600), CLIENT, WORK, 440, 64)
    check(side == "left" and rect == (160, 100, 440, 600), "left: touches mpv's left edge")
    rect, margin, side = compute_dock("right", (1200, 100, 700, 600), CLIENT, WORK, 440, 64)
    check(side == "left" and rect[0] == 760, "right with no room on the right flips to the left")
    rect, margin, side = compute_dock("right", WORK, (0, 23, 1920, 1017), WORK, 440, 64)
    check(side == "inside" and rect[0] == 1480 and abs(margin - 440 / 1920.0) < 1e-9,
          "maximised mpv: panel goes inside, video moves left by the panel width")
    rect, margin, side = compute_dock("right", (0, 0, 1920, 1080), (0, 0, 1920, 1080), WORK, 440, 64)
    check(side == "inside" and rect == (1480, 0, 440, 1016), "fullscreen mpv: inside, leaves room for the OSC")
    rect, margin, side = compute_dock("inside", MPV, CLIENT, WORK, 440, 64)
    check(side == "inside" and rect[0] == 308 + 984 - 440, "inside when asked for")
    check(compute_dock("outside", MPV, CLIENT, WORK, 440, 64)[2] == "right", "old value 'outside' means right")
    check(compute_dock("nonsense", MPV, CLIENT, WORK, 440, 64)[2] == "right", "unknown value -> right")
    rect, margin, side = compute_dock("right", (4200, 100, 300, 200), (4200, 120, 300, 180), (1920, 0, 2560, 1400), 440, 64)
    check(side == "left" and rect[0] == 3760, "mpv near the right edge of a second monitor: panel flips to its left")
    # browse window: outside the room window, then the other side of mpv, then over the video
    room, _, side = compute_dock("right", (100, 100, 800, 500), (108, 131, 784, 461), WORK, 420, 64)
    rect, where = compute_browse(side, room, (100, 100, 800, 500), (108, 131, 784, 461), WORK, 1000)
    check(where == "outside" and rect == (1320, 100, 600, 500), "browse opens right of the room window, using the space left (%s)" % (rect,))
    room, _, side = compute_dock("right", (700, 100, 800, 500), CLIENT, WORK, 420, 64)
    rect, where = compute_browse(side, room, (700, 100, 800, 500), CLIENT, WORK, 1000)
    check(where == "other-side" and rect == (0, 100, 700, 500), "no room on the right: browse goes left of mpv (%s)" % (rect,))
    room, _, side = compute_dock("right", (300, 100, 1200, 600), (308, 131, 1184, 561), WORK, 420, 64)
    rect, where = compute_browse(side, room, (300, 100, 1200, 600), (308, 131, 1184, 561), WORK, 1000)
    check(where == "over-video" and rect[0] + rect[2] == 308 + 1184, "no room anywhere: browse covers the video (%s)" % (rect,))
    room, _, side = compute_dock("left", (1150, 100, 700, 500), CLIENT, WORK, 420, 64)
    rect, where = compute_browse(side, room, (1150, 100, 700, 500), CLIENT, WORK, 1000)
    check(side == "left" and where == "outside" and rect[0] + rect[2] == room[0], "left dock: browse opens further left")
    print("\nALL %d DOCK CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    main()
