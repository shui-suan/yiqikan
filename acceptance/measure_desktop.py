"""Measure the dual Windows package in a temporary profile. No trace or account data."""
import argparse
import asyncio
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import statistics
import tempfile
import time

from test_desktop_dual import action, fit, pages, released, rig
from test_desktop_browse import drag


class Process(c.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", c.c_size_t),
                ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD), ("priority", w.LONG),
                ("flags", w.DWORD), ("exe", w.WCHAR * 260)]


class Memory(c.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(k, c.c_size_t) for k in
                ("peak", "working", "pool_p", "pool", "np_p", "np", "commit", "peak_commit", "private")]


class Memory2(Memory):
    _fields_ = [("private_working", c.c_size_t), ("shared_commit", c.c_ulonglong)]


k = c.WinDLL("kernel32", use_last_error=True)
k.OpenProcess.restype = k.CreateToolhelp32Snapshot.restype = w.HANDLE
pinfo = c.WinDLL("psapi").GetProcessMemoryInfo


def counters(root):
    """Sum private bytes and process CPU time only for descendants of this test app."""
    snap = w.HANDLE(k.CreateToolhelp32Snapshot(2, 0))
    assert snap.value != w.HANDLE(-1).value
    table = {}
    try:
        row = Process(size=c.sizeof(Process))
        more = k.Process32FirstW(snap, c.byref(row))
        while more:
            table[row.pid] = row.parent, row.exe
            more = k.Process32NextW(snap, c.byref(row))
    finally:
        k.CloseHandle(snap)
    group = {root}
    while True:
        children = {i for i, (parent, _) in table.items() if parent in group} - group
        if not children:
            break
        group.update(children)
    records = {}
    for pid in group:
        handle = w.HANDLE(k.OpenProcess(0x0410, False, pid))
        if not handle:
            continue
        try:
            mem = Memory2(cb=c.sizeof(Memory2))
            if not pinfo(handle, c.byref(mem), mem.cb):
                mem = Memory(cb=c.sizeof(Memory))
                if not pinfo(handle, c.byref(mem), mem.cb):
                    continue
            ticks = [c.c_ulonglong() for _ in range(4)]
            if k.GetProcessTimes(handle, *(c.byref(x) for x in ticks)):
                records[pid] = (table[pid][1], mem.private, (ticks[2].value + ticks[3].value) / 1e7,
                                getattr(mem, "private_working", 0))
        finally:
            k.CloseHandle(handle)
    assert root in records and any(x[0].lower() == "mpv.exe" for x in records.values())
    return records


async def sample(root, seconds):
    await asyncio.sleep(1.5)
    t = time.monotonic()
    first = counters(root)
    await asyncio.sleep(seconds)
    last = counters(root)
    span = time.monotonic() - t
    result = {}
    for pid, (exe, private, cpu, resident) in last.items():
        item = result.setdefault(exe, [0, 0, 0])
        item[0] += private / 1048576
        item[2] += resident / 1048576
        if pid in first:
            item[1] += (cpu - first[pid][2]) * 100 / span
    return {"private_mib": round(sum(x[0] for x in result.values()), 2),
            "resident_private_mib": round(sum(x[2] for x in result.values()), 2) or None,
            "cpu_core_pct": round(sum(x[1] for x in result.values()), 2),
            "by_process": {key: [round(v, 2) for v in row] for key, row in result.items()}}


async def one(seconds, hide=False, archive_dir=None):
    with tempfile.TemporaryDirectory(prefix="yiqikan-perf-", ignore_cleanup_errors=True) as tmp:
        panel = released(tmp, archive_dir)[1]
        folder = Path(panel.config).parent
        rig.HOST = panel.host_dir
        assert panel.settings.get("windows") == "dual"
        # Timestamp the DOM and first playback event independently of the debugger's polling delay.
        client = folder / "interface/client.js"
        client.write_text("""{
          const ready = new MutationObserver(() => {
            if (document.querySelector('#yqk-quick [data-act="drawer-url"]')) {
              window.panelReadyAt = Date.now(); ready.disconnect();
              requestAnimationFrame(() => requestAnimationFrame(() => { window.presentAt=Date.now(); }));
            }
          });
          ready.observe(document.body, {childList:true, subtree:true});
          window.addEventListener('drop', () => { window.droppedAt=Date.now(); }, true);
          window.counts={};
          chrome.webview.addEventListener('message', ({data:m})=>{
            if(m.event) counts[m.type]=(counts[m.type]||0)+1;
            if(m.type==='playback.updated' && m.payload.ready && !window.readyAt)
              window.readyAt=Date.now();
          });
        }
        """ + client.read_text(encoding="utf-8-sig"), encoding="utf-8")
        try:
            start = time.time_ns() // 1000000
            await panel.start()
            player = await pages(panel)
            ready = await panel.until("window.panelReadyAt", 10)
            presented = await panel.until("window.presentAt", 5)
            await panel.js("counts={}")
            idle = await sample(panel.proc.pid, seconds)
            idle["events"] = await panel.js("counts")
            clip = folder / "media/SyncCheck.mkv"
            await drag(panel, {"items": [], "files": [str(clip)]}, "play")
            begin = await panel.until("window.droppedAt", 4)
            frame = await player.until("window.readyAt", 10)
            await player.until("last.ready && !last.paused && last.pos>0", 10)
            await player.js("counts={}")
            active = await sample(panel.proc.pid, seconds)
            active["events"] = await player.js("counts")
            run = {"startup_ms": ready-start, "panel_frame_ms": presented-start,
                   "drop_to_ready_ms": frame-begin, "idle": idle, "active": active}
            if hide:
                await action(player, "ctrl-toggle")
                await panel.until("last.paused", 4)
                await action(panel, "go-home")
                await panel.until("!!q('#yqk-landing [data-act=go-player]')?.offsetWidth", 4)
                await player.js("counts={}")
                run["hidden"] = await sample(panel.proc.pid, seconds)
                run["hidden"]["events"] = await player.js("counts")
                assert not rig.u.IsWindowVisible(player.hwnd)
                t = time.perf_counter()
                await action(panel, "go-player")
                # fit() has a deliberate 80 ms settle delay. Report visibility
                # separately from the subsequent slot-to-HWND geometry check.
                while not rig.u.IsWindowVisible(player.hwnd):
                    if time.perf_counter() - t > 5:
                        raise RuntimeError("Playback window did not reappear")
                    await asyncio.sleep(.002)
                run["shown_ms"] = round(1000 * (time.perf_counter() - t), 2)
                await fit(player)
                run["restore_ms"] = round(1000 * (time.perf_counter() - t), 2)
            return run
        finally:
            if getattr(panel, "hwnd", None):
                await panel.close()
            elif getattr(panel, "proc", None) and panel.proc.poll() is None:
                panel.proc.terminate()
                panel.proc.wait(timeout=10)


def summarize(runs, hide):
    times = ["startup_ms", "panel_frame_ms", "drop_to_ready_ms"]
    if hide:
        times.extend(("shown_ms", "restore_ms"))
    med = {k: statistics.median(d[k] for d in runs) for k in times}
    for state in (("idle", "active", "hidden") if hide else ("idle", "active")):
        med[state] = {k: statistics.median(d[state][k] for d in runs)
                      for k in ("private_mib", "cpu_core_pct", "resident_private_mib")
                      if all(d[state][k] is not None for d in runs)}
    return med


async def main(args):
    pairs = [("current", None)]
    if args.compare:
        pairs.insert(0, ("baseline", args.compare))
    report = {name: {"runs": []} for name, _ in pairs}
    for i in range(args.runs):
        for name, source in (pairs if i % 2 == 0 else reversed(pairs)):
            entry = await one(args.seconds, args.hide, source)
            report[name]["runs"].append(entry)
            print(json.dumps(dict(build=name, **entry)))
    for name, result in report.items():
        result["seconds"] = args.seconds
        result["median"] = summarize(result["runs"], args.hide)
        print(name, "Medians", result["median"])
    if args.out:
        args.out.write_text(json.dumps(report if args.compare else report["current"], indent=2) + "\n",
                            encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--hide", action="store_true", help="Also pause and hide the playback window, then restore it")
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument("--compare", type=Path, help="Alternate with a second dual package from this directory")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.runs < 1 or not 1 <= args.seconds <= 50:
        parser.error("Use at least one run and 1 to 50 seconds per phase for the 60-second clip")
    asyncio.run(main(args))
