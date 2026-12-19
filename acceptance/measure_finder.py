"""Benchmark a hashed room item lookup in isolated directories with real files."""
import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time


def measure(n, fn):
    samples = []
    for _ in range(n + 1):
        start = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - start) / 1e6)
    return {"median_ms": round(statistics.median(samples[1:]), 3),
            "p95_ms": round(sorted(samples[1:])[int(n * .95)], 3)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--count", type=int, default=21)
    p.add_argument("--size", type=int, default=3600)
    args = p.parse_args()
    sys.path.insert(0, str(args.source.resolve() / "scripts/yiqikan"))
    from yqk.media import FileFinder, privacy_name

    assert 100 <= args.size <= FileFinder.MAX_FILES // 2 and args.count >= 5
    result = {"files": args.size, "scans": args.count}
    with tempfile.TemporaryDirectory(prefix="yqk-finder-") as folder:
        root = Path(folder)
        for i in range(args.size):
            if i % 180 == 0:
                sub = root / ("season-%03d" % (i // 180))
                sub.mkdir()
            target = sub / ("片段-%05d.mkv" % i)
            target.touch()

        key = privacy_name(target.name, "hash")
        finder = FileFinder([folder], "hash")

        def hit():
            assert finder.find(key, 0) == str(target)

        def rebuild():
            finder.invalidate()
            hit()

        result["configured"] = measure(args.count, rebuild)
        shared = root / "shared.mp4"
        shared.touch()
        finder.note_path(shared)
        result["also_recent"] = measure(args.count, rebuild)
        result["cached"] = measure(args.count * 10, hit)
        result["entries"] = len(finder._index)
        assert result["entries"] == args.size + 1
    print(json.dumps(result))


if __name__ == "__main__":
    main()
