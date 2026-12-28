"""Exercise native PNG and bitmap pasting only on a private Win32 window station.

Add --mpv to pass a real control.screenshot result through the host.
"""
import asyncio
from pathlib import Path
import os
import sys
import tempfile

from test_window import host_check


async def capture(root):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "acceptance"))
    from test_room_stall import client, Server, submit, until
    from test_player import CHECK_VIDEO

    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        async with client(root, "frame", server.port) as (b, _):
            await submit(b, "open", input=str(CHECK_VIDEO))
            await until(lambda: b.frame_ready)
            result = await submit(b, "control.screenshot")
            assert result.keys() == {"filename"}
            return str(b.store.dir), result["filename"]
    finally:
        await server.stop()


def main():
    with tempfile.TemporaryDirectory(prefix="yqk-clipboard-") as tmp:
        root = Path(tmp)
        (root / "screenshots").mkdir()
        (root / "kept").write_bytes(b"unrelated")
        os.link(root / "kept", root / "screenshots" / "Yiqikan-20261228-124959-012345abcdef.png")
        frame = asyncio.run(capture(root)) if "--mpv" in sys.argv else ()
        host_check(tmp, "frame_clipboard", "FrameChecks", tmp, *frame)
        assert (root / "kept").read_bytes() == b"unrelated"


if __name__ == "__main__":
    main()
