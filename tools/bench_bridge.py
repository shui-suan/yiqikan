"""Benchmark the real local control pipe under synthetic load, without user data.

python -B tools/bench_bridge.py [--against path/to/trusted/checkout] --starts 7 --samples 40

Each worker is a new Python process. The OS disk cache is NOT flushed. The
desktop UI, mpv startup and network are excluded. Only player properties are
stubbed; requests use the authenticated desktop protocol, including serialization,
paging, privacy filters, workers and file reads. Outputs contain aggregate data.
"""
import argparse
import asyncio
import gc
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
VIDEO = "https://www.bilibili.com/video/BV1xx411c7mD/?p="
QUERIES = {
    "queue": ("queue.list", {}),
    "library": ("queue.library", dict(query="测试", labels=True)),
    "bookmarks": ("bookmark.list", dict(entry=1)),
    "market": ("market.list", dict(settings=True, section="appearance")),
}


def populate(tmp, source):
    sys.path.insert(0, str(source / "tools"))
    from bench_market import populate as populate_market
    from yqk.history import item_for, key_of, media_id
    from yqk.market.state import LATEST_FORMAT
    from yqk.queue_store import QueueStore, make_item, write_json

    installed = tmp / "market" / "installed.json"
    count = populate_market(installed, "full")
    assert count == 64
    state = json.loads(installed.read_bytes())
    write_json(str(installed), dict(state, schema=LATEST_FORMAT))
    items = []
    for n in range(1, 201):
        item = make_item(dict(input=VIDEO + str(n), title=f"测试片单 · 第 {n:03} 集"))
        item.update(id=f"it_{n:010}", added_at=1700000000 + n, local_group="周末", local_tags="动画\n连载")
        items.append(item)
    queued = QueueStore(str(tmp)).add(items)
    assert queued["total"] == 200
    key = media_id(key_of(item_for(VIDEO + "1")))
    marks = [dict(id=f"b_{n:024}", media=key, ms=n * 1000, note=f"测试书签 {n:02} " + "场景" * 16)
             for n in range(80)]
    write_json(str(tmp / "bookmarks.json"), dict(v=1, items=marks))


def memory():
    """Return current resident and high-water process bytes, including the IPC client."""
    if os.name == "nt":
        import ctypes as c
        from ctypes import wintypes as w

        class Counters(c.Structure):
            _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
                (name, c.c_size_t) for name in ("peak", "rss", "p1", "p2", "p3", "p4", "p5", "p6")]

        a = Counters()
        a.cb = c.sizeof(a)
        if not c.windll.psapi.GetProcessMemoryInfo(w.HANDLE(-1), c.byref(a), a.cb):
            raise c.WinError()
        return a.rss, a.peak
    if Path("/proc/self/status").exists():
        lines = Path("/proc/self/status").read_text().splitlines()
        mem = {s.split(":")[0]: int(s.split()[1]) * 1024 for s in lines if s.startswith(("VmRSS:", "VmHWM:"))}
        return mem["VmRSS"], mem["VmHWM"]
    if sys.platform == "darwin":
        import resource
        return None, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return None, None


async def worker(tmp, start, samples):
    from yqk.bridge import Bridge
    from yqk.config import Config
    from yqk.control import frame, parse
    from yqk.mpvipc import open_pipe

    b = Bridge("yiqikan-desktop-bench", Config(dict(plugins="", watch_history="no")),
               data_dir=str(tmp), control=True)
    b.queue = asyncio.Queue()
    consumer = asyncio.create_task(b._consume())

    async def get(key):
        return {"pid": os.getpid(), "playlist-pos": 0, "playlist/0/id": 1, "path": VIDEO + "1"}.get(key)

    b.mpv.get = get
    await b.control.start()
    ready = perf_counter_ns()
    if os.name == "nt":
        reader, writer = await open_pipe(b.control.endpoint, 65536)
    else:
        reader, writer = await asyncio.open_unix_connection(b.control.endpoint)

    async def request(kind, payload):
        writer.write(frame(dict(v=1, kind="req", origin="entry:desktop", type=kind, id="1", payload=payload)))
        reply = parse(await reader.readline())
        assert reply["ok"], reply.get("error")
        return reply["data"]

    try:
        data = await request("hello", dict(token=b.control.token, queue_view="display"))
        hello = perf_counter_ns()
        assert data["snapshot"]["queue"]["total"] == 200
        del data
        b.entry, b.frame_ready = 1, True
        b.m.update({"path": VIDEO + "1", "duration": 120})
        b._share_source = (1, b.m["path"], b.m["path"])
        times = {"cold_to_pipe_ms": [(ready - start) / 1e6], "connect_hello_ms": [(hello - ready) / 1e6],
                 "cold_to_hello_ms": [(hello - start) / 1e6]}
        for i in range(samples + 1):
            for name, (kind, params) in QUERIES.items():
                t = perf_counter_ns()
                data = await request(kind, params)
                key = ("first_" if not i else "") + name + "_ms"
                times.setdefault(key, []).append((perf_counter_ns() - t) / 1e6)
                assert not data.get("warning") and not data.get("issue")
                if name in ("queue", "library"):
                    assert data["total"] == 200 and len(data["items"]) == 50
                    assert "\u6d4b\u8bd5" in data["items"][0]["title"]
                    if name == "library":
                        assert data["items"][0]["tags"] == ["动画", "连载"]
                elif name == "bookmarks":
                    assert len(data["items"]) == 80
                    assert data["items"][0]["note"].endswith("\u573a\u666f")
                else:
                    assert data["installed"] == 64
                del data
        gc.collect()
        rss, peak = memory()
        if rss is not None:
            times["steady_rss_mib"] = [rss / 2**20]
        if peak is not None:
            times["peak_rss_mib"] = [peak / 2**20]
        return times
    finally:
        writer.close()
        await b.control.stop()
        consumer.cancel()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--against", type=Path, help="alternate with a trusted baseline source tree")
    parser.add_argument("--starts", type=int, default=7)
    parser.add_argument("--samples", type=int, default=40)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to verify responses")
    if min(args.starts, args.samples) < 1:
        parser.error("positive sample counts required")
    source = args.source.resolve()
    sys.path.insert(0, str(source / "scripts" / "yiqikan"))
    if args.worker:
        tmp, start = args.worker
        root = Path(tmp).resolve()
        if root.parent != Path(gettempdir()).resolve() or not root.name.startswith("yqk-perf-"):
            parser.error("worker expects an isolated benchmark directory")
        stats = asyncio.run(asyncio.wait_for(worker(Path(tmp), int(start), args.samples), timeout=60))
        print(json.dumps(stats))
        return
    builds = [("source", source)]
    if args.against:
        builds.append(("baseline", args.against.resolve()))
    combined = {label: {} for label, _ in builds}
    with TemporaryDirectory(prefix="yqk-perf-") as tmp:
        populate(Path(tmp), source)
        for n in range(args.starts):
            for label, tree in (builds if n % 2 else reversed(builds)):
                cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--source", str(tree),
                       "--samples", str(args.samples), "--worker", tmp, str(perf_counter_ns())]
                result = json.loads(subprocess.check_output(cmd, timeout=80))
                for key, values in result.items():
                    combined[label].setdefault(key, []).extend(values)
    out = dict(starts=args.starts, samples_per_start=args.samples, python=sys.version.split()[0],
               queue_items=200, bookmarks=80, plugins=64)
    for label, measurements in combined.items():
        out[label] = {key: dict(median=round(statistics.median(values), 3),
                               p95=round(sorted(values)[math.ceil(.95 * len(values)) - 1], 3))
                      for key, values in measurements.items()}
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
