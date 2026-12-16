"""Dock loop against a simulated window manager: the panel is shown again when
something minimises or hides it, follows mpv when mpv is minimised, and never
gets an owner window."""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import check, PASSED  # noqa: E402
from yqk import panel as P, winapi  # noqa: E402
from yqk.config import Config  # noqa: E402

MPV, ROOM, OTHER_MPV = 100, 200, 300


class FakeWM:
    def __init__(self):
        self.win = {
            MPV: dict(shown=True, iconic=False, rect=(300, 200, 900, 560), owner=0, top=True),
            ROOM: dict(shown=True, iconic=False, rect=(0, 0, 420, 720), owner=MPV, top=False),
        }
        self.calls = []

    def install(self):
        wm = self
        fakes = dict(
            IS_WINDOWS=True,
            find_window_by_title=lambda marker: ROOM,
            find_mpv_window=lambda pid: MPV if MPV in wm.win else None,
            mpv_windows=lambda pid: [MPV],
            describe=lambda h: str(h),
            alive=lambda h: h in wm.win,
            minimized=lambda h: h in wm.win and wm.win[h]["iconic"],
            shown=lambda h: h in wm.win and wm.win[h]["shown"],
            visible_rect=lambda h: wm.win[h]["rect"],
            client_rect=lambda h: wm.win[h]["rect"],
            work_area=lambda h: (0, 0, 1920, 1040),
            dpi_scale=lambda h: 1.0,
            is_topmost=lambda h: wm.win[h]["top"],
            foreground=lambda: MPV,
        )

        def show(h, visible):
            wm.calls.append(("show", h, visible))
            if h in wm.win:
                wm.win[h]["shown"] = bool(visible)
                if visible:
                    wm.win[h]["iconic"] = False

        def move(h, x, y, w, hh):
            wm.win[h]["rect"] = (x, y, w, hh)

        def set_topmost(h, on):
            wm.win[h]["top"] = on

        def make_panel(h, owner):
            wm.win[h]["owner"] = 0

        fakes.update(show=show, move=move, set_topmost=set_topmost, make_panel=make_panel)
        for k, v in fakes.items():
            setattr(winapi, k, v)


class FakeMpv:
    async def get(self, name):
        return 4242

    async def set(self, name, value):
        pass


async def run():
    wm = FakeWM()
    wm.install()
    cfg = Config({"panel_dock": "right", "panel_width": "420", "browse_width": "1000",
                  "panel_bottom_gap": "64"})
    script_dir = os.path.join(HERE, "..", "scripts", "yiqikan")
    p = P.Panel(cfg, script_dir, FakeMpv(), lambda c, t: None, lambda: None)
    p.room.evaluate = lambda *a, **k: None
    p.started = p.visible = True

    async def settle():
        await asyncio.sleep(0.35)

    task = asyncio.ensure_future(p._dock_loop())
    await settle()
    check(wm.win[ROOM]["owner"] == 0, "panel is not owned by mpv (no cross-process owner)")
    check(wm.win[ROOM]["rect"][0] == 1200, "panel docked right of mpv (%s)" % (wm.win[ROOM]["rect"],))
    check(wm.win[ROOM]["top"] is True, "panel follows mpv's ontop")

    wm.win[ROOM]["iconic"] = True
    await settle()
    check(not wm.win[ROOM]["iconic"] and wm.win[ROOM]["shown"], "a minimised panel is restored")

    wm.win[ROOM]["shown"] = False
    await settle()
    check(wm.win[ROOM]["shown"], "a panel hidden by someone else is shown again")

    wm.win[MPV]["iconic"] = True
    await settle()
    check(not wm.win[ROOM]["shown"], "panel hides while mpv is minimised")
    await settle()
    check(not wm.win[ROOM]["shown"], "...and is not restored while mpv stays minimised")
    wm.win[MPV]["iconic"] = False
    await settle()
    check(wm.win[ROOM]["shown"], "panel comes back with mpv")

    await p.toggle()
    await settle()
    check(not p.visible and not wm.win[ROOM]["shown"], "Alt+p hides the panel and the loop leaves it hidden")
    wm.win[MPV]["iconic"] = True
    await p.toggle()
    await settle()
    check(p.visible and not wm.win[ROOM]["shown"], "showing the panel while mpv is minimised waits for mpv")
    wm.win[MPV]["iconic"] = False
    await settle()
    check(wm.win[ROOM]["shown"], "...and appears when mpv is restored")

    # mpv recreated its window
    wm.win[OTHER_MPV] = dict(wm.win.pop(MPV), rect=(100, 100, 800, 500))
    winapi.find_mpv_window = lambda pid: OTHER_MPV
    await settle()
    check(p.mpv_hwnd == OTHER_MPV and wm.win[ROOM]["rect"][0] == 900,
          "follows a new mpv window (%s)" % (wm.win[ROOM]["rect"],))
    task.cancel()
    print("\nALL %d DOCK LOOP CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    asyncio.run(run())
