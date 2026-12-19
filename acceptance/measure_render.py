"""Measure DOM work per real playback heartbeat in two isolated WebViews."""
import argparse
import asyncio
import json
from pathlib import Path
import statistics
import tempfile

from test_desktop_dual import action, drag, pages, released, rig


OBSERVER = """(() => {
    window.changes = {tags: {}, events: 0, writes: 0};
    chrome.webview.addEventListener('message', ({data:m}) => {
        if (m.type === 'playback.updated') changes.events++;
    });
    const observer = new MutationObserver(records => {
        for (const r of records) {
            const el = r.target.nodeType === 1 ? r.target : r.target.parentElement;
            const key = (el?.closest('[id]')?.id || el?.localName || 'text') +
                (r.attributeName ? '.' + r.attributeName : '.' + r.type);
            changes.tags[key] = (changes.tags[key] || 0) + 1;
            changes.writes++;
        }
    });
    observer.observe(document.body, {attributes:true, characterData:true, childList:true, subtree:true});
})()"""


async def metrics(page):
    data = await page.cdp.send("Performance.getMetrics", {}, session=page.session)
    return {m["name"]: m["value"] for m in data["metrics"]}


async def observe(panel, player, seconds):
    before = {}
    for role, page in (("panel", panel), ("player", player)):
        await page.js("changes={tags:{},events:0,writes:0}")
        before[role] = await metrics(page)
    await asyncio.sleep(seconds)
    sample = {}
    for role, page in (("panel", panel), ("player", player)):
        after = await metrics(page)
        diff = lambda name: after[name] - before[role][name]
        changes = await page.js("changes")
        n = changes["events"]
        assert n, "no playback heartbeats"
        sample[role] = {
            "events": n,
            "writes": round(changes["writes"] / n, 2),
            "layouts": round(diff("LayoutCount") / n, 2),
            "styles": round(diff("RecalcStyleCount") / n, 2),
            "script_ms": round(diff("ScriptDuration") * 1000 / n, 3),
            "layout_ms": round(diff("LayoutDuration") * 1000 / n, 3),
            "task_ms": round(diff("TaskDuration") * 1000 / n, 3),
            "frequent": sorted(changes["tags"].items(), key=lambda x: -x[1])[:20],
        }
    return sample


async def one(archive_dir, seconds):
    with tempfile.TemporaryDirectory(prefix="yiqikan-render-", ignore_cleanup_errors=True) as tmp:
        panel = released(tmp, archive_dir)[1]
        rig.HOST = panel.host_dir
        assert panel.settings.get("windows") == "dual"
        try:
            await panel.start()
            player = await pages(panel)
            clip = Path(panel.config).parent / "media/SyncCheck.mkv"
            await drag(panel, {"items": [], "files": [str(clip)]}, "play")
            await player.until("last.ready && !last.paused && last.pos>0", 10)
            for page in [panel, player]:
                await page.cdp.send("Performance.enable", {}, session=page.session)
                await page.js(OBSERVER)
            await asyncio.sleep(1.5)
            playing = await observe(panel, player, seconds)
            assert await player.js("!last.paused && last.ready && last.pos > " + str(seconds - 1))
            await action(player, "ctrl-toggle")
            await panel.until("last.paused", 4)
            await asyncio.sleep(1.5)
            paused = await observe(panel, player, seconds)
            assert await player.js("last.paused && last.ready")
            return {"playing": playing, "paused": paused}
        finally:
            if getattr(panel, "hwnd", None):
                await panel.close()
            elif getattr(panel, "proc", None) and panel.proc.poll() is None:
                panel.proc.terminate()
                panel.proc.wait(timeout=10)


async def main(args):
    result = {}
    versions = [("current", args.package)]
    if args.compare:
        versions.insert(0, ("baseline", args.compare))
    for i in range(args.runs):
        for label, archive in versions[::1 if i % 2 == 0 else -1]:
            run = await one(archive, args.seconds)
            result.setdefault(label, {"runs": []})["runs"].append(run)
            print(label, i+1, "writes per update", [[s["writes"] for s in r.values()] for r in run.values()])
    for label, data in result.items():
        data["median"] = {
            phase: {role: {
                key: statistics.median(r[phase][role][key] for r in data["runs"])
                for key in ("writes", "layouts", "styles", "script_ms", "layout_ms", "task_ms")
            } for role in ("panel", "player")} for phase in ("playing", "paused")
        }
        print(label, json.dumps(data["median"]))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--seconds", type=int, choices=range(3, 46), default=8)
    parser.add_argument("--runs", type=int, choices=range(1, 21), default=3)
    parser.add_argument("--out", type=Path)
    asyncio.run(main(parser.parse_args()))
