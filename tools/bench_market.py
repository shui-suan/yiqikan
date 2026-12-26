"""Time real local plugin reads, including bridge serialization.

python -B tools/bench_market.py [--source path/to/trusted/checkout] [--samples 80]
Builds isolated capacity fixtures from the bundled catalog. No network or user state.
"""
import argparse
import gc
import json
import math
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--samples", type=int, default=80)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    ROOT = args.source.resolve()
sys.path.insert(0, str(ROOT / "scripts" / "yiqikan"))
from yqk.control import frame
from yqk.market import schema as s
from yqk.market.service import Market
from yqk.market.state import make_release, SPLIT_FORMAT, STATE_FORMAT


INDEX = ROOT / "market/index.v3.json"
QUERIES = {
    "list": ("list", {"group_themes": True}),
    "grid": ("list", {"section": "avatars", "thumbnails": True}),
    "wardrobe": ("avatars", {}),
    "search": ("list", {"section": "appearance", "filter": "installed", "query": "一"}),
    "detail": ("detail", {"id": "yiqikan.break"}),
}


def populate(path, case):
    catalog = s.parse_index(INDEX.read_bytes())
    packages = [next(iter(group.values())) for group in catalog.values()]
    looks = [obj for obj in packages if obj["kind"] == "avatar"]
    plugins = [obj for obj in packages if obj["kind"] != "avatar"]
    rows = {}

    def put(obj, source, enabled, previous=None):
        rows[obj["id"]] = dict(make_release(obj, source), grants=obj["permissions"],
                               enabled=enabled, previous=previous)

    if case == "bundled":
        for obj in looks:
            put(obj, "catalog", True)
    elif case in ("full", "rollbacks"):
        # Reuse actual sprites under distinct fixture IDs. Only one functional
        # plugin is active. The wardrobe still deduplicates identical images.
        for items, prefix, count in ((looks, "look", s.MAX_AVATARS), (plugins, "style", s.MAX_INSTALLED)):
            for i in range(count):
                obj = dict(items[i % len(items)], id=f"bench.{prefix}{i:02d}", version="1.0.0")
                previous = None
                if case == "rollbacks":
                    previous = make_release(obj, "local")
                    obj = dict(obj, version="1.1.0")
                put(obj, "local", prefix == "look" or i == 0, previous)
    version = SPLIT_FORMAT if len(rows) > s.MAX_INSTALLED else STATE_FORMAT["avatar"]
    data = dict(revision=7, schema=version, installed=rows)
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode()
    assert len(raw) <= s.MAX_STATE
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(raw)
    return len(rows)


def measure(case, samples):
    with TemporaryDirectory(prefix="yqk-market-bench-") as tmp:
        market = Market(Path(tmp), INDEX)
        expected = populate(market.local.path, case)

        def run(key):
            start = perf_counter_ns()
            data, state = market.dispatch(*QUERIES[key])
            message = frame(data)
            ms = (perf_counter_ns() - start) / 1e6
            assert not data.get("issue") and len(state["installed"]) == expected
            return ms, message

        cold = []
        for _ in range(5):
            market.release_cache()
            s._checked_art.cache_clear()
            cold.append(run("list")[0])
        baseline = {key: run(key)[1] for key in QUERIES}
        times = {key: [] for key in QUERIES}
        gc.collect()
        for _ in range(samples):
            for key in QUERIES:
                ms, message = run(key)
                assert message == baseline[key]
                times[key].append(ms)
        return dict(case=case, installed=expected, bytes=market.local.path.stat().st_size,
                    samples=samples, cold_list_ms=round(median(cold), 3), queries={
                        key: dict(median_ms=round(median(values), 3),
                                  p95_ms=round(sorted(values)[math.ceil(samples * .95) - 1], 3),
                                  reply_bytes=len(baseline[key]))
                        for key, values in times.items()})


if __name__ == "__main__":
    for label in ("empty", "bundled", "full", "rollbacks"):
        print(json.dumps(measure(label, args.samples)), flush=True)
