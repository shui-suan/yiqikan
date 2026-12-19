"""Local VOD benchmark for two Windows packages. No public service or account needed.

The same, freshly generated MKV and loopback server are used in alternate order.
Numbers count payload written to the server socket, not ISP-billed traffic.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import secrets
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

from measure_desktop import counters
from test_desktop_url import service

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.mpvipc import MpvIpc


def files(archive, dest):
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive.with_suffix(".zip.sha256").read_text().split()[0]
    dest.mkdir()
    with zipfile.ZipFile(archive) as src:
        for name in ("mpv.exe", "portable_config/mpv.conf"):
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(src.read(archive.stem + "/app/" + name))
    return dest / "mpv.exe"


async def sample(exe, video, seconds, options):
    pipe = r"\\.\pipe\yqk-vod-" + secrets.token_hex(12)
    args = [str(exe), "--config-dir=" + str(exe.parent / "portable_config"),
            "--load-scripts=no", "--ytdl=no", "--idle=yes", "--no-terminal",
            "--input-ipc-server=" + pipe, "--ao=null", "--vo=null", *options]
    with service(video.parent, video, None) as (base, hits):
        mpv = MpvIpc(pipe)
        proc = subprocess.Popen(args, cwd=exe.parent, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            await mpv.connect()
            frame = asyncio.Event()
            def event(data):
                if data.get("event") == "playback-restart":
                    frame.set()
            mpv.on_event = event
            then = time.perf_counter()
            await mpv.command("loadfile", base + "/test.mkv", "replace")
            await asyncio.wait_for(frame.wait(), timeout=15)
            latency = time.perf_counter() - then
            first = counters(proc.pid)[proc.pid]
            await asyncio.sleep(seconds)
            elapsed = time.perf_counter() - then - latency
            pos = await mpv.get("time-pos")
            assert pos is not None and pos >= seconds - .25 and await mpv.get("height") == 360
            buffered = await mpv.get("demuxer-cache-duration")
            last = counters(proc.pid)[proc.pid]
            return dict(first_ms=round(latency * 1000, 2), private_mib=round(last[1] / 2**20, 2),
                        sent_mib=round(hits.sent / 2**20, 2), buffered_s=round(buffered, 1),
                        core_pct=round((last[2] - first[2]) * 100 / elapsed, 2),
                        played_s=round(pos, 2), requests=len(hits))
        finally:
            mpv.send_nowait("quit")
            try:
                await asyncio.to_thread(proc.wait, timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(4)
            mpv.close()


async def main(args):
    with tempfile.TemporaryDirectory(prefix="yqk-vod-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        exe = {name: files(getattr(args, name), root / name) for name in ("before", "after")}
        video = root / "fixture.mkv"
        subprocess.run([str(exe["after"]), "--no-config", "--load-scripts=no", "--no-audio",
                        "--frames=1800", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=23",
                        "--of=matroska", "--o=" + str(video),
                        "av://lavfi:testsrc2=size=640x360:rate=15:duration=120"],
                       cwd=root, capture_output=True, check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        out = {"size": video.stat().st_size, "seconds": args.seconds, "runs": {"before": [], "after": []}}
        for i in range(args.count):
            for name in (("before", "after") if i % 2 == 0 else ("after", "before")):
                sample_data = await sample(exe[name], video, args.seconds, args.option if name == "after" else [])
                print(name, sample_data, flush=True)
                out["runs"][name].append(sample_data)
        out["median"] = {label: {k: statistics.median(r[k] for r in runs) for k in runs[0]}
                         for label, runs in out["runs"].items()}
        print(out["median"])
        args.out.write_text(json.dumps(out, indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--option", action="append", default=[], help="extra candidate mpv option to try")
    parser.add_argument("--out", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
