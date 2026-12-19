"""Benchmark encoding and local enqueue with bounded room-size fixtures.

Optional TCP loopback includes client-side JSON decoding. Neither mode
measures TLS, WAN transfer, WebView rendering or mpv decoding.
"""
import argparse
import asyncio
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


class Writer:
    def get_extra_info(self, name):
        return None


def make_room(videos):
    from yqk.server import Room
    room = Room("bench")
    room.items = [dict(id=i, kind="url", uri="https://example.org/video/%d" % i,
                       title="自然笔记 · 第%d集" % i, by="Alice") for i in range(1, videos + 1)]
    room.next_id = videos + 1
    return room


def run(members, videos, rounds):
    from yqk.server import Conn, Member, Server
    room, server = make_room(videos), Server()
    conns = [Conn(None, Writer()) for _ in range(members)]
    for i, conn in enumerate(conns):
        name = "member-%02d" % i
        room.members[name] = Member(conn, name, name)
    results = []
    for i in range(rounds + 1):
        room.plrev += 1
        event = room.playlist_msg("Alice", "move")
        start = time.perf_counter_ns()
        server._broadcast(room, event)
        duration = (time.perf_counter_ns() - start) / 1e6
        if i:
            results.append(duration)
        frames = [c.queue.get_nowait() for c in conns]
        for c, frame in zip(conns, frames):
            if hasattr(c, "queued_bytes"):
                c.queued_bytes -= len(frame)
        assert all(f == frames[0] for f in frames)
        assert json.loads(frames[0])["plrev"] == room.plrev
    return {"members": members, "videos": videos, "rounds": rounds, "frame_bytes": len(frames[0]),
            "queued_payload_bytes": len(frames[0]) * len(set(map(id, frames))),
            "median_ms": round(statistics.median(results), 4),
            "p95_ms": round(sorted(results)[int(len(results) * .95)], 4)}


async def loopback(members, videos, rounds):
    from yqk.server import Server
    from yqk.netclient import NetClient
    room, server = make_room(videos), Server()
    server.rooms[room.name] = room
    await server.start("127.0.0.1", 0)
    clients, tasks, samples = [], [], []
    inboxes = [asyncio.Queue() for _ in range(members)]

    def receive(inbox, msg):
        if msg["t"] in ("room", "playlist", "error"):
            inbox.put_nowait((msg, time.perf_counter_ns()))

    async def collect(kind, rev, at):
        arrivals = await asyncio.wait_for(asyncio.gather(*(q.get() for q in inboxes)), 6)
        for msg, _ in arrivals:
            assert msg["t"] == kind and msg["plrev"] == rev, msg.get("code")
            assert len(msg["items"]) == videos and msg["items"][at]["id"] == 1
        return max(t for _, t in arrivals)

    try:
        for i, inbox in enumerate(inboxes):
            client = NetClient("127.0.0.1", server.port, "guest%02d" % i, room.name, "", "guest_%03d" % i,
                               lambda msg, q=inbox: receive(q, msg), lambda *_: None)
            clients.append(client)
            tasks.append(asyncio.create_task(client.run()))
        await collect("room", 0, 0)
        for i in range(rounds + 1):
            to = 0 if i % 2 else videos - 1
            start = time.perf_counter_ns()
            assert clients[0].send({"t": "pl_move", "id": 1, "to": to})
            elapsed = (await collect("playlist", i + 1, to) - start) / 1e6
            if i:
                samples.append(elapsed)
        return dict(members=members, videos=videos, rounds=rounds, loopback=True,
                    median_ms=round(statistics.median(samples), 3),
                    p95_ms=round(sorted(samples)[int(len(samples) * .95)], 3))
    finally:
        for c in clients:
            c.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        await server.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--rounds", type=int, default=41)
    parser.add_argument("--loopback", action="store_true", help="measure until every local TCP client receives the revision")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 50:
        parser.error("use 1 to 50 rounds")
    sys.path.insert(0, str(args.source.resolve() / "scripts/yiqikan"))
    for params in ((3, 50), (10, 250), (50, 1000)):
        print(json.dumps(asyncio.run(loopback(*params, args.rounds)) if args.loopback else run(*params, args.rounds)))

