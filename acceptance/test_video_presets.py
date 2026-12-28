"""Verify the shipped mpv renderer under an invisible HWND. No desktop capture."""
import asyncio
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from queue import Queue
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import zlib

from test_room_stall import client, Server, submit, until
from test_tracks import CHECK_VIDEO
from yqk import danmaku


@contextmanager
def hidden_parent():
    # Windows' software D3D11 backend works without a physical GPU. The hidden
    # parent must process messages while mpv creates/destroys the child window.
    if os.name != "nt":
        raise RuntimeError("Windows mpv and D3D11 WARP required")
    ready = Queue()
    user = ctypes.windll.user32

    def pump():
        user.CreateWindowExW.restype = wintypes.HWND
        hwnd = user.CreateWindowExW(0, "STATIC", "Test", 0x80000000, -10000, -10000, 640, 360,
                                    None, None, None, None)
        ready.put((hwnd, ctypes.windll.kernel32.GetCurrentThreadId()))
        if hwnd:
            msg = wintypes.MSG()
            while user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user.DispatchMessageW(ctypes.byref(msg))
            user.DestroyWindow(wintypes.HWND(hwnd))

    thread = Thread(target=pump, daemon=True)
    thread.start()
    handle, tid = ready.get(timeout=3)
    assert handle
    try:
        yield handle
    finally:
        user.PostThreadMessageW(tid, 0x12, 0, 0)
        thread.join(timeout=3)
        assert not thread.is_alive()


def pixels(path):
    # Force unfiltered lossless 8-bit RGB PNG. Compare decoded pixels, not
    # incidental compression, ICC or metadata differences between screenshots.
    raw = path.read_bytes()
    width, height, depth, kind = struct.unpack_from(">IIBB", raw, 16)
    assert depth == 8 and kind == 2
    buf = bytearray()
    at = 8
    while at < len(raw):
        n, tag = struct.unpack_from(">I4s", raw, at)
        if tag == b"IDAT":
            buf.extend(raw[at+8:at+8+n])
        at += n + 12
    data = zlib.decompress(buf)
    stride = 1 + width * 3
    assert len(data) == height * stride and not any(data[::stride])
    return b"".join(data[i+1:i+stride] for i in range(0, len(data), stride))


async def exercise(b, root):
    m = b.mpv
    await submit(b, "open", input=str(CHECK_VIDEO))
    await until(lambda: b.frame_ready)
    await m.set("pause", True)
    assert await m.get("current-vo") == "gpu-next"
    await submit(b, "control.brightness", value=4)
    await m.set("contrast", -3)
    sub = root / "captions.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:08,000\nCaption\n", encoding="utf-8")
    await submit(b, "control.subtitle_file", entry=b.entry, path=str(sub))
    ass = root / "overlay.ass"
    ass.write_text(danmaku.to_ass([(0, 1, 25, 0xff00ff, "Moving")], size=60, opacity=1)[0], encoding="utf-8-sig")
    await b.set_overlay("danmaku/danmaku", str(ass), "弹幕")
    await m.command("seek", 2, "absolute+exact")
    for _ in range(100):
        # seek returns before mpv invalidates the previous frame's subtitles.
        if ((await m.get("time-pos") or 0) >= 1.9 and not await m.get("seeking")
                and await m.get("sub-text") == "Caption"
                and "Moving" in (await m.get("secondary-sub-text") or "")):
            break
        await asyncio.sleep(.03)
    else:
        raise AssertionError("both subtitle tracks must decode at the reference frame")
    sid = await m.get("secondary-sid")
    assert (await b.mpv.get("time-pos")) >= 1.9
    keys = ("brightness", "contrast", "saturation", "gamma")

    async def levels():
        return [await m.get(k) for k in keys]

    async def screen(mode="video"):
        path = root / "screen.png"
        await m.command("screenshot-to-file", str(path), mode)
        return pixels(path)

    async def install(name):
        pid = "yiqikan." + name
        info = await submit(b, "market.detail", id=pid)
        assert info["manifest"]["permissions"] == ["video.color"]
        await submit(b, "market.install", id=pid, version="1.0.0", grants=["video.color"], sha256=info["sha256"])
        return pid

    orig = await screen()
    captions = await screen("subtitles")
    assert captions != orig
    assert await levels() == [4, -3, 0, 0]
    for name, wanted in (("low-light", [-6, -11, -6, 3]), ("vivid", [5, 5, 16, 0]), ("film", [2, 3, -10, 5])):
        pid = await install(name)
        # The bridge flushes changes on its serialized playback queue.
        await until(lambda: b.market.presets.color.get("brightness") == [4, wanted[0]])
        assert await levels() == wanted
        await until(lambda: b.m.get("brightness") == wanted[0])
        assert b.playback_state()["brightness"] == 4
        shot = await screen()
        assert len(shot) == len(orig)
        changed = sum(orig[i:i+3] != shot[i:i+3] for i in range(0, len(shot), 3))
        print(name, "RGB pixels changed", changed, "/", len(shot)//3, "levels", wanted)
        assert changed > len(shot) // 30
        assert await m.get("secondary-sid") == sid and "Moving" in await m.get("secondary-sub-text")
        assert await m.get("sub-text") == "Caption" and await m.get("secondary-sub-delay") == 0
        assert await screen("subtitles") != shot
    await submit(b, "market.permissions", id=pid, grants=[])
    await until(lambda: not b.market.presets.color)
    assert await levels() == [4, -3, 0, 0]
    assert await screen() == orig and await screen("subtitles") == captions
    print("permission revoked, 0 RGB pixel differences with and without both subtitle tracks")
    pid = "yiqikan.low-light"
    await submit(b, "market.toggle", id=pid, enabled=True)
    await until(lambda: b.market.presets.color)
    await submit(b, "control.brightness", value=-97)
    await until(lambda: b.m.get("brightness") == -100)
    assert b.playback_state()["brightness"] == -97
    await submit(b, "market.uninstall", id=pid)
    await until(lambda: not b.market.presets.color)
    assert await levels() == [-97, -3, 0, 0]
    print("PASS switch in place, no drift, clamped slider baseline restored after uninstall")
    await submit(b, "control.video_view", entry=b.entry, reset=True)
    assert await levels() == [0, -3, 0, 0]
    await submit(b, "market.toggle", id="yiqikan.vivid", enabled=True)
    await until(lambda: b.market.presets.color)
    reference = await screen()
    original = await levels()
    for field, amount in (("contrast", 99), ("saturation", 40), ("gamma", 12)):
        result = await submit(b, "control.video_view", entry=b.entry, **{field: amount})
        assert result["tuning"]["preset"] and result["tuning"][field] == amount
    assert await levels() == [1, 100, 56, 12]
    manual = await screen()
    assert reference != manual
    await submit(b, "control.video_view", entry=b.entry, reset=True)
    assert await levels() == original and await screen() == reference
    assert await m.get("secondary-sid") == sid
    await submit(b, "market.toggle", id="yiqikan.vivid", enabled=False)
    await until(lambda: not b.market.presets.color)
    assert await levels() == [0, -3, 0, 0]
    print("PASS slider + preset, RGB frame exactly restored; custom contrast and overlay intact")


async def main(root):
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        with hidden_parent() as handle:
            extra = ("--vo=gpu-next", "--gpu-context=d3d11", "--d3d11-warp=yes", "--gpu-sw=yes",
                     "--wid=" + str(handle), "--screenshot-png-filter=0", "--screenshot-high-bit-depth=no",
                     "--dither-depth=no")
            async with client(root, "viewer", server.port, extra=extra) as (b, _):
                await exercise(b, root)
    finally:
        await server.stop()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-test-color-") as temp:
        asyncio.run(main(Path(temp)))
