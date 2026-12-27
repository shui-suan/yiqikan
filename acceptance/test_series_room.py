"""Resolve Bilibili metadata offline, then queue real selections in a two-mpv room.

Only the metadata fetch is replaced. Local HTTP video, IPC requests, both
clients, server validation, playlist broadcasts and the queue store are real.
"""
import asyncio
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, submit, until
from yqk.common import MAX_LINE, encode
from yqk.series import _Lookup


VID = "BV17Ky6zqETA"
BASE = "https://www.bilibili.com/video/" + VID + "/"


def url(part):
    return BASE + ("?p=" + str(part) if part > 1 else "")


def metadata(worker, source):
    assert source == ("video", VID), source
    return [dict(url=url(i), title="第%d集" % i + ("星" * 190 if i > 4 else ""),
                 duration=100 + i, cookie="PrivateHeaders", stream="PrivateStreamURL")
            for i in range(1, 201)]


async def ask(page, kind, **args):
    result = await page.ask(kind, **args)
    assert result["ok"], (kind, result.get("error"))
    return result["data"]


async def selections(host, friend, room, viewer, other, sent):
    owner, peer = host.plugins["sync"], friend.plugins["sync"]
    room_initial = (room.rev, room.current, host.entry, friend.entry)
    playing = await friend.mpv.get("time-pos")
    initial_queues = [b.store.load()["items"] for b in (host, friend)]
    with patch.object(_Lookup, "fetch", metadata):
        page = await ask(viewer, "series.resolve", url=BASE + "?p=3&token=PrivateSource")
    assert page["count"] == 200 and page["room_session"] == owner._room_session
    token = page["token"]
    items = list(page["items"])
    while page["has_more"]:
        page = await ask(viewer, "series.page", token=token, offset=len(items))
        assert page["items"] and page["offset"] == len(items)
        items.extend(page["items"])
    assert [item["index"] for item in items] == list(range(1, 201))
    assert all(set(item) == {"index", "url", "title", "duration"} for item in items)
    assert not any(secret in viewer.raw for secret in ("PrivateHeaders", "PrivateStreamURL", "PrivateSource"))
    assert len(room.items) == 1

    batch = dict(token=token, target="room", indices=[3, 1], room_session=owner._room_session)
    invalid = await viewer.ask("series.add", **dict(batch, room_session="old"))
    assert invalid["error"]["code"] == "STALE_ROOM"
    assert not any(msg["t"] == "pl_add" for msg in sent)
    expected = [(url(i), "第%d集" % i) for i in (1, 3)]
    for _ in range(2):
        previous = peer._playlist_rev
        assert (await ask(viewer, "series.add", **batch))["submitted"] == 2
        await until(lambda: peer._playlist_rev > previous and len(owner.items) == 3)
        for target in (owner, peer, room):
            assert [(r["uri"], r["title"]) for r in target.items[1:]] == expected
    assert [b.store.load()["items"] for b in (host, friend)] == initial_queues
    print("PASS selected P1 and P3 in order, stale room refused, duplicate submission kept one copy")

    personal = dict(token=token, target="personal", indices=[4, 2], group="本机追番", tags=["自己看"])
    result = await ask(viewer, "series.add", **personal)
    assert result["added"] == 2 and (await ask(viewer, "series.add", **personal))["added"] == 0
    labels = await ask(viewer, "queue.labels", ids=result["ids"])
    assert all(item["group"] == personal["group"] and item["tags"] == personal["tags"]
               for item in labels["items"])
    assert [item["uri"] for item in host.store.load()["items"][-2:]] == [url(2), url(4)]
    assert len(peer.items) == len(room.items) == 3
    assert len([msg for msg in sent if msg["t"] == "pl_add"]) == 2
    assert url(2) not in other.raw and url(4) not in other.raw
    print("PASS personal P2 and P4 stayed private and labelled")

    # This exceeds a single 64 KiB frame unless the room projection budgets titles.
    full = dict(batch, indices=list(range(200, 0, -1)))
    assert (await ask(viewer, "series.add", **full))["submitted"] == 200
    await until(lambda: len(peer.items) == len(owner.items) == 201, 10)
    expected_urls = [url(i) for i in (1, 3, 2, *range(4, 201))]
    for target in (owner, peer, room):
        assert [item["uri"] for item in target.items[1:]] == expected_urls
    uplink = [msg for msg in sent if msg["t"] == "pl_add"]
    assert len(uplink) == 3 and all(msg["queue_only"] and not msg["select"] for msg in uplink)
    size = len(encode(uplink[-1]))
    assert size <= MAX_LINE and len(uplink[-1]["items"]) == 200
    assert not any(msg["t"] == "ctl" for msg in sent)
    wire = json.dumps(sent, ensure_ascii=False) + other.raw
    for private in ("本机追番", "自己看", "PrivateHeaders", "PrivateStreamURL", "PrivateSource", token):
        assert private not in wire, private
    assert friend.store.load()["items"] == initial_queues[1]
    assert len(host.store.load()["items"]) == len(initial_queues[0]) + 2
    await until(lambda: friend.pos is not None and friend.pos > playing + .5)
    assert (room.rev, room.current, host.entry, friend.entry) == room_initial
    assert not room.paused and owner._on_current() and peer._on_current()
    print("PASS 200 rows in one %d-byte frame, no autoplay, both mpv instances stayed on the original film" % size)


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port, control=True) as (host, _), \
                    client(root, "peer", server.port, control=True) as (friend, _):
                owner = host.plugins["sync"]
                await owner.on_call("add", {"input": origin + "/film.mkv", "play": True})
                await until(lambda: host.frame_ready and friend.frame_ready)
                await submit(host, "control.play", scope="room")
                await until(lambda: not host.m["pause"] and (friend.pos or 0) > .2)
                async with desktop(host) as viewer, desktop(friend) as other:
                    sent, send = [], owner.net.send

                    def trace(msg):
                        sent.append(msg)
                        return send(msg)

                    with patch.object(owner.net, "send", trace):
                        await selections(host, friend, server.rooms["test"], viewer, other, sent)
        finally:
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-series-room-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
