"""Two real headless mpv windows, TLS room and named pipes. No external traffic."""
import argparse
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import statistics
import sys
import tempfile

from test_room_stall import Stream, client, make_clip, until
from yqk import room_transport, runtime
from yqk.common import now
from yqk.server import Server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_bridge import Entry
from test_integration import start_lag_proxy


class Inbox(list):
    def __init__(self):
        super().__init__()
        self.acts = []

    def append(self, msg):
        super().append(msg)
        payload = msg["payload"]
        if msg["type"] == "plugin.event" and payload.get("name") == "room.act":
            self.acts.append((now(), payload["data"]))


async def pipe(bridge, stack):
    entry = Entry(runtime.instances(bridge.store.dir)[0])
    entry.events = Inbox()
    assert (await entry.connect())["ok"]
    stack.callback(entry.close)
    assert (await entry.ask("subscribe", topics=["plugins"]))["ok"]
    await bridge.enable_plugin("hall")
    sync = bridge.plugins["sync"]
    assert sync.get_ui_state()["hall"] and sync.net.writer.get_extra_info("ssl_object")

    async def call(command, **args):
        args["room_session"] = sync._room_session
        res = await entry.ask("plugin.call", plugin_id="sync", action="room." + command, args=args)
        assert res["ok"], res
        return res["data"]

    return call, entry.events.acts


async def exercise(host, guest, room, url, delay):
    h, g = host[0], guest[0]
    hs, gs = h.plugins["sync"], g.plugins["sync"]
    with ExitStack() as stack:
        left, first = await pipe(h, stack)
        right, second = await pipe(g, stack)
        await left("look", look={"kind": "cat", "hue": 28})
        await until(lambda: (gs.members["host"].get("look") or {}).get("hue") == 28)
        await left("add", input=url, play=True)
        await until(lambda: h.frame_ready and g.frame_ready)
        assert (await left("act", a="popcorn", to="guest"))["sent"]
        await until(lambda: first and second)
        assert second[-1][1] == {"from": "host", "a": "popcorn", "to": "guest",
                                  "room_session": gs._room_session}
        await right("act", a="laugh")
        await until(lambda: len(first) == len(second) == 2)
        assert first[-1][1]["from"] == "guest"
        await right("act", a="popcorn", to="host")
        await until(lambda: len(first) == len(second) == 3)
        assert first[-1][1]["relay"] == second[-1][1]["relay"] == 2
        first.clear()
        second.clear()
        await h.command("control.play", {"scope": "room"}, "entry:desktop")
        await until(lambda: not room.paused and (g.pos or 0) > .6 and (h.pos or 0) > .6
                    and hs._can_point() and gs._can_point() and hs.rs["rev"] == gs.rs["rev"])
        await asyncio.sleep(.3)
        revision = room.rev
        for _, seeks in (host, guest):
            seeks.clear()
        logs = [await call("chat_log") for call in (left, right)]
        assert not (await left("act", a="point", on=True, pts=[[0, 1]], room_item_id=-1))["sent"]
        assert hs.get_ui_state()["playback"]["rev"] == revision
        for stale in (revision - 1, True, str(revision)):
            assert not (await left("act", a="point", on=True, pts=[[0, 1]], room_revision=stale))["sent"]
        sent = []
        count = 24
        for n in range(count):
            sent.append(now())
            pts = [[n / count, .375], [(n+1) / count, .4]]
            assert (await left("act", a="point", pts=pts, on=True, room_revision=revision))["sent"]
            await asyncio.sleep(.08)
        assert (await left("act", a="point", on=False))["sent"]
        # Separate lagged connections. Either end can receive pen-up first.
        await until(lambda: all(events and events[-1][1].get("on") is False for events in (first, second)))
        assert len(first) == len(second) == count + 1, (len(first), len(second))
        assert not second[-1][1]["pts"]
        for i, (_, msg) in enumerate(second[:-1]):
            assert msg["room_item_id"] == gs.current and msg["room_revision"] == revision
            assert msg["on"] and msg["pts"] == [[round(i/count, 4), .375], [round((i+1)/count, 4), .4]]
        lat = [(t-s)*1000 for s, (t, _) in zip(sent, second[:-1])]
        assert [await call("chat_log") for call in (left, right)] == logs
        assert room.rev == revision and not room.paused
        positions = await asyncio.gather(h.mpv.get("time-pos"), g.mpv.get("time-pos"))
        diff = abs(positions[0] - positions[1])
        assert diff < .35 and min(positions) > 2
        assert not host[1] and not guest[1], "hall traffic forced a seek"
        await h.command("control.pause", {"scope": "room"}, "entry:desktop")
        await until(lambda: room.paused and h.m.get("pause") and g.m.get("pause")
                    and hs._can_point() and gs._can_point() and hs.rs["rev"] == gs.rs["rev"])
        assert room.rev != revision
        assert not (await right("act", a="point", on=True, pts=[[0, 1]], room_revision=revision))["sent"]
        assert (await right("act", a="point", on=True, pts=[[0, 1]]))["sent"]
        await until(lambda: first[-1][1].get("pts") == [[0, 1]])
        await right("private")
        assert gs.private
        assert not (await right("act", a="point", on=True, pts=[[.33, .32]]))["sent"]
        num = len(second)
        assert (await left("act", a="point", on=True, pts=[[.8, .1]]))["sent"]
        await left("act", a="wave")
        await until(lambda: second[-1][1]["a"] == "wave")
        assert len(second) == num+1, "guest in personal playback saw a shared pointer"
        await right("back")
        await until(lambda: gs._can_point() and gs.rs["rev"] == room.rev)
        assert (await left("act", a="point", on=True, pts=[[.71, .14]]))["sent"]
        await until(lambda: second[-1][1].get("pts") == [[.71, .14]])
        print(json.dumps(dict(one_way_delay_ms=delay, count=count, pointer_median_ms=round(statistics.median(lat), 2),
                              pointer_max_ms=round(max(lat), 2), playback_delta_ms=round(diff*1000, 2),
                              hall_seeks=0, private_filtered=True)))


async def main(delay):
    with tempfile.TemporaryDirectory(prefix="yqk-hall-") as tmp:
        root = Path(tmp)
        stream = Stream(make_clip(root))
        stream.resume.set()
        http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
        url = "http://127.0.0.1:%d/test.mkv" % http.sockets[0].getsockname()[1]
        code, server = room_transport.new_key(), Server()
        async with http:
            await server.start(host="127.0.0.1", port=0, tls=room_transport.context(code, server=True))
            proxy = None
            try:
                port = server.port
                if delay:
                    proxy, port = await start_lag_proxy(port, delay/1000, delay/4000)
                invite = room_transport.invite("server", "127.0.0.1:%d" % port, code, "test")
                async with client(root, "host", port, invitation=invite) as host, \
                        client(root, "guest", port, invitation=invite) as guest:
                    await exercise(host, guest, server.rooms["test"], url, delay)
            finally:
                if proxy:
                    proxy.close()
                    await proxy.wait_closed()
                await server.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delay-ms", type=int, default=0)
    asyncio.run(main(parser.parse_args().delay_ms))
