"""Room event-loop work, including JSON and queuing but excluding network I/O.

Run with Python 3.13+ from the repository: python -B tools/bench_server.py
"""
from pathlib import Path
from statistics import median
import argparse
import sys
from time import perf_counter_ns
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=root, help="repository root of a revision to measure")
    root = parser.parse_args().source.resolve()
sys.path.insert(0, str(root / "scripts" / "yiqikan"))
from yqk.common import MAX_LINE, encode
from yqk.server import Conn, Member, Room, Server


def video(i):
    return dict(kind="file", name=f"Episode-{i:04}.mkv", size=543210000 + i)


def setup(count, viewers):
    room = Room("local")
    room.items = [dict(video(i), id=i, by="A") for i in range(1, count + 1)]
    room.next_id = count + 1
    for i in range(viewers):
        name = f"user{i}"
        m = Member(Conn(None, Mock()), name, name)
        m.room = room
        room.members[name] = m
    room.owner = next(iter(room.members.values()))
    return room


def measure(action, iterations=1):
    samples = []
    for _ in range(14):
        start = perf_counter_ns()
        for _ in range(iterations):
            action()
        samples.append((perf_counter_ns() - start) / iterations / 1e6)
    return median(samples[3:])


def additions(count, batch, repeated=False):
    server = Server()
    room = setup(count, 2)
    old = room.items
    msg = dict(t="pl_add", queue_only=True, to=count // 2,
               items=[video(count + i - (batch if repeated else 0)) for i in range(1, batch + 1)])
    assert len(encode(msg)) <= MAX_LINE

    def run():
        room.items = old
        room.next_id = count + 1
        server._on_pl_add(room.owner, msg)
        for m in room.members.values():
            frame = m.conn.queue.get_nowait()
            m.conn.queued_bytes -= len(frame)

    ms = measure(run)
    assert len(room.items) == count + (0 if repeated else batch) and room.current is None
    print(f"{count:4} items, {batch:3} {'repeat' if repeated else 'insert'}: {ms:8.4f} ms")


def reports(count, viewers):
    server = Server()
    room = setup(count, viewers)
    room.current = count
    msg = dict(t="report", item=count, pos=10, paused=False, rev=0,
               file=dict(size=room.items[-1]["size"], dur=600))

    def run():
        for m in room.members.values():
            server._on_report(m, msg)

    ms = measure(run, 100)
    assert all(m.report["item"] == count for m in room.members.values())
    print(f"{count:4} items, {viewers:3} report: {ms:8.4f} ms")


if __name__ == "__main__":
    print(sys.version, "median of 11 samples")
    for count, batch in [(8, 1), (20, 20), (800, 1), (800, 20), (800, 200)]:
        additions(count, batch)
    additions(800, 200, repeated=True)
    reports(8, 2)
    reports(1000, 50)
