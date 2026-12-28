"""Two private desktop bridges and mpv players, real UDP on loopback only."""
import asyncio
import ipaddress
from pathlib import Path
import secrets
import socket
import tempfile
from unittest.mock import patch

from test_market_playback import desktop
from test_room_stall import Server, Stream, client, make_clip, now, submit, until
from yqk import lan_rooms, room_transport
from yqk.plugins import room_api

LOCAL = "127.0.0.1"


async def call(window, action, error="", **args):
    result = await window.ask("plugin.call", plugin_id="sync", action="room." + action, args=args)
    if error:
        assert not result["ok"] and result["error"]["code"] == error, result.get("error")
        return
    assert result["ok"], result.get("error")
    return result["data"]


async def exercise(host, guest, owner, peer, url):
    a, b = host.plugins["sync"], guest.plugins["sync"]
    await call(owner, "leave")
    await call(peer, "leave")
    data = await call(owner, "host", address=LOCAL, name="房主", room="周末放映", mode="lan", discoverable=True)
    assert data["lan_discovery"] and data["discoverable"] and a.local_server and not a._lan.pairing.key
    assert a._lan.beacon.sock.getsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL) == 1
    await call(owner, "lan_code", error="STALE_ROOM", room_session="old")
    code = (await call(owner, "lan_code", room_session=a._room_session))["code"]
    invite = (await call(owner, "invitation"))["invitation"]
    key = room_transport.read_invite(invite)[2]
    assert len(code) == 22 and code not in invite and key not in code
    packet = a._lan.beacon.packet
    assert code.encode() not in packet and key.encode() not in packet
    assert lan_rooms.parse(packet, LOCAL) is not None
    start = now()
    results = (await call(peer, "discover"))["rooms"]
    assert len(results) == 1
    row = results[0]
    assert row["room"] == "周末放映" and row["owner"] == "房主" and row["port"] == a.local_server.port
    assert set(row) == {"id", "address", "port", "owner", "version", "room"}
    print(f"PASS one deduplicated offer in {now() - start:.3f}s, TTL 1, no secrets on UDP")
    await call(peer, "lan_join", error="BAD_REQUEST", id=row["id"], code=code, address=LOCAL)
    await call(peer, "lan_join", error="BAD_KEY", id=row["id"], code="bad")
    await call(peer, "lan_join", error="AUTH_FAILED", id=row["id"], code=secrets.token_urlsafe(16))
    assert not b.net and len(a.members) == 1
    await call(peer, "lan_join", error="STALE_DISCOVERY", id=row["id"], code=code)
    fresh = (await call(peer, "discover"))["rooms"][0]
    assert fresh["id"] != row["id"]
    start = now()
    state = await call(peer, "lan_join", id=fresh["id"], code=code, name="朋友")
    assert state["connected"] and not state["discoverable"] and state["transport"] == "lan"
    await until(lambda: len(a.members) == len(b.members) == 2)
    channel = b.net.writer.get_extra_info("ssl_object")
    assert channel.version() == "TLSv1.3" and channel.session_reused
    await call(peer, "lan_code", error="FORBIDDEN", room_session=b._room_session)
    assert all(k not in str(events) for k in (key, code) for events in
               (state, owner.seen("plugin.event"), peer.seen("plugin.event")))
    print(f"PASS wrong code rejected, authenticated TLS 1.3 room join in {1000*(now()-start):.0f} ms")
    # Check that existing 256-bit invitations still connect to this same room.
    r, w = await asyncio.open_connection(LOCAL, row["port"], ssl=room_transport.context(key))
    try:
        assert b"welcome" in await asyncio.wait_for(r.readline(), 3)
    finally:
        w.close()
        await w.wait_closed()
    await a.on_call("add", {"input": url, "play": True})
    await until(lambda: host.frame_ready and guest.frame_ready and a._on_current() and b._on_current(), 10)
    await submit(host, "control.play", scope="room")
    await until(lambda: all(not p.m["pause"] and (p.pos or 0) > .5 for p in (host, guest)))
    pts = await asyncio.gather(host.mpv.get("time-pos"), guest.mpv.get("time-pos"))
    assert abs(pts[1] - pts[0]) < .5, pts
    await submit(host, "control.pause", scope="room")
    await until(lambda: all(p.m["pause"] for p in (host, guest)))
    pairing, beacon = a._lan.pairing, a._lan.beacon
    await call(owner, "leave")
    await until(lambda: b.net is None)
    assert beacon.sock.fileno() == -1 and not pairing.key and not a._lan.beacon
    assert (await call(peer, "discover"))["rooms"] == []
    print(f"PASS legacy key, synchronized playback / pause, PTS delta {abs(pts[1]-pts[0])*1000:.0f} ms, "
          "host leave revokes code and beacon")


async def main(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, LOCAL, 0)
    url = "http://%s:%d/clip.mkv" % (LOCAL, http.sockets[0].getsockname()[1])
    bootstrap = Server()
    async with http:
        await bootstrap.start(host=LOCAL, port=0)
        try:
            async with client(root, "host", bootstrap.port, control=True) as (host, _), \
                    client(root, "guest", bootstrap.port, control=True) as (guest, _), \
                    desktop(host) as owner, desktop(guest) as peer:
                # Restrict this test to a fresh port on the loopback adapter.
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
                    reserve.bind((LOCAL, 0))
                    port = reserve.getsockname()[1]
                with patch.object(lan_rooms, "_NETWORKS", [ipaddress.ip_network("127.0.0.0/8")]), \
                        patch.object(lan_rooms, "_PORT", port), \
                        patch.object(room_api, "networks", return_value=[{"address": LOCAL, "kind": "lan"}]), \
                        patch.object(room_api, "usable", side_effect=lambda ip: str(ip) == LOCAL):
                    await exercise(host, guest, owner, peer, url)
        finally:
            await bootstrap.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-lan-") as tmp:
        asyncio.run(main(Path(tmp).resolve()))
