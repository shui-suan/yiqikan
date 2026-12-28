"""Loopback DAV with independent sessions and two real mpv players."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.parse import quote

from test_room_stall import client, Server, submit, until, make_clip
from test_market_playback import desktop
from yqk import webdav
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import test_webdav as fixture


async def ask(panel, kind, **fields):
    msg = await panel.ask(kind, **fields)
    assert msg["ok"], (kind, msg.get("error"))
    return msg["data"]


async def exercise(root, port, endpoint):
    async with client(root, "host", port, control=True) as (host, _), \
            client(root, "guest", port, control=True) as (guest, _), \
            desktop(host) as owner, desktop(guest) as peer:
        a, b = host.plugins["sync"], guest.plugins["sync"]
        single, neighbor = root / "show EP2.mkv", root / "show EP10.mkv"
        for name in (single, neighbor):
            os.link(root / "test.mkv", name)
        await submit(host, "open", input=str(single))
        await until(lambda: host.frame_ready and host.m["path"] == str(single))
        suggestion = await ask(owner, "control.next_episode", entry=host.entry)
        assert suggestion["episode"] == 10 and str(root) not in str(suggestion)
        await ask(owner, "control.next_episode", entry=host.entry, token=suggestion["token"])
        await until(lambda: host.frame_ready and host.m["path"] == str(neighbor))
        assert not a.items and not b.items
        print("PASS EP2 -> EP10, local one-click playback without room or folder disclosure")

        def connect(panel):
            return ask(panel, "library.connect", url=endpoint, username="小明", password="验证",
                       allow_http=True, allow_private=True)
        one, two = await asyncio.gather(connect(owner), connect(peer))
        ident, other = one["items"][0]["id"], two["items"][0]["id"]
        assert ident != other and one["items"][0]["name"] == fixture.FILE
        assert not (await peer.ask("library.play", id=ident))["ok"]
        await ask(owner, "library.play", id=ident)
        await until(lambda: host.frame_ready and host.playback_state()["title"] == "私有片库")
        assert not (await owner.ask("plugin.call", plugin_id="sync", action="room.share",
                                   args=dict(entry=host.entry, room_session=a._room_session)))["ok"]
        assert not a.items and not b.items
        print("PASS separate DAV sessions, private playback, raw URL share refused")
        await ask(owner, "library.share", id=ident, room_session=a._room_session)
        await until(lambda: a.current and a.loaded_item == a.current and b._missing_now())
        assert len(a.items) == 1 and a.items[0]["kind"] == "file"
        assert a.items[0]["title"].startswith("私有片库影片")
        assert not (await peer.ask("library.match", id=other, room_item_id="0",
                                   room_session=b._room_session))["ok"]
        await ask(peer, "library.match", id=other, room_item_id=str(b.current), room_session=b._room_session)
        await until(lambda: b.loaded_item == b.current and b.synced and a.synced and guest.frame_ready)
        await submit(host, "control.play", scope="room")
        await until(lambda: all((x.pos or 0) > 0.35 for x in (host, guest)))
        await submit(host, "control.pause", scope="room")
        await until(lambda: host.m["pause"] and guest.m["pause"])
        await submit(host, "control.seek", scope="room", pos=17)
        await until(lambda: all(abs((x.pos or 0) - 17) < .3 for x in (host, guest)))
        pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        assert abs(pts[0] - pts[1]) < .2
        print("PASS dual private stream playback + pause + room seek; delta %.0f ms" %
              (1000 * abs(pts[0] - pts[1])))
        await submit(host, "control.seek", scope="room", pos=38.5)
        await until(lambda: all((x.pos or 0) > 38 for x in (host, guest)))
        await submit(host, "control.play", scope="room")
        await until(lambda: a.rs["ended"] and b.rs["ended"], seconds=8)
        print("PASS publisher timeline ends the room without a private file report")
        for panel in (owner, peer):
            assert not any(v in panel.raw for v in ("/yqk-dav/", endpoint, "验证", fixture.AUTH))
        for value in (str(a.items), str(b.items), str(host.store.load()), str(guest.store.load())):
            assert not any(v in value for v in (fixture.FILE, "/yqk-dav/", "验证", endpoint, fixture.AUTH))
        for panel in (peer, owner):
            await ask(panel, "library.disconnect")
        assert not host._library.library and not guest._library.library
        print("PASS no remote paths, credentials or relay URLs in UI/room/queue; disconnect both")


async def main(root):
    http = fixture.ThreadingHTTPServer(("127.0.0.1", 0), fixture.Fixture)
    http.movie = make_clip(root)
    http.requests, http.status, http.block, http.content_range = [], None, None, None
    http.xml = fixture.listing(fixture.response(quote(fixture.ROOT), True),
                               fixture.response(quote(fixture.ROOT + fixture.FILE), size=len(http.movie)))
    http.handle_error = lambda *args: None  # mpv cancels in-flight ranges on seeks
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        # Only this synthetic fixture may use a loopback origin.
        factory = webdav.Library
        with patch.object(webdav, "Library", lambda **kw: factory(**kw, allow_loopback=True)):
            await exercise(root, server.port, "http://127.0.0.1:%s%s" % (http.server_port, fixture.ROOT))
    finally:
        await server.stop()
        http.shutdown()
        http.server_close()
        thread.join(3)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-dav-") as temp:
        asyncio.run(main(Path(temp).resolve()))
