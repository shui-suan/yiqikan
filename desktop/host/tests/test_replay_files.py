"""Real WebView2/WinForms picker, Python bridge and mpv, using a fresh profile.

Use --dual to verify two-window exclusion. Only the test process's own file
dialogs receive edit/confirm messages. No clipboard, keyboard or screen capture.
"""
import asyncio
import json
from pathlib import Path
import tempfile

import rig
from test_local_files import choose, rejected, request, start
from test_room_stall import make_clip


async def exercise(root, app):
    player = await start(app)
    entry = await player.until("demo.play.ready && demo.play.entry")
    await player.js(request("control.pause", {}))
    await player.until("demo.play.paused")
    await player.js(request("control.seek", dict(mode="absolute", pos=2)))
    await player.until("demo.play.paused && demo.play.pos>1 && demo.play.pos<4")
    load, save = "window.open_replay", "window.save_replay"
    open_args = dict(entry=entry, offset=.25)
    secret = "等片尾再说"
    author = dict(entry=entry, mode="create", events=[
        dict(kind="note", at=1, text=secret, unlock_at=30),
        dict(kind="quiz", at=8, text="猫猫在哪", options=["桌子", "柜子"], answer=1, reveal_at=18)])
    target = root / "彩色 🎬.yqk-replay.json"
    for name in ("replay.import", "REPLAY.EXPORT", " import ", "export", "replay_export"):
        await rejected(player, name, dict(entry=entry, text="raw"), "BAD_REQUEST")
    await rejected(player, "plugin.call", dict(plugin_id="replay", action="import", args={}), "BAD_REQUEST")
    await rejected(player, "plugin.call", dict(plugin_id="hall", action="import", args={}), "INVALID_AVATAR")
    await rejected(app, load, dict(open_args, path=str(target)), "BAD_REQUEST")
    await rejected(player, save, dict(author, path=str(target)), "BAD_REQUEST")

    async def busy():
        await rejected(player, save, author, "BUSY")

    assert await choose(app, load, open_args, while_open=busy) == {"cancelled": True}
    assert await choose(player, save, author) == {"saved": False, "cancelled": True}
    assert not target.exists()
    print("PASS host-only bridge commands, cancellation and shared dialog lock")
    saved = await choose(player, save, author, target)
    assert saved == {"saved": True, "cancelled": False, "count": 2}, saved
    raw = target.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and json.loads(raw)["events"] == author["events"]
    target.write_bytes(raw.ljust(65536))
    state = await choose(app, load, open_args, target)
    assert state.get("loaded") and state["offset"] == .25 and not state["quizzes"], state
    assert set(state) <= {"entry", "rev", "offset", "loaded", "quizzes", "count", "cancelled", "reactions"}
    assert state["count"] == 2 and not state["cancelled"]
    print("PASS exact 65536-byte private import with pending note and quiz")
    for data in (raw.ljust(65537), b"\xff", raw.replace(b'"note"', b'"<script>"')):
        target.write_bytes(data)
        assert await choose(app, load, open_args, target) == {"error": "INVALID_REPLAY"}
    still = await player.js(request("replay.get", dict(entry=entry)))
    assert still["rev"] == state["rev"] and still["loaded"] and not still["quizzes"]
    receipt = root / "回信.yqk-replay.json"
    rev = state["rev"]
    await player.js(request("replay.react", dict(entry=entry, rev=rev, text="也太可爱了")))
    response = dict(entry=entry, rev=rev, mode="receipt")
    assert await choose(app, save, response, receipt) == {"saved": True, "cancelled": False, "count": 1}
    events = json.loads(receipt.read_bytes())["events"]
    assert len(events) == 1 and events[0]["text"] == "也太可爱了"
    for page in {app, player}:
        public = await page.js("JSON.stringify(demo.events)")
        assert all(s not in public and s not in app.log() for s in (secret, target.name, receipt.name, "猫猫在哪"))
    print("PASS invalid tickets preserve track, no premature disclosures in UI, logs or receipt")
    large = root / "整场.yqk-replay.json"
    # Valid data whose escaped framing exceeds the usual 64 KiB pipe limit.
    rows = [dict(at=15 + i / 100, kind="note", text="暖" * 60 + "'" * 55) for i in range(200)]
    assert await choose(player, save, dict(author, events=rows), large) == {
        "saved": True, "cancelled": False, "count": 200}
    assert json.loads(large.read_bytes())["events"] == rows
    restored = await choose(app, load, open_args, large)
    assert restored["count"] == 200 and restored["rev"] > rev
    stale = root / "旧回执.yqk-replay.json"
    assert await choose(app, save, response, stale) == {"error": "STALE_REPLAY"}
    assert not stale.exists()
    print("PASS maximum event count, escaped frame size and stale receipt protection")


async def main():
    with tempfile.TemporaryDirectory(prefix="yqk-replay-dialogs-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        make_clip(root)
        app = rig.App(tmp, "viewer", args=[str(root / "test.mkv")])
        try:
            await exercise(root, app)
        finally:
            if hasattr(app, "hwnd"):
                await app.close()
            elif getattr(app, "proc", None) and app.proc.poll() is None:
                app.proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
