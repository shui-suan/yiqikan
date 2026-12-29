"""Two real desktop mpv processes and a relay outside the room's trust boundary."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile

from test_room_stall import Server, Stream, client, make_clip, submit, until
from yqk import room_transport as tr
from yqk.common import BridgeError
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from room_relay import RelayService


async def ask(player, action, **args):
    return await submit(player, "plugin.call", plugin_id="sync", action="room." + action, args=args)


async def exercise(host, guest, relay, code, origin):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await ask(guest, "leave")
    await ask(host, "leave")
    node = "127.0.0.1:%d" % relay.port
    options = dict(mode="relay", external=node, room="隔离小放映厅", name="山")
    try:
        await ask(host, "host", **options, code=tr.new_key())
    except BridgeError as error:
        assert error.code == "RELAY_FAILED"
    else:
        raise AssertionError("incorrect operator key accepted")
    assert a.local_server is a.net is a._relay is None and not relay._routes
    print("PASS wrong operator key rejected, no room or local listener left behind")
    state = await ask(host, "host", **options, code=code)
    assert state["relay_status"] == "relayed" and state["transport"] == "relay"
    assert state["relay_available"] and state["has_invitation"]
    addr = a.local_server._srv.sockets[0].getsockname()
    assert addr[0] == "127.0.0.1"
    invitation = (await ask(host, "invitation"))["invitation"]
    assert invitation.startswith("YQK4-relay ") and code not in invitation
    for player, action, args in ((host, "invitation", {}), (guest, "join", {"invite": invitation}),
                                 (guest, "create", {**options, "code": code})):
        try:
            await player.command("plugin.call", dict(plugin_id="sync", action="room." + action, args=args),
                                 "entry:browser-ext")
        except BridgeError as error:
            assert error.code == "FORBIDDEN"
        else:
            raise AssertionError("browser must not operate the relay")
    state = await ask(guest, "join", invitation=invitation, name="海")
    assert state["relay_status"] == "relayed"
    await until(lambda: len(a.members) == len(b.members) == 2)
    for player, sync in [(host, a), (guest, b)]:
        tls = sync.net.writer.get_extra_info("ssl_object")
        assert tls.version() == "TLSv1.3" and tls.session_reused
        raw = json.dumps([player.snapshot(), sync.get_ui_state()], ensure_ascii=False)
        assert all(x not in raw for x in [code, *invitation.split()[2:5]])
    print("PASS local-only host, both room TLS 1.3 PSK sessions verified, no keys in snapshots")
    await ask(host, "add", input=origin + "/clip.mkv", play=True)
    await until(lambda: a.current and b._on_current() and guest.frame_ready and host.frame_ready)
    await submit(host, "control.play", scope="room")
    await until(lambda: (guest.pos or 0) > .2)
    await submit(host, "control.pause", scope="room")
    await submit(host, "control.seek", scope="room", pos=12)
    await until(lambda: guest.m.get("pause") and abs((guest.pos or 0) - 12) < .3)
    await ask(host, "pulse", room_session=a._room_session, kind="tap")
    await ask(guest, "pulse", room_session=b._room_session, kind="hold", strength=3)
    await until(lambda: host.journal.current["moments"] and guest.journal.current["moments"])
    print("PASS real playback, pause, seek and resonance across relay")
    previous = b._room_session
    # Simulate a node restart, retain the room on the host PC.
    await relay.stop()
    await until(lambda: a._relay.status != "relayed" and not b._in_room())
    assert a._in_room() and host.frame_ready and a.current
    node2 = RelayService(code)
    try:
        await node2.start("127.0.0.1", int(node.split(":")[1]))
        await until(lambda: b._in_room() and b._room_session != previous and b._on_current()
                    and len(a.members) == 2, 20)
        assert a._relay.status == b._relay.status == "relayed"
        await submit(host, "control.play", scope="room")
        await until(lambda: (guest.pos or 0) > 13)
        pt = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
        assert abs(pt[0] - pt[1]) < .5
        print("PASS recovered after node restart; clocks within %.0f ms" % (abs(pt[0] - pt[1]) * 1000))
        links = [a._relay, b._relay]
        await ask(guest, "leave")
        await ask(host, "leave")
        await until(lambda: not node2._routes and not any(x._tasks for x in links))
        assert a.local_server is a.net is b.net is a._relay is b._relay is None
        print("PASS all relay tasks and rooms released on leave")
    finally:
        await node2.stop()


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    code = tr.new_key()
    relay = RelayService(code)
    server = Server()
    async with http:
        await relay.start("127.0.0.1", 0)
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port, control=True) as (host, _), \
                    client(root, "guest", server.port, control=True) as (guest, _):
                await exercise(host, guest, relay, code, origin)
        finally:
            await relay.stop()
            await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-relay-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
