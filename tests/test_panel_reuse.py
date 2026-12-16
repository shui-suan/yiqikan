# -*- coding: utf-8 -*-
"""Panel browser reuse rules (headless Chrome):
  * a leftover background browser with no window is restarted;
  * a browser that already shows a panel (second mpv) is shared: new window.
"""
import asyncio
import logging
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import check, PASSED, until  # noqa: E402
from yqk.config import Config  # noqa: E402
from yqk.panel import Panel  # noqa: E402

logging.basicConfig(level=logging.WARNING)
CHROME = sys.argv[1] if len(sys.argv) > 1 else (shutil.which("google-chrome") or shutil.which("chromium"))
SCRIPT_DIR = os.path.join(HERE, "..", "scripts", "yiqikan")


class NoMpv:
    async def get(self, *a):
        return None

    async def set(self, *a):
        return True


def make(profile):
    cfg = Config({"panel_browser": CHROME, "panel_profile": profile,
                  "panel_extra_args": "--headless=new --no-sandbox --disable-gpu"})
    return Panel(cfg, os.path.abspath(SCRIPT_DIR), NoMpv(), lambda c, t: None, lambda: None)


async def main():
    profile = tempfile.mkdtemp(prefix="yqkprof")
    a = make(profile)
    await a.start()
    check(a.started and not a.reused and a.proc is not None, "first panel launches its own browser")
    pid_a = a.proc.pid

    b = make(profile)
    await b.start()
    check(b.started and b.reused and b.room.target_id != a.room.target_id, "second panel shares the browser in a new window")
    await b.stop()
    check(a.started, "closing the second panel leaves the first one alone")

    # simulate Edge's background mode: every window closed, process still alive
    await a.cdp.send("Target.closeTarget", {"targetId": a.room.target_id})
    await asyncio.sleep(1.0)
    alive = a.proc.poll() is None
    infos = []
    if alive:
        infos = [t for t in (await a.cdp.send("Target.getTargets"))["targetInfos"] if t["type"] == "page"]
    print("    leftover browser alive=%s pages=%d" % (alive, len(infos)))
    c = make(profile)
    await c.start()
    check(c.started and not c.reused, "a browser without windows is restarted instead of reused")
    check(await until(lambda: a.proc.poll() is not None, 5) or not alive, "the leftover process exited (was pid %d)" % pid_a)
    await c.stop()
    check(await until(lambda: c.proc.poll() is not None, 5), "browser closed on stop")
    print("\nALL %d REUSE CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    asyncio.run(main())
