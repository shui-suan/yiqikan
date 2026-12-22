"""Measure local catalog queries in a temporary profile. No traffic or installs.

The bundled run uses the shipping index unchanged. The scaled run derives
distinct IDs from the shipped manifests and does not publish these fixtures.
"""
import argparse
from pathlib import Path
import statistics
import sys
import tempfile
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.market import schema as s
from yqk.market.service import Market


def exercise(root, size, rounds):
    bundle = ROOT / "market/index.v2.json"
    docs = s.parse_index(bundle.read_bytes())
    if size:
        sample = [versions[max(versions, key=s.version)] for versions in docs.values()]
        bundle = root / "temporary-index.json"
        bundle.write_bytes(s.build_index(dict(sample[i % len(sample)], id="series.p%04d" % i)
                                         for i in range(size)))
    service = Market(str(root), bundle)

    def run(action, **kw):
        start = time.perf_counter()
        data, _ = service.dispatch(action, kw)
        return (time.perf_counter() - start) * 1000, data

    first, page = run("list")
    count = page["total"]
    assert count == (size or len(docs))
    pid = page["items"][0]["id"]
    search, detail = [], []
    for n in range(rounds):
        elapsed, result = run("list", query=("弹幕", "休息", "zzzz", "")[n % 4])
        if n % 4 == 2:
            assert not result["total"]
        else:
            assert result["total"]
        search.append(elapsed)
        elapsed, result = run("detail", id=pid)
        assert result["manifest"]["id"] == pid
        detail.append(elapsed)
    tracemalloc.start()
    # Cold materialization vs retained heap, separately from the timed loop.
    fresh = Market(str(root), bundle)
    fresh.dispatch("list", {})
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print("plugins=%d index=%d first=%.3fms search=%.3fms details=%.3fms retained=%.1fKiB peak=%.1fKiB" %
          (count, bundle.stat().st_size, first, statistics.median(search), statistics.median(detail),
           retained / 1024, peak / 1024))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--runs", type=int, default=31)
    cli.add_argument("--size", type=int, default=s.MAX_RELEASES)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-market-perf-") as tmp:
        exercise(Path(tmp), 0, args.runs)
        exercise(Path(tmp), args.size, args.runs)
