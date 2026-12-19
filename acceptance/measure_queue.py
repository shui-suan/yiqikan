"""Measure durable queue operations on an isolated full personal playlist."""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_store as queue


def timed(count, action):
    action(-1)
    samples = []
    for i in range(count):
        start = time.perf_counter_ns()
        action(i)
        samples.append((time.perf_counter_ns() - start) / 1e6)
    return {"median_ms": round(statistics.median(samples), 3),
            "p95_ms": round(sorted(samples)[int(count * .95)], 3)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=41)
    p.add_argument("--size", type=int, default=1000)
    args = p.parse_args()
    assert 2 <= args.size <= queue.MAX_ITEMS and args.count > 4
    with tempfile.TemporaryDirectory(prefix="yqk-bench-") as tmp:
        store = queue.QueueStore(tmp)
        items = [queue.make_item({"title": "公开课 第 %04d 节 甲乙丙丁 测速" % n,
                                  "input": "https://example.org/video/%d" % n,
                                  "client_item_id": "bench-%d" % n})
                 for n in range(args.size)]
        ids = store.add(items)["ids"]
        report = {"items": len(ids), "count": args.count, "size_bytes": os.stat(store.path).st_size}
        rev = store.page()["rev"]
        report["list"] = timed(args.count, lambda i: store.page())
        report["noop"] = timed(args.count, lambda i: store.add([items[-1]]))
        assert store.page()["rev"] == rev
        report["move"] = timed(args.count, lambda i: store.move(ids[0], (i % 2) * (len(ids) - 1)))
        assert store.page()["rev"] == rev + args.count + 1
        if hasattr(store, "search"):
            report["query"] = timed(args.count, lambda i: store.search({"query": "公开课 %02d" % (i % 10)}))
        print(json.dumps(report))


if __name__ == "__main__":
    main()
